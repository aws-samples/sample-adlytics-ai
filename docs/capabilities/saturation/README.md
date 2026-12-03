# Saturation

| | |
|---|---|
| **Level** | L2 — capability overview |
| **Status** | Campaign spend response v1: built on `feat/saturation-v1` (2026-12-03), not yet deployed. The production bake runs the weekly reads only after owner decision D-5 (bake-source reads storage); until then every Campaigns body carries `spend_response: null` and the page and chat answer `not_baked`. Accepted once live on dev on synthetic data. |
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

Not in scope: incremental or causal effects, budget changes (input is delivered spend), carryover
between weeks, sharing pools, and budget optimisation ([ADR-164](../../decisions/adr-164-ship-a-gated-power-curve-spend-response-before-the-hierarchical-model.md)).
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
