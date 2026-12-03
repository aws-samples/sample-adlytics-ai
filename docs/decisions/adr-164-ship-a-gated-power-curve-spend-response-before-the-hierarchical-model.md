# ADR-164: Ship a gated power-curve spend response before the hierarchical model

Date: 2026-12-03
Status: Proposed (2026-12-03), owner decisions Q1 to Q6 and D-1 to D-4 on the saturation discovery
report. Being built on `feat/saturation-v1`; accepted once live on dev on synthetic data. Defers
[ADR-088](adr-088-model-budget-pacing-and-pool-state-as-platform-neutral-snapshots.md),
[ADR-090](adr-090-evaluate-budget-scenarios-at-request-time-over-stored-draws.md),
[ADR-112](adr-112-fit-campaign-response-curves-with-a-hierarchical-adstock-and-hill-model.md) and
[ADR-113](adr-113-publish-a-response-curve-only-after-held-out-identification-and-fragility-gates.md), which stay Proposed.

## Context

Vendors ask how a campaign's attributed sales respond to its weekly spend, and what a cut or an add
would do. The October design (hierarchical curves with carryover) needs data and modelling the
product doesn't have yet. The owner approved a simple gated first version that publishes a curve
only where it beats a straight line on held-out weeks, and withholds it with a reason otherwise,
as the demand forecast does ([ADR-157](adr-157-show-chronos-2-only-where-it-beats-both-simple-models.md)).

## Decision

1. **Method.** Per campaign, `ln sales = ln a + b ln spend` on usable weeks: complete settled ISO
   weeks (ending at least the largest restatement window, 30 days, before the last data day; at
   most the latest 52) with spend > 0 and attributed sales > 0. Every gate value, reason, text,
   label and numeric rule lives in `contracts/saturation/campaign-spend-response.yaml`.
2. **Publish gate, first failure wins.** In the policy's order: history unavailable, no attributed
   sales, too few settled weeks (24 = 16 fit + 8 held out), weeks without sales, too little spend
   variation, not delivering recently, no better than a straight line (held-out MAE above 0.90 of
   constant ROAS's, or the fit-week or refit bootstrap's `b` p10 ≤ 0 or p90 ≥ 1), range not
   reliable (fewer than half of held-out week-to-week changes inside the p10–p90 predictive band).
   Each reason has server text and a next step.
3. **Deterministic draws.** 200 bootstrap draws over weeks, one `shake_256` call per attempt over
   `{seed}|{campaign}|{span_start}|{span_end}|{stream}|{attempt}`, streams `gate`, `publish` and
   `simulate`; invalid resamples are replaced up to 800 attempts. Nearest-rank quantiles.
4. **Stored records per bake revision.** The Campaigns bake fits each campaign once and writes every
   record (spend rounded to cents, every other figure to 5 significant digits; draws and
   residuals as `array('d')`) as curve shards of
   its own revision. The page and chat read them through one port; nothing is refit at request
   time. A policy value change bumps `CAMPAIGN_PRESET_RENDER_FORMAT`, so curves always match the
   deployed policy.
5. **Simulation.** Input is a change in delivered weekly spend (Q3), from the reference spend (mean
   of the latest 4 span weeks, paused weeks included, clipped to the fitted range). The change is
   clipped to the fitted range and the rest is stated as not projected; cuts below the lowest
   fitted week aren't projected. Weekly entries for 4 or 8 weeks show the same one-week projection
   because no carryover is modelled (Q6); the horizon total's range isn't the sum of the weekly
   ranges. A move between two campaigns runs only when they are in different attributed-product
   overlap groups (D-4, item 10); otherwise it is refused, and each campaign's change shows on its
   own line with a net spend total, never a combined sales total (Q2).
6. **Labels.** Every figure is labelled attributed, not incremental; a projection; its range; and
   the spend range and weeks it was fitted on.
7. **Served block and curve shards (render format 15).** Each Campaigns filter body carries a
   `spend_response` block naming campaigns by display signature only; a curve shard body carries
   no canonical selector, and its custody rows name its entries' campaigns in order. A refused
   or failed read with a span still stores every campaign as `history_unavailable`; only a read
   that can't run, no settled week at all, or no shard count within the search cap makes the
   block `unavailable`, and none of these refuses the Campaigns page.
8. **Bake-source pin (pending owner decision D-5).** The 52-week reads grow each Campaigns
   `BAKE_SOURCE#` pin item by about 240 KB per marketplace, so two marketplaces pass DynamoDB's
   400,000 B item limit and three pass the pin transaction's 4,000,000 B; campaign count doesn't
   matter. Today's pin bakes up to five marketplaces, so a smaller codec or paging inside the
   transaction would make larger estates fail closed, and both are rejected. The proposed fix
   stores each row's reads content-addressed under `bake-reads/` in the existing artifact bucket
   with only the digest in the item; until it is decided the production bake doesn't run the
   spend-response reads.
9. **One read port and one page route.** `POST /api/presentation/campaign-spend-response` takes
   `{session_id, selection_reference}` for a readout, or `{session_id, move}` with exactly one of
   `from_reference` (a cut) or `to_reference` (an add), a `weekly_amount` of at most two decimal
   places and a declared `horizon_weeks`. It redeems the served row's capability with the campaign
   detail checks unchanged and reads the stored record of the parent block's revision through
   `SpendResponseReadPort`. The store shares the page's serving gate and attested custody reads
   (`adapters/outbound/preset_artifact_reads.py`), so it never serves a generation or bytes the
   page refuses. A withheld campaign, a change outside the fitted range and every unavailable
   store (`read_refused`, `store_unavailable`, `not_baked`, `revision_changed`, `not_in_bake`,
   `malformed`) answer 200 `refused` with the policy's text and next step and no figure; a
   `malformed` read is also logged as a warning. A `move` with both endpoints redeems both row
   capabilities, which must name one Campaigns variant and revision (else `revision_changed`).
10. **Two-campaign moves (D-4).** The bake reads attributed sales at `(campaign, product,
    marketplace)` over exactly the span, under the weekly reads' acceptance, and joins campaigns
    that share an attributed product into overlap groups (connected: linked directly or through
    other campaigns, ADR-093's cluster, Q5). Each stored record carries its group, or none when
    that read failed, so a failed read never changes a curve. A move runs only between two
    published curves in one marketplace and different groups; otherwise it is refused, in order,
    with the withheld campaign's reason and side, `different_marketplace`, `overlap_unverified`
    (no group) or `products_overlap` (one group). It moves one common amount, the asked amount
    limited by how far the source can fall and the target can rise inside their fitted ranges,
    and states the rest once as not projected. The answer shows each campaign's own readout and
    one-campaign change, the net spend change, and no attributed-sales total across them (Q2).
    Refusal text says single-campaign projections can't stand in for a move. A group is stricter
    than pairwise disjointness: two campaigns with no common product but linked through a third
    are refused. It is chosen because it is ADR-093's cluster rule the owner approved in Q5, and
    one number per record fits a curve shard where per-campaign ASIN lists would not.

## Consequences

- Coverage needs spend variation: campaigns run at one steady spend are withheld, honestly.
- One refused or partial read withholds every campaign of that bake as `history_unavailable`.
- One refused, partial or overflowing products read (more than `BAKE_MAX_ROWS` distinct
  products) leaves every move unverified; one-campaign changes are unaffected. Every product row
  the read returns counts, a zero included, so a conversion-side (halo) ASIN row can join two
  campaigns; how many moves this refuses on customer data is unmeasured until one lands (Q4).
- Range accuracy is proven on synthetic dev data only until a customer lands data (Q4).
