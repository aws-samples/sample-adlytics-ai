// SPDX-License-Identifier: MIT-0
import * as cdk from 'aws-cdk-lib';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as ssm from 'aws-cdk-lib/aws-ssm';
import { Construct } from 'constructs';

import { AppConfig, paramPath } from '../config';
import { AMAZON_FORECAST_SCHEDULE } from '../stacks/amazon-demand-forecast-stack';
import { FORECAST_SCHEDULE } from '../stacks/demand-forecast-stack';

/**
 * The demand forecast read API's configuration and grant, one home for both readers (ADR-163,
 * ADR-165): the HTTP function in `ApiStack` and the forecast tool function in `AgentStack`.
 *
 * The table name is read from the parameter `DemandForecastDataStack` publishes; each schedule is
 * its publisher's own constant, so the status routes' next-check times follow the schedules the
 * Scheduler runs. `ADL_DEMAND_FORECAST_CHRONOS_ENABLED` is what the handlers read to serve or
 * refuse the Adlytics model's routes and tools, so it carries the deployment's switch exactly.
 */
export function demandForecastReaderEnvironment(
  scope: Construct,
  config: AppConfig,
): Record<string, string> {
  return {
    ADL_DEMAND_FORECAST_TABLE: forecastTableName(scope, config),
    ADL_DEMAND_FORECAST_MARKETPLACE_KEY: config.demandForecast.marketplaceKey,
    ADL_DEMAND_FORECAST_CHECK_SCHEDULE: FORECAST_SCHEDULE,
    ADL_DEMAND_FORECAST_CHRONOS_ENABLED: config.demandForecast.chronosEnabled ? 'true' : 'false',
    ADL_AMAZON_FORECAST_CHECK_SCHEDULE: AMAZON_FORECAST_SCHEDULE,
  };
}

/**
 * Allow `dynamodb:GetItem` on the `ASET#` and `AGEN#` keys of the forecast table, and on the
 * Adlytics model's `SET#` and `GEN#` keys only when it is switched on: no write, no `SLOT#` marker,
 * no query or scan, no S3. The table uses AWS-owned encryption, so no KMS grant.
 */
export function grantDemandForecastRead(
  fn: lambda.Function,
  scope: Construct,
  config: AppConfig,
): void {
  fn.addToRolePolicy(
    new iam.PolicyStatement({
      sid: 'ReadDemandForecast',
      actions: ['dynamodb:GetItem'],
      resources: [
        cdk.Stack.of(scope).formatArn({
          service: 'dynamodb',
          resource: 'table',
          resourceName: forecastTableName(scope, config),
        }),
      ],
      conditions: { 'ForAllValues:StringLike': { 'dynamodb:LeadingKeys': demandForecastReadKeys(config) } },
    }),
  );
}
/** The forecast table leading keys a reader may `GetItem` (ADR-165). */
export function demandForecastReadKeys(config: AppConfig): string[] {
  return config.demandForecast.chronosEnabled
    ? ['ASET#*', 'AGEN#*', 'SET#*', 'GEN#*']
    : ['ASET#*', 'AGEN#*'];
}

function forecastTableName(scope: Construct, config: AppConfig): string {
  return ssm.StringParameter.valueForStringParameter(
    scope,
    paramPath(config.envName, 'demandForecastTableName'),
  );
}
