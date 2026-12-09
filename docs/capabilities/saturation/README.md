# Saturation

| | |
|---|---|
| **Level** | L2 — capability overview |
| **Status** | Campaign spend response v1: merged 2026-12-07 (PR #50); live on dev with synthetic data since 2026-12-04 and accepted there ([validation results](../../../validation/RESULTS.md#campaign-spend-response-adr-164-on-dev--2026-12-04)). The realistic dev data of 2026-12-08 (40 planted curves, [dev seeding §2](../../concepts/dev-seeding.md#2-declared-per-entity-scenario-shapes)) landed on dev that day: 40 of 60 campaigns publish a curve, 68.6% of fitted-span spend ([validation results](../../../validation/RESULTS.md#realistic-campaign-data-on-dev--2026-12-08)). Every Campaigns bake fits the curves; the bake-source reads they add are stored as objects (owner decision D-5). |
| **Owns** | The gated per-campaign spend-response curve, its stored records per Campaigns bake revision, the readout and spend-change simulation, and their page route and chat tools. |
| **Conventions** | [Documentation conventions](../../conventions.md) |

> **Revision, 2026-12-03.** [ADR-164](../../decisions/adr-164-ship-a-gated-power-curve-spend-response-before-the-hierarchical-model.md)
> replaces this package's channel-level proposal with a gated per-campaign power curve. The
> October design ([Response curves and budget simulation](../../concepts/response-curves-and-budget-simulation.md),
> ADR-088, ADR-090, ADR-112, ADR-113) stays Proposed and deferred.

## 1. Purpose and scope

A media buyer sees how a campaign's Amazon-attributed sales have responded to its weekly spend, and
what a cut, an add or a move of weekly spend to another campaign would project, within the spend the
curve was fitted on. A curve is published only where it beats constant ROAS on held-out weeks;
otherwise the campaign is withheld with a reason and a next step.

**What v1 is.** A diminishing-returns readout per campaign, plus a spend what-if on one campaign
(cut or add) or two (a move), for 4 or 8 weeks. It reads Amazon-attributed sales, not incremental
sales, and projects only within the weekly spend each curve was fitted on.

**What v1 isn't.** It is not a marketing-mix model, an incrementality measure or a budget
optimiser: it never says what spend caused, and it never recommends an allocation. [ADR-164](../../decisions/adr-164-ship-a-gated-power-curve-spend-response-before-the-hierarchical-model.md)
owns the reasons.

### Known gaps

| Gap | What it means for a reader |
|---|---|
| Incrementality | Curves read attributed sales, so a projection includes sales the campaign would have had anyway. |
| Coverage on steady-spend accounts | A campaign whose weekly spend hasn't varied enough is withheld (`too_little_spend_variation`, thresholds in the [policy](../../../contracts/saturation/campaign-spend-response.yaml)), so an account that runs flat budgets gets few curves. |
| Overlapping campaigns | A move between two campaigns that share an attributed product, directly or through other campaigns, is refused. |
| No carryover | A week's spend affects only that week's sales; ads that keep selling in later weeks aren't modelled. |
| No portfolio total | Each campaign of a move is projected on its own line; no tool sums attributed sales across campaigns. |
| Spend, not budget | Inputs and projections are delivered weekly spend; a budget a campaign doesn't spend isn't modelled. |
| The "why" | The only explanation offered is next-dollar ROAS against observed average ROAS. |
| No backtest on real data | The gates and the recovery test run on synthetic dev data only; accuracy on customer data is unmeasured. |
| One curve all year | Each campaign has one curve over its 52 settled weeks; seasonality and creative changes don't get their own curves. |
Campaign figures themselves belong to the [campaign portfolio](../../ui/campaign-portfolio/README.md).

## 2. Where this fits

It refines the planned ML boundary in the L1 [architecture](../../architecture.md#capability-index).
The fit runs inside the Campaigns bake of the [preset artifact publisher](../../ui/preset-artifact-publisher.md);
no separate model host is used.

## 3. Black-box contract

| | |
|---|---|
| **Responsibility** | Fit each campaign once per Campaigns bake, store every record with its bake revision, and serve readouts and simulations from the stored records only. |
| **Inbound** | Settled weekly `ad_spend` and `attributed_revenue_14d` per campaign over the latest 52 complete settled weeks, and attributed sales per campaign and product for overlap groups, from CURRENT publications. The policy in [`contracts/saturation/campaign-spend-response.yaml`](../../../contracts/saturation/campaign-spend-response.yaml). |
| **Outbound** | Per Campaigns filter, a `spend_response` block (coverage, published and withheld counts, readouts). `POST /api/presentation/campaign-spend-response` (readout, cut, add or move). Chat tools `measurement_campaign_spend_response` and `measurement_simulate_spend_change`. Every figure is labelled attributed-not-incremental, projection, its range and its fitted spend range; every refusal carries server text and a next step. |
| **Owner** | `src/domain/saturation/` (pure fit, gates, readout, simulation), `src/adapters/outbound/spend_response_store.py` (read port), the Campaigns bake, the presentation handler and the measurement tool handler. |
| **Guarantee** | No figure outside the fitted spend range, no figure from a withheld curve, no attributed-sales total across two campaigns, and the page and chat state the same figures for one record. The browser and the chat model compute no figure. |

## Documentation map

- [Architecture](architecture.md) owns the components and the bake-to-answer flow.
- [Low-level design](low-level-design.md) owns the record, the gates' home, the interfaces and the risks.
- [ADR-164](../../decisions/adr-164-ship-a-gated-power-curve-spend-response-before-the-hierarchical-model.md) owns the method, gates, labels and the rejected options.
- [Campaigns solution](../../solutions/campaigns/README.md) owns what a buyer sees.
