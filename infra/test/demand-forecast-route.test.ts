// SPDX-License-Identifier: MIT-0
/**
 * The Adlytics model's read routes (ADR-163): two GET routes behind the existing session
 * authorizer, served only with the Adlytics model switched on (ADR-165); one read function whose
 * only data grant is GetItem on the forecast table's ASET# and AGEN# keys, plus SET# and GEN# when
 * switched on; its Errors alarm; and route keys equal to the generated API contract. A drift here
 * would serve a route the Python handler refuses, or a role that can write or read S3.
 */
import * as fs from 'node:fs';
import * as path from 'node:path';

import { DEMAND_FORECAST_ROUTES } from '../lib/stacks/api-stack';
import { TEST_CONFIG_CHRONOS_OFF } from './support/config';
import { everyTemplate, resourcesOfType } from './support/templates';

type Resource = Record<string, unknown>;

const api = everyTemplate().ApiStack as Record<string, unknown>;
const apiOff = everyTemplate(TEST_CONFIG_CHRONOS_OFF).ApiStack as Record<string, unknown>;
const HANDLER = 'adapters.inbound.forecast_read.handler.handler';
const GENERATED = path.join(__dirname, '..', '..', 'contracts', 'generated', 'demand-forecast-api.json');

function readFunction(template: Resource = api): Resource {
  const functions = resourcesOfType(template, 'AWS::Lambda::Function').filter((fn) => fn.Handler === HANDLER);
  expect(functions).toHaveLength(1);
  return functions[0]!;
}

function statements(template: Resource = api): Resource[] {
  const role = (readFunction(template).Role as { 'Fn::GetAtt': string[] })['Fn::GetAtt'][0];
  return resourcesOfType(template, 'AWS::IAM::Policy')
    .filter((policy) => ((policy.Roles as { Ref?: string }[] | undefined) ?? []).some((item) => item.Ref === role))
    .flatMap((policy) => (policy.PolicyDocument as { Statement?: Resource[] }).Statement ?? []);
}

function actionsOf(statement: Resource): string[] {
  const action = statement.Action;
  return (Array.isArray(action) ? action : [action]) as string[];
}

describe('the demand forecast read routes', () => {
  it('declares the route keys the generated API contract names', () => {
    const generated = JSON.parse(fs.readFileSync(GENERATED, 'utf8')) as { routes: string[] };
    expect([...DEMAND_FORECAST_ROUTES]).toEqual(generated.routes);
  });

  it('routes both keys as GET through the session authorizer', () => {
    const routes = resourcesOfType(api, 'AWS::ApiGatewayV2::Route').filter((route) =>
      String(route.RouteKey).includes('/demand-forecast'),
    );
    expect(routes.map((route) => route.RouteKey).sort()).toEqual([
      'GET /api/demand-forecast',
      'GET /api/demand-forecast/status',
    ]);
    for (const route of routes) {
      expect(route.AuthorizationType).toBe('CUSTOM');
      expect(route.AuthorizerId).toBeDefined();
    }
  });

  it('runs one 10 s, 1,024 MiB function with the reader settings', () => {
    const fn = readFunction();
    expect(fn.FunctionName).toBe('adlytics-dev-DemandForecastReadFunction');
    expect([fn.Timeout, fn.MemorySize]).toEqual([10, 1024]);
    const variables = (fn.Environment as { Variables: Record<string, unknown> }).Variables;
    expect(variables.ADL_DEMAND_FORECAST_CHECK_SCHEDULE).toBe('cron(0 13 * * ? *)');
    expect(variables.ADL_DEMAND_FORECAST_TABLE).toBeDefined();
    expect(variables.ADL_DEMAND_FORECAST_MARKETPLACE_KEY).toBeDefined();
    expect(variables.ADL_DEMAND_FORECAST_CHRONOS_ENABLED).toBe('true');
    expect(variables.ADL_AMAZON_FORECAST_CHECK_SCHEDULE).toBe('cron(0 14 * * ? *)');
  });

  it.each([
    ['on', api, ['ASET#*', 'AGEN#*', 'SET#*', 'GEN#*']],
    ['off', apiOff, ['ASET#*', 'AGEN#*']],
  ] as const)('grants only GetItem on the served keys with the Adlytics model %s, and no S3 or write', (_, template, keys) => {
    const data = statements(template).filter((statement) =>
      actionsOf(statement).some((action) => action.startsWith('dynamodb:') || action.startsWith('s3:')),
    );
    expect(data).toHaveLength(1);
    expect(actionsOf(data[0]!)).toEqual(['dynamodb:GetItem']);
    expect(data[0]!.Condition).toEqual({
      'ForAllValues:StringLike': { 'dynamodb:LeadingKeys': [...keys] },
    });
  });
  it('adds no Adlytics model route, and tells the handler so, with the Adlytics model off', () => {
    const routes = resourcesOfType(apiOff, 'AWS::ApiGatewayV2::Route').filter((route) =>
      String(route.RouteKey).includes('/demand-forecast'),
    );
    expect(routes).toEqual([]);
    const variables = (readFunction(apiOff).Environment as { Variables: Record<string, unknown> }).Variables;
    expect(variables.ADL_DEMAND_FORECAST_CHRONOS_ENABLED).toBe('false');
  });

  it('alarms on the function errors', () => {
    const alarms = resourcesOfType(api, 'AWS::CloudWatch::Alarm').filter(
      (alarm) => alarm.AlarmName === 'adlytics-dev-DemandForecastReadFunction-function-errors',
    );
    expect(alarms).toHaveLength(1);
  });
});
