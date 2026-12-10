// SPDX-License-Identifier: MIT-0
/**
 * Amazon's forecast publisher stack (ADR-165): one scheduled Lambda function whose table grants are
 * the Adlytics publisher's with `A` prefixes, whose lake grants are the Adlytics input builder's
 * on the three tables it reads, with no retry on the schedule or the async invoke, and a function
 * error alarm. A drift here would let the publisher write the Adlytics model's keys, or fail
 * without paging anyone.
 */
import * as cdk from 'aws-cdk-lib';
import { Match, Template } from 'aws-cdk-lib/assertions';
import {
  AMAZON_FORECAST_SCHEDULE,
  AMAZON_FORECAST_TABLES,
  AmazonDemandForecastStack,
} from '../lib/stacks/amazon-demand-forecast-stack';
import { TEST_CONFIG, TEST_CONFIG_CHRONOS_OFF } from './support/config';

type Statement = Record<string, unknown>;

function synth(config = TEST_CONFIG_CHRONOS_OFF): Template {
  const app = new cdk.App();
  return Template.fromStack(
    new AmazonDemandForecastStack(app, 'AmazonDemandForecast', {
      config,
      env: { account: config.account, region: config.region },
      sourceAssetPath: __dirname,
    }),
  );
}

function statements(template: Template): Statement[] {
  return Object.values(template.findResources('AWS::IAM::Policy')).flatMap(
    (policy) => ((policy.Properties as { PolicyDocument: { Statement: Statement[] } }).PolicyDocument.Statement),
  );
}

function bySid(template: Template, sid: string): Statement {
  const found = statements(template).filter((statement) => statement.Sid === sid);
  expect(found).toHaveLength(1);
  return found[0]!;
}

describe('AmazonDemandForecastStack', () => {
  const template = synth();

  it('runs one publisher with its own log group, reserved concurrency 1 and no async retry', () => {
    template.resourceCountIs('AWS::Lambda::Function', 1);
    template.hasResourceProperties('AWS::Lambda::Function', {
      FunctionName: 'adlytics-dev-AmazonForecastPublisher',
      Handler: 'adapters.jobs.amazon_forecast_publisher.handler.handler',
      MemorySize: 2048,
      Timeout: 900,
      ReservedConcurrentExecutions: 1,
      Environment: {
        Variables: Match.objectLike({
          ADL_DEMAND_FORECAST_MARKETPLACE_KEY: 'amazon_us',
          ADL_SEMANTIC_V2_ATHENA_BATCH_WORKGROUP: 'adlytics-dev-v2-batch',
        }),
      },
    });
    template.hasResourceProperties('AWS::Lambda::EventInvokeConfig', { MaximumRetryAttempts: 0 });
    template.hasResourceProperties('AWS::Logs::LogGroup', {
      LogGroupName: '/aws/lambda/adlytics-dev-AmazonForecastPublisher',
    });
  });

  it('runs daily on the exported schedule with no retry, passing the scheduled time', () => {
    expect(AMAZON_FORECAST_SCHEDULE).toBe('cron(0 14 * * ? *)');
    template.hasResourceProperties('AWS::Scheduler::Schedule', {
      Name: 'adlytics-dev-amazon-forecast-daily',
      ScheduleExpression: AMAZON_FORECAST_SCHEDULE,
      Target: Match.objectLike({
        RetryPolicy: Match.objectLike({ MaximumRetryAttempts: 0 }),
        Input: Match.stringLikeRegexp('scheduled_time'),
      }),
    });
  });

  it('reads and writes only the Amazon set and generation keys of the forecast table', () => {
    expect(bySid(template, 'ReadAmazonForecastStore')).toMatchObject({
      Action: 'dynamodb:GetItem',
      Condition: { 'ForAllValues:StringLike': { 'dynamodb:LeadingKeys': ['ASET#*', 'AGEN#*'] } },
    });
    expect(bySid(template, 'WriteAmazonGenerationItems')).toMatchObject({
      Action: 'dynamodb:PutItem',
      Condition: { 'ForAllValues:StringLike': { 'dynamodb:LeadingKeys': ['AGEN#*'] } },
    });
    expect(bySid(template, 'CommitAmazonPointer').Condition).toEqual({
      'ForAllValues:StringLike': { 'dynamodb:LeadingKeys': ['ASET#*'] },
      StringEquals: { 'dynamodb:EnclosingOperation': 'TransactWriteItems' },
    });
    expect(bySid(template, 'CheckAmazonGenerationMeta').Condition).toEqual({
      'ForAllValues:StringLike': { 'dynamodb:LeadingKeys': ['AGEN#*'] },
      StringEquals: { 'dynamodb:EnclosingOperation': 'TransactWriteItems' },
    });
    const rendered = JSON.stringify(statements(template));
    for (const key of ['"SET#*"', '"GEN#*"', '"SLOT#*"']) expect(rendered).not.toContain(key);
    expect(rendered).not.toContain('cloudwatch:PutMetricData');
    expect(rendered).not.toContain('dynamodb:Scan');
  });

  it('reads only the three lake tables it publishes from', () => {
    const glue = statements(template).find((statement) =>
      JSON.stringify(statement.Action).includes('glue:GetTable'),
    );
    const resources = JSON.stringify(glue?.Resource);
    for (const table of AMAZON_FORECAST_TABLES) expect(resources).toContain(`/${table}`);
    expect(resources).not.toContain('fct_retail_sales');
  });

  it('alarms on the function errors', () => {
    template.hasResourceProperties('AWS::CloudWatch::Alarm', {
      AlarmName: 'adlytics-dev-AmazonForecastPublisher-function-errors',
    });
  });

  it('synthesizes the same with the Adlytics model on', () => {
    expect(synth(TEST_CONFIG).toJSON()).toEqual(template.toJSON());
  });
});
