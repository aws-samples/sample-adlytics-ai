# ADR-157: Show Chronos-2 only where it beats both simple models

Date: 2026-11-11
Status: Accepted (2026-11-11), approval DR-6 (owner decision 4). Built in dev by slice 2 of the
demand forecast; not yet deployed outside dev or live-accepted. For this solution it replaces
[ADR-092](adr-092-forecast-the-chronos-2-baseline-with-known-in-advance-covariates.md) point 5,
which stays Proposed for the ad-attributed baseline.

## Context

The owner decided: show Chronos-2 for a series only where it beats SeasonalNaive and ETS on the
backtest, otherwise show the simpler model. A planner must also see a tested accuracy for every
forecast shown, and demand can't be negative.

## Decision

1. **One 13-week holdout per series.** Each available model forecasts the held-out weeks from the
   weeks before them and is scored by WQL over p10, p50 and p90. MASE is reported, never decisive.
2. **Chronos-2 needs all three models valid.** It is shown only when Chronos-2, SeasonalNaive and ETS
   are all valid on the holdout, Chronos-2's WQL is lower than both by the policy margin, and its
   13-week forecast passes the numeric checks. Otherwise the record names why
   (`COMPARATOR_UNAVAILABLE`, `CHRONOS_NOT_BETTER` or `CHRONOS_NOT_PUBLISHABLE`).
3. **Else the better simple model.** The valid, publishable simple model with the lower WQL is shown;
   on a tie, SeasonalNaive.
4. **Else nothing.** No valid simple model is `ACCURACY_NOT_TESTABLE`; none publishable is
   `FORECAST_NOT_PUBLISHABLE`. The product is listed with its reason.
5. **Simple models' ranges never go below zero.** Their p10, p50 and p90 are censored at zero in the
   backtest and at the origin, so the score is the score of what is shown. Chronos-2 is never
   censored; a negative Chronos-2 forecast is not publishable.
6. **The rule is policy.** `contracts/forecasting/demand-forecast.yaml` `gate` holds the metric,
   margin, simplicity order and fallbacks; `src/domain/forecasting/gate.py` `choose_model()` applies
   them. A change is a new policy version and a new owner approval.

## Consequences

- The page and the tools state only the shown model's own accuracy.
- Products with short or intermittent history get a simple model where one is valid, rather than
  nothing.
- A single holdout is a weaker test than ADR-092's rolling origins. It is the protocol the source
  engine validated, and it is recorded here as a known limit.

## Alternatives

- Compare only the comparators that could be scored: would show Chronos-2 when it beats ETS alone,
  which changes owner decision 4.
- Show an untested simple model when none can be scored: a forecast without a tested accuracy.
## Amendment 2026-12-09: scoring Amazon's forecast
Status: the contract is set here; the owner accepted the defaults marked *(owner)* on 2026-12-09, in
the ADR-165 infra ask. The scorer, its score record and its publication path are a follow-up change, which must
merge before any deployment holds 13 weekly snapshots (tech debt, trigger in the register).

Amazon publishes no accuracy for its forecast, and Data Kiosk keeps only the current forecast. Every
weekly retrieval is therefore kept as its own immutable snapshot from the first load (ADR-165 point
3), so the scorer can compare what Amazon forecast with what then happened.

| Term | Contract |
|---|---|
| Actuals *(owner)* | Vendor Central weekly ordered units under `distributorView = MANUFACTURING` (`units_ordered`), the same 1P sell-through stream, marketplace, ASIN and Sunday-start week as the forecast. Default chosen because Amazon's forecast is of customer demand; shipped units is the alternative. |
| Grain | One ASIN, one marketplace, one forecast week, at lead 0: week 0 of the snapshot retrieved before that week began. Later leads are kept and not scored in the first version. |
| Mean metric *(owner)* | WAPE over the scored weeks: the sum of absolute misses of the weekly mean divided by the sum of actual units. |
| Band metric *(owner)* | For each of P70, P80 and P90: weighted quantile loss over the scored weeks, and coverage, the number of weeks whose actual was at or below that band. |
| Maturity | A week is scored once its actual is published and its `lastUpdatedDate` watermark is at least 14 days old ([Vendor Central §7](../sources/vendor-central.md#7-freshness-and-restatement)). A product is scored once it has 13 scored weeks; the score uses the latest 13. |
| Insufficient actuals | Fewer than 13 scored weeks, or any of the 13 with an unknown actual, keeps the product `accuracy_not_yet_measured`. A zero actual is a known week. Nothing is extrapolated from fewer weeks. |
| Display | Unscored: "Accuracy not yet measured". Scored: "Over the last 13 weeks, Amazon's week-ahead forecast missed ordered units by {WAPE} on average; actuals were at or below P80 in {n} of 13 weeks." Every figure is the score record's; nothing is computed at read time. |
| Transition | The read API, page and tools show `accuracy: not_yet_measured` until a valid score record exists for the generation's product; then they show that record's figures with its window. |
