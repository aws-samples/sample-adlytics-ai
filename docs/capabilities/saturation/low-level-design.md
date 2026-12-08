# Saturation — low-level design

Previous: [Architecture](architecture.md).

## 6. Interfaces and contracts

| Interface | Contract |
|---|---|
| Policy | [`contracts/saturation/campaign-spend-response.yaml`](../../../contracts/saturation/campaign-spend-response.yaml), checked by `make validate-contracts`. A value change bumps `CAMPAIGN_PRESET_RENDER_FORMAT`, so stored curves match the deployed policy. |
| Stored record | Per campaign: outcome and reason, usable and settled weeks, first and last usable week, fitted spend min and max, reference spend, average ROAS, overlap group; for a published curve also state, 200 draws, point fit and residuals. Spend to cents, other floats to 5 significant digits, at construction. |
| Served block | `spend_response` in each Campaigns filter body (render format 17): status or unavailable reason, variant, revision, shards, span, labels, freshness, currency, published and shown counts, counts per reason, share of span spend with a curve, up to 20 readouts. Campaigns are named by display signature only. |
| Curve shards | Siblings `all/spend-response/segment-N` of the revision, each `{kind: campaign_spend_response_shard, parent_revision, shard, entries}`; custody rows name each entry's campaign. |
| Read port | `SpendResponseReadPort.curve(StoredCurveRequest)` returns the record, span, revision and freshness, or a typed unavailable reason. |
| Page route | `POST /api/presentation/campaign-spend-response` with `{session_id, selection_reference}` or `{session_id, move}`; answers `readout`, `simulated` or `refused` with every figure as `{value, display}`. |
| Chat tools | `measurement_campaign_spend_response`, `measurement_simulate_spend_change` ([`contracts/generated/tools.json`](../../../contracts/generated/tools.json)); basis `MODELLED`; mandatory qualifiers `ATTRIBUTED_NOT_INCREMENTAL`, `PROJECTION`, `RANGE`, `FITTED_RANGE`, `NO_CARRYOVER` on a change, and `SEPARATE_LINES` on a move. A change, and each campaign of a move on its own line, states its modelled ROAS now and after with the p10–p90 range. The agent prompt forbids a net or combined direction across separate lines, rounded bounds and advice no tool returned; calibration cases `spend_*` in `validation/evaluation-v4-cases.json` grade those answers down. |
| Metric | `saturation_marginal_return` ("Next-dollar ROAS") in the `modelled` section of [`metric-dictionary.yaml`](../../../contracts/shared/metric-dictionary.yaml), served only by the two tools. |
| Dev data | 40 dev campaigns carry a planted curve and every converting campaign attributes one product family ([dev seeding §2](../../concepts/dev-seeding.md#2-declared-per-entity-scenario-shapes)). |

## 7. Concepts applied

- [Preset artifact publisher](../../ui/preset-artifact-publisher.md): bake, siblings, custody and serving gate.
- [Publication State](../publication-state/README.md): CURRENT reads and freshness.
- [Observability](../../concepts/observability.md): route operation `presentation.campaign_spend_response` and the two tool operations.

## 8. Decisions

- [ADR-164](../../decisions/adr-164-ship-a-gated-power-curve-spend-response-before-the-hierarchical-model.md): method, gates, stored records, simulation, moves, tools and dialog.
- [ADR-093](../../decisions/adr-093-treat-overlap-clusters-and-sharing-pools-as-joint-units.md) (Proposed): the overlap-cluster rule moves follow.
- [ADR-127](../../decisions/adr-127-serve-the-campaigns-channel-filter-from-render-only-siblings-of-one-bake.md): no attributed-sales total across campaigns.

## 9. Risks and open questions

- The fit's bake time on the Lambda is unmeasured until dev: about 28 s for 10,000 campaigns locally, inside the Baker's 330 s headroom over its 570 s budget [measured locally, 2026-12-03].
- Coverage on customer data is unmeasured until a customer lands data; range accuracy is proven on synthetic data only.
- A conversion-side (halo) product can join two campaigns' groups and refuse their move; the refusal rate on customer data is unmeasured.
- v1's known gaps are listed in the [README](README.md#known-gaps); carryover, zero-sales weeks, budget input and sharing pools wait on the deferred October design.
