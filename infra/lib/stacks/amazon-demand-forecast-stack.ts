// SPDX-License-Identifier: MIT-0
import * as cdk from 'aws-cdk-lib';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as scheduler from 'aws-cdk-lib/aws-scheduler';
import * as schedulerTargets from 'aws-cdk-lib/aws-scheduler-targets';
import * as ssm from 'aws-cdk-lib/aws-ssm';
import { Construct } from 'constructs';
import {
  AppConfig,
  paramPath,
  semanticV2AthenaWorkgroupName,
  semanticV2DatabaseName,
} from '../config';
import { AMAZON_FORECAST_PUBLISHER_RESERVED_CONCURRENCY } from '../config/athena-start-budget';
import { staffedAlarmAction } from '../constructs/observability/async-failure';
import { applyFunctionErrorAlarms } from '../mixins/function-error-alarms';
import { grantOwnLogWrites, lambdaRole } from '../mixins/logging';
import { applyRemovalPolicy, applyStandardTags } from '../mixins/tagging';
import { grantSpanExport, tracingEnvironment } from '../telemetry';

export interface AmazonDemandForecastStackProps extends cdk.StackProps {
  readonly config: AppConfig;
  readonly sourceAssetPath: string;
}

const PUBLISHER_HANDLER = 'adapters.jobs.amazon_forecast_publisher.handler.handler';

/** A design value, not measured at scale (README Known limits): re-set from a dev scale run. */

const PUBLISHER_MEMORY_MIB = 2048;

/** The Lambda maximum. */

const PUBLISHER_TIMEOUT_SECONDS = 900;

/**
 * The daily run, an hour after the Adlytics model's check. Every run publishes from whatever is
 * CURRENT and the input digest makes a repeat `no_op_same_input`, so the next day's run is the
 * retry. Read by the forecast readers for `next_check_at` (`ADL_AMAZON_FORECAST_CHECK_SCHEDULE`).
 */
export const AMAZON_FORECAST_SCHEDULE = 'cron(0 14 * * ? *)';

/** What the publisher reads from the lake (`input` in contracts/forecasting/amazon-demand-forecast.yaml). */

export const AMAZON_FORECAST_TABLES = [
  'fct_vendor_demand_forecast',
  'fct_vendor_sourcing_inventory',
  'dim_product',
] as const;

/**
 * Amazon's Data Kiosk demand forecast publisher (ADR-165): one Lambda function, run daily by
 * EventBridge Scheduler, that reads the newest forecast and sourcing snapshots from the governed
 * lake, computes every served figure once, and writes one immutable generation under `ASET#` and
 * `AGEN#` in the retained forecast table `DemandForecastDataStack` owns. Always composed, whether
 * or not the Adlytics model (`DemandForecastStack`) is.
 *
 * Its lake grants are the Adlytics input builder's statement for statement (Athena `SELECT`s on
 * the batch workgroup, results streamed from its `batch/` prefix, no `UNLOAD`); its table grants
 * are the Adlytics publisher's with `A` prefixes. No custom metric and no stale alarm (ADR-165
 * "Consequences"): a failed run raises, and the function error alarm pages.
 */
