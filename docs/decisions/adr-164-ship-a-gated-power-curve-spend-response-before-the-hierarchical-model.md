# ADR-164: Ship a gated power-curve spend response before the hierarchical model

Date: 2026-12-03
Status: Accepted (2026-12-04), owner decisions Q1 to Q6 and D-1 to D-5 on the saturation discovery
report (proposed 2026-12-03). Live on dev with synthetic data since 2026-12-04
([validation results](../../validation/RESULTS.md#campaign-spend-response-adr-164-on-dev--2026-12-04));
merged 2026-12-07 (PR #50, [Saturation](../capabilities/saturation/README.md)), and not deployed outside dev. Defers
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
7. **Served block and curve shards (render format 15; 16 adds the ROAS captions, item 11).** Each Campaigns filter body carries a
   `spend_response` block naming campaigns by display signature only; a curve shard body carries
   no canonical selector, and its custody rows name its entries' campaigns in order. A refused
   or failed read with a span still stores every campaign as `history_unavailable`; only a read
   that can't run, no settled week at all, or no shard count within the search cap that leaves
   every shard holding at least one record makes the block `unavailable`, and none of these refuses the Campaigns page.
8. **Bake-source reads as content-addressed objects (owner decision D-5, 2026-12-03).** The
   52-week reads would grow each Campaigns `BAKE_SOURCE#` pin item by about 240 KB per
   marketplace, so two marketplaces would pass DynamoDB's 400,000 B item limit and three the pin
   transaction's 4,000,000 B; campaign count doesn't matter. A smaller codec or paging inside the
   transaction would make estates that bake today fail closed, so both are rejected. Instead each
   row's encoded reads list is a create-once object `bake-reads/v1/<sha256>.json.gz` in the
   existing preset artifact bucket, written before the pin transaction, and the item keeps only
   its key and byte digest; a task refuses a missing or altered object as the fatal
   `durable_bake_source_manifest_invalid`. The Baker's role gains `s3:PutObject` and
   `s3:GetObject` on that prefix only, and the bucket expires it after 30 days. No marketplace
   ceiling remains for pin storage.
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
11. **Readout.** A published curve shows its average ROAS over usable weeks, its next-dollar ROAS
    (`b·a·s₀^(b−1)`, p10/p50/p90 over the stored draws), its fitted spend range and weeks, and a
    state: flattening when the refit's `b` p90 is below 0.85, else still rising. A withheld
    campaign shows its reason text and next step, never a code. The readout's average ROAS is
    observed over the fitted weeks; a change's ROAS at the old and new spend is the curve's,
    modelled. Their bases differ, so the policy owns two captions, "Average ROAS, fitted weeks
    (observed)" and "Modelled ROAS at weekly spend (projection)", refuses them equal, and page and
    chat carry them verbatim (2026-12-04).
12. **A modelled metric and two measurement tools.** `saturation_marginal_return` moves from
    `deferred` to a new `modelled` section of the metric dictionary, labelled "Next-dollar ROAS",
    with `served_by` naming the two tools; a generic measurement request for it is refused
    `served_by_tool`, naming them. `measurement_campaign_spend_response` (readout) and
    `measurement_simulate_spend_change` (a cut, an add, or a move when both campaigns are given)
    run on the existing measurement function, because the name prefix picks the answering
    Lambda. They read the same stored records through the same port and answer builders as the
    page route, so chat and the page state the same figures. Every figure carries the mandatory
    qualifiers attributed-not-incremental, projection, range and fitted range, plus no carryover
    on a change. The read grant is owner decision D-1: read-only, Campaigns prefixes only.
13. **The dialog.** A "Spend response" action on Campaigns opens the filter's block (coverage,
    published curves, withheld counts with each reason once); on campaign detail it opens that
    campaign's readout and a cut, add or move simulator. It shows only when the held body carries
    a block. The browser computes no figure.
14. **Bake time and memory.** The three spend-response reads run in the portfolio batch's one
    execution, so a Campaigns row is 29 plans in one phase and stays at 570 s; its source horizon
    is 433 days (52 weeks, a partial week and settlement). The fit runs once per variant bake,
    in the Baker's headroom between the 570 s certified budget and its 900 s timeout, in each of
    the four variants; `make accept-campaign-estate-local` bounds it at 60 s on 10,000 worst-case
    series. The weekly folds hold `max_weeks` slots per campaign, so they declare
    `per_key_slots` and are counted in resident memory (B_slot 12 B per slot, B_curve 7,785 B
    per fitted campaign, measured with tracemalloc), not in the longest daily window. Campaigns
    stays below Audiences, the binding row, so `BAKE_MAX_ROWS` stays 44,937. A curve shard holds
    at most 40 entries: 48 published entries at the widest stored floats are about 305 KB, over
    the 256,000 B artifact cap, and `make check-bakeability` refuses a value whose worst case is.
    **This amends [ADR-152](adr-152-read-page-sized-answers-in-sql-with-no-arbitrary-row-ceiling.md):**
    a fold with per-key slots is bounded by its slot count, and `BAKE_LONGEST_WINDOW_DAYS` stays 31.

## Alternatives considered

| Option | Why not |
|---|---|
| Build the October design (ADR-112, ADR-113) now | Needs hosted modelling, carryover and pooling evidence the product doesn't have; the owner chose the gated first version (Q1). |
| Refit at request time | Puts Athena reads and a bootstrap in the request path; stored records keep page and chat on one revision's figures. |
| Readout capabilities in the Campaigns parent transaction | A full segment already uses all 51 transaction items, so every full page would be refused. |
| Raise `BAKE_LONGEST_WINDOW_DAYS` to cover 52 weeks | Would multiply every page's streamed-row bound (`BAKE_LONGEST_WINDOW_DAYS × BAKE_MAX_ROWS`) about twelvefold; per-key-slot folds cost only their slots. |
| A new tool function and Gateway target | The measurement function already holds the reads, with D-1's grant added. |
| Columns in the window table | The curve is per campaign over 52 weeks, not per window; it would repeat in every window's rows. |
| A lake metric for next-dollar ROAS | It is a model output over stored draws, not an aggregate of a fact. |
| Keep it deferred | The owner asked for the capability; a gated version withholds where it can't be trusted. |
| Pairwise ASIN disjointness for moves | Per-campaign ASIN lists don't fit a curve shard; overlap groups are ADR-093's cluster rule (item 10). |

## Consequences

- Coverage needs spend variation: campaigns run at one steady spend are withheld, honestly.
- One refused or partial read withholds every campaign of that bake as `history_unavailable`.
- One refused, partial or overflowing products read (more than `BAKE_MAX_ROWS` distinct
  products) leaves every move unverified; one-campaign changes are unaffected. Every product row
  the read returns counts, a zero included, so a conversion-side (halo) ASIN row can join two
  campaigns; how many moves this refuses on customer data is unmeasured until one lands (Q4).
- Range accuracy is proven on synthetic dev data only until a customer lands data (Q4).
- No carryover is modelled (Q6): each week of a 4- or 8-week horizon shows the same projection,
  and weekly ranges don't add up to the horizon total's range. Both are labelled.
- Weeks with spend and no attributed sales withhold a campaign (`weeks_without_sales`); a later
  version can model them.
- One marketplace and currency per curve and per move; sharing pools are not modelled, only
  attributed-product overlap.
- Chat states `revision_changed` with the page's text, "Reopen the campaign"; it arises only
  when a move's two reads straddle a new bake, and the next chat turn reads the new revision.
- Use is measured by `presentation.campaign_spend_response` route invocations and the two tools'
  operations; v1 has no per-user measure.
- [ADR-088](adr-088-model-budget-pacing-and-pool-state-as-platform-neutral-snapshots.md),
  [ADR-090](adr-090-evaluate-budget-scenarios-at-request-time-over-stored-draws.md),
  [ADR-112](adr-112-fit-campaign-response-curves-with-a-hierarchical-adstock-and-hill-model.md)
  and [ADR-113](adr-113-publish-a-response-curve-only-after-held-out-identification-and-fragility-gates.md)
  stay Proposed and deferred; budget input (Ads API), carryover and pooling come with them.

## Review trigger

A customer lands data (measure coverage, Q4), or the October design's prerequisites are met.