export class AmazonDemandForecastStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props: AmazonDemandForecastStackProps) {
    super(scope, id, props);
    const { config } = props;
    const read = (key: Parameters<typeof paramPath>[1]): string =>
      ssm.StringParameter.valueForStringParameter(this, paramPath(config.envName, key));
    const arn = (service: string, resource: string): string =>
      `arn:${this.partition}:${service}:${this.region}:${this.account}:${resource}`;
    const s3Arn = (bucket: string, key = ''): string =>
      `arn:${this.partition}:s3:::${bucket}${key === '' ? '' : `/${key}`}`;
    const dependencies = lambda.LayerVersion.fromLayerVersionArn(
      this,
      'PythonDependencies',
      read('dependenciesLayerArn'),
    );
    const forecastTable = read('demandForecastTableName');
    const forecastTableArn = arn('dynamodb', `table/${forecastTable}`);
    const publicationsTable = read('semanticV2PublicationsTableName');
    const semanticV2Bucket = read('semanticV2BucketName');
    const currentDatabase = read('semanticV2CurrentDatabase');
    const resultsBucket = read('semanticV2AthenaResultsBucketName');
    const batchWorkgroup = semanticV2AthenaWorkgroupName(config.envName, 'batch');
    const functionName = `adlytics-${config.envName}-AmazonForecastPublisher`;
    const publisherLogs = new logs.LogGroup(this, 'AmazonForecastPublisherFunctionLogs', {
      logGroupName: `/aws/lambda/${functionName}`,
      retention: config.logRetentionDays,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });
    const role = lambdaRole(this, 'AmazonForecastPublisherRole', {
      description: `Least-privilege execution role for ${functionName}.`,
    });
    grantOwnLogWrites(role, publisherLogs);
    const publisher = new lambda.Function(this, 'AmazonForecastPublisherFunction', {
      functionName,
      runtime: new lambda.Runtime(config.pythonRuntime, lambda.RuntimeFamily.PYTHON),
      architecture: { arm64: lambda.Architecture.ARM_64 }[config.lambdaArchitecture],
      code: lambda.Code.fromAsset(props.sourceAssetPath),
      handler: PUBLISHER_HANDLER,
      layers: [dependencies],
      memorySize: PUBLISHER_MEMORY_MIB,
      timeout: cdk.Duration.seconds(PUBLISHER_TIMEOUT_SECONDS),
      // The Athena start budget's 'amazon_forecast_publisher' row: one invocation, two statements
      // one after another.
      reservedConcurrentExecutions: AMAZON_FORECAST_PUBLISHER_RESERVED_CONCURRENCY,
      // The schedule is the only caller; the next day's run is the retry.
      retryAttempts: 0,
      role,
      logGroup: publisherLogs,
      environment: {
        ...tracingEnvironment(config),
        ADL_SEMANTIC_PUBLICATIONS_TABLE: publicationsTable,
        ADL_SEMANTIC_V2_BUCKET: semanticV2Bucket,
        ADL_SEMANTIC_V2_ATHENA_BATCH_WORKGROUP: batchWorkgroup,
        ADL_SEMANTIC_V2_CURRENT_DATABASE: currentDatabase,
        ADL_DEMAND_FORECAST_TABLE: forecastTable,
        ADL_DEMAND_FORECAST_MARKETPLACE_KEY: config.demandForecast.marketplaceKey,
      },
    });
    grantSpanExport(publisher);
    const publicationsArn = arn('dynamodb', `table/${publicationsTable}`);
    const database = semanticV2DatabaseName(config.envName, 'current');
    for (const statement of [
      // Pin: the CURRENT forecast, sourcing and hierarchy publications.
      new iam.PolicyStatement({
        actions: ['dynamodb:GetItem', 'dynamodb:TransactGetItems'],
        resources: [publicationsArn],
      }),
      new iam.PolicyStatement({
        actions: ['dynamodb:Query'],
        resources: [`${publicationsArn}/index/scope-current`],
      }),
      new iam.PolicyStatement({
        actions: ['s3:GetObject'],
        resources: [
          s3Arn(semanticV2Bucket, 'canonical/current/*'),
          s3Arn(semanticV2Bucket, 'immutable/canonical/successful/*'),
        ],
      }),
      new iam.PolicyStatement({
        actions: ['s3:ListBucket'],
        resources: [s3Arn(semanticV2Bucket)],
        conditions: { StringLike: { 's3:prefix': ['canonical/current/*'] } },
      }),
      new iam.PolicyStatement({
        actions: ['athena:StartQueryExecution', 'athena:GetQueryExecution', 'athena:StopQueryExecution'],
        resources: [arn('athena', `workgroup/${batchWorkgroup}`)],
      }),
      new iam.PolicyStatement({
        actions: ['glue:GetDatabase', 'glue:GetTable', 'glue:GetPartitions'],
        resources: [
          arn('glue', 'catalog'),
          arn('glue', `database/${database}`),
          ...AMAZON_FORECAST_TABLES.map((table) => arn('glue', `table/${database}/${table}`)),
        ],
      }),
      // The batch workgroup writes each statement's result under `batch/`; the publisher streams it.
      new iam.PolicyStatement({
        actions: ['s3:GetObject', 's3:PutObject', 's3:AbortMultipartUpload'],
        resources: [s3Arn(resultsBucket, 'batch/*')],
      }),
      new iam.PolicyStatement({
        actions: ['s3:ListBucket'],
        resources: [s3Arn(resultsBucket)],
        conditions: { StringLike: { 's3:prefix': ['batch/*'] } },
      }),
      new iam.PolicyStatement({
        actions: ['s3:GetBucketLocation'],
        resources: [s3Arn(semanticV2Bucket), s3Arn(resultsBucket)],
      }),
      // The Amazon set's CURRENT and its generations only; never a Chronos `SET#`, `GEN#` or `SLOT#`.
      new iam.PolicyStatement({
        sid: 'ReadAmazonForecastStore',
        actions: ['dynamodb:GetItem'],
        resources: [forecastTableArn],
        conditions: { 'ForAllValues:StringLike': { 'dynamodb:LeadingKeys': ['ASET#*', 'AGEN#*'] } },
      }),
      new iam.PolicyStatement({
        sid: 'WriteAmazonGenerationItems',
        actions: ['dynamodb:PutItem'],
        resources: [forecastTableArn],
        conditions: { 'ForAllValues:StringLike': { 'dynamodb:LeadingKeys': ['AGEN#*'] } },
      }),
      new iam.PolicyStatement({
        sid: 'CommitAmazonPointer',
        actions: ['dynamodb:PutItem', 'dynamodb:UpdateItem', 'dynamodb:ConditionCheckItem'],
        resources: [forecastTableArn],
        conditions: {
          'ForAllValues:StringLike': { 'dynamodb:LeadingKeys': ['ASET#*'] },
          StringEquals: { 'dynamodb:EnclosingOperation': 'TransactWriteItems' },
        },
      }),
      new iam.PolicyStatement({
        sid: 'CheckAmazonGenerationMeta',
        actions: ['dynamodb:ConditionCheckItem'],
        resources: [forecastTableArn],
        conditions: {
          'ForAllValues:StringLike': { 'dynamodb:LeadingKeys': ['AGEN#*'] },
          StringEquals: { 'dynamodb:EnclosingOperation': 'TransactWriteItems' },
        },
      }),
    ]) {
      publisher.addToRolePolicy(statement);
    }
    // ---- AmazonForecastSchedule: the scheduled time is only logged; no retry (see above).
    const scheduleRole = new iam.Role(this, 'AmazonForecastScheduleRole', {
      assumedBy: new iam.ServicePrincipal('scheduler.amazonaws.com', {
        conditions: { StringEquals: { 'aws:SourceAccount': this.account } },
      }),
      description: 'Amazon forecast schedule: invoke the one publisher function.',
    });
    new scheduler.Schedule(this, 'AmazonForecastSchedule', {
      scheduleName: `adlytics-${config.envName}-amazon-forecast-daily`,
      description: "Daily Amazon forecast publish; an unchanged input is a no-op.",
      schedule: scheduler.ScheduleExpression.expression(AMAZON_FORECAST_SCHEDULE),
      target: new schedulerTargets.LambdaInvoke(publisher, {
        role: scheduleRole,
        retryAttempts: 0,
        input: scheduler.ScheduleTargetInput.fromObject({
          scheduled_time: scheduler.ContextAttribute.scheduledTime,
        }),
      }),
    });
    applyFunctionErrorAlarms(this, config, staffedAlarmAction(this, config));
    applyStandardTags(this, config);
    applyRemovalPolicy(this, cdk.RemovalPolicy.DESTROY);
  }
}
