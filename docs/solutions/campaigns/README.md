# Campaigns

Find the Amazon Ads campaigns to scale, hold or cut, with the reasons behind each change one click away.

One of the [Adlytics AI solutions](../../../README.md#solutions). It deploys with the full sample, which is sample code and not production-ready: read [Cost](../../../README.md#cost) and [Security considerations](../../../README.md#security-considerations) first.

## Who it's for

| Reader | Question | Decision |
|---|---|---|
| Media buyer, at an agency or in-house | Which campaigns should get more or less? | Scale, hold or cut campaigns, in Amazon Ads |
| Brand or category manager | Which campaigns drove this week's change in spend or return? | What to ask the media buyer to change |

Every persona and view is listed in [who it is for](../../business-context.md#who-it-is-for).

## What you see

The screenshots come from a development deployment with synthetic data, in the light theme, captured in December 2026. Campaign names and figures are fictional. To regenerate them, see [capturing screenshots](../../../validation/README.md#regenerating-readme-screenshots).

![Campaigns page under the Performance hub, with its question Which campaigns should get more or less?, for all channels with 1 day, 7 days, 14 days and 30 days windows and a note that the data runs through Nov 12, 2026, a Spend response button, an answer sentence saying 60 campaigns spent 262,019 USD, up 6.5%, ad spend and impressions tiles with prior values and changes, attributed purchases and ROAS tiles reading Not added across channels, and the start of the Highest return and Lowest return lists with attributed ROAS and ad spend, one reading Name unavailable, with the assistant docked on the right](../../images/campaign-portfolio.png)

**Portfolio.** 60 campaigns spent 262,019 USD in the week, up 6.5%. Under All channels the tiles show only what can be totalled, spend and impressions, and ask for a channel before they show purchases and return, because one purchase can be credited to more than one channel. Highest return and Lowest return list single campaigns by their own attributed ROAS; a campaign with no name in the data reads "Name unavailable". The Contribution and Exposure cards, tagged Reading, are written by an Amazon Bedrock model from the page's figures. The Largest changes card, tagged Fact, is a fixed rule that lists the largest changes, with no model involved. Only published windows can be chosen ([temporal control](../../ui/temporal-control-contract.md)). See [campaign portfolio](../../ui/campaign-portfolio/README.md).

![Campaign detail for a Sponsored Products campaign: a back link, Campaign 1 of 29 by ad spend with a next-campaign link, a campaign search box, its marketplace, channel and window, a Spend response button, and tiles for attributed purchases, attributed ROAS, ad spend, impressions, clicks and click-through rate with prior values and changes, with the assistant docked on the right](../../images/campaign-detail.png)

**Campaign detail.** One campaign for the same window, with eight tiles against the prior window and four insight cards below them. Cost per click and per thousand impressions tell a campaign that got more expensive from one that stopped converting. A card with nothing worth saying reads "Nothing noteworthy" ([insight card states](../../ui/insight-presentation-contract.md#2-the-five-designed-card-states)), and ‹ › steps through the campaigns in the order you opened it from, here by ad spend.

### Close-ups

![Four campaign insight cards: Trend shape marked Reading, saying purchases climbed from 258 to 327 across the week; Efficiency drift and Delivery and outcome marked Nothing noteworthy in dashed outlines; and Next check marked Idea to check; the two filled cards each end with Read from the values this page already shows](../../images/insight-cards.png)

**Insight cards.** A filled card carries its tag and a reading. A card with nothing worth saying keeps its place in a dashed outline and says so, rather than disappearing. See [insight card states](../../ui/insight-presentation-contract.md#2-the-five-designed-card-states).

![Delivery tiles for one Amazon DSP campaign: attributed purchases, attributed ROAS, ad spend, impressions, clicks, click-through rate, cost per click and cost per thousand impressions, each with its prior value and change](../../images/campaign-delivery.png)

**Delivery tiles.** One Amazon DSP campaign's eight tiles, each against the prior window. Here cost per click rose 0.8% to 0.83 USD while cost per thousand impressions fell 1.0% to 85.61 USD.

![Campaigns table sorted by ad spend: a Late data note that states how days are bucketed with a See why link, a campaign search box, and the first three campaigns with ad spend, attributed ROAS, attributed purchases and click-through rate as a percentage, each with its change](../../images/portfolio-campaigns-table.png)

**Campaigns table.** Every campaign, ranked by the column you choose, so a media buyer can sort by return to find the ones to fix; "Find a campaign" searches every channel. The Late data note says how the source's days are bucketed, and See why opens the reason.

![Metric focus dialog for ad spend: the window total and change against the aligned prior, a daily chart, peak day, trough day, largest day move and window total, the largest per-campaign drivers, an interpretation, and a deep analysis with what stands out, three candidate readings and what would tell them apart](../../images/metric-focus-dialog.png)

**Opening a tile explains the change.** The drivers are the largest changes among the 50 campaigns with the most ad spend, of 60, with what the rest contributed. The deep analysis offers three readings and names the evidence that would tell them apart. Code computes the drivers; the model writes the interpretation and deep analysis from them, under the `metric-focus` prompt. See [metric focus](../../ui/metric-focus-contract.md#2-composition).

![Insight focus dialog for the portfolio's Contribution insight, marked Reading: a narration naming the campaigns with the largest spend gains and declines, then a deep analysis with what stands out, three candidate readings and what would tell them apart](../../images/insight-dialog.png)

**Opening an insight card shows the full reading**, so a team can check the reasoning before it acts. The text reads only figures the page already shows, or values worked from them, such as a difference. See [insight focus dialog](../../ui/insight-presentation-contract.md#3-clickable-cards-and-the-insight-focus-dialog).

![Daily ad spend chart for Nov 6 to 12, 2026, with axis values from 0 USD, a note to choose a channel to see purchases and ROAS over time, and a Show exact values disclosure](../../images/portfolio-trend-chart.png)

**Trend chart.** Daily spend plotted from zero, with the exact values one click away for anyone who needs to cite them.

### Spend response
Merged 2026-12-07 (PR #50); live on dev with synthetic data since 2026-12-04. It reads how a campaign's attributed sales flatten as its weekly spend rises, and projects a spend change within the spend it was fitted on; it is not a marketing-mix model, an incrementality measure or an optimiser ([what v1 does and doesn't, and its known gaps](../../capabilities/saturation/README.md#1-purpose-and-scope)). On dev, 40 of 60 campaigns have a published curve, covering 69% of fitted spend: the synthetic data plants a curve in those 40, and each of the other 20 is withheld for one of the four reasons ([validation results](../../../validation/RESULTS.md#realistic-campaign-data-on-dev--2026-12-08)).
![Spend response dialog for All channels, fitted on settled weeks 13 Oct 2025 to 11 Oct 2026, labelled Attributed, not incremental and Projection: 40 campaigns with a curve covering 69% of fitted spend, a Published curves table showing 20 of the 40, most flattening and two still rising, with next-dollar ROAS and its range, observed average ROAS and recent weekly spend, each with the weekly spend range it was fitted on, and a Not shown list giving each withheld reason with its count and next step](../../images/spend-response-dialog.png)
**On Campaigns**, the "Spend response" action shows which campaigns have a published curve, how much of the fitted spend they cover, and why the others are withheld, each reason once with its next step. Here 9 campaigns are withheld because their weekly spend hasn't varied enough, 8 because a curve didn't beat their average ROAS on held-out weeks, 2 because their spend brought no attributed sales, and 1 because too few settled weeks have both spend and sales.
![Spend response dialog for one Amazon DSP campaign: next-dollar ROAS 1.50× (1.46× to 1.54×) beside observed average ROAS 3.20×, recent weekly spend 5,868.91 USD, a flattening curve fitted on weekly spend of 2,171.67 to 6,032.86 USD, then an add of 100 USD a week for 4 weeks: weekly spend change, 0.00 USD not projected, an attributed sales change of 678.99 USD (−973.67 to 2,302.50 USD), modelled ROAS 2.70× to 2.68× with both ranges, a week-by-week table and the no-carryover and range notes](../../images/spend-response-simulation.png)
**On campaign detail**, it shows next-dollar ROAS with its range beside the observed average ROAS, and the weekly spend range the curve was fitted on. The simulator projects a cut, an add or a move to another campaign for 4 or 8 weeks. Adding 100 USD a week to this campaign projects 678.99 USD more attributed sales over 4 weeks. Its 80% range, −973.67 to 2,302.50 USD, includes normal week-to-week swings, so here it runs below zero.
- Every figure is labelled attributed, not incremental, and a projection, with its range. A change outside the fitted spend range is not projected.
- A move shows each campaign on its own line, with its attributed sales change and modelled ROAS now and after, each with its range, plus the net spend change. It never shows a combined sales total.
- The assistant answers the same questions from the same stored curves.
- See [Saturation](../../capabilities/saturation/README.md) and [ADR-164](../../decisions/adr-164-ship-a-gated-power-curve-spend-response-before-the-hierarchical-model.md).
## What it answers, and what it won't

| Ask it | Where |
|---|---|
| Which campaigns changed spend most this week? | Portfolio insight cards and the metric focus drivers |
| Which Sponsored Products campaigns have the highest attributed return? | Pick the channel, then sort the table by attributed ROAS |
| Did this campaign get more expensive, or stop converting? | Campaign detail: cost per click and per thousand impressions beside purchases |
| How is spend split across campaigns? | Insight cards, and the assistant on this page |
| Is this campaign flattening, and what would 500 USD more a week project? | Campaign detail: Spend response, or ask the assistant (merged 2026-12-07, live on dev) |

What it won't do:

- Claim retail impact, cause, incremental lift, or a return per campaign with each sale counted once. Returns here are Amazon-attributed, per channel ([campaign portfolio](../../ui/campaign-portfolio/README.md)).
- Total sales or return across channels; pick one channel first ([ADR-127](../../decisions/adr-127-serve-the-campaigns-channel-filter-from-render-only-siblings-of-one-bake.md)).
- Filter by brand. Use the campaign name filter instead.
- Project spend beyond the weekly range a campaign's curve was fitted on, carryover between weeks, a budget change, or a move between campaigns that share attributed products ([ADR-164](../../decisions/adr-164-ship-a-gated-power-curve-spend-response-before-the-hierarchical-model.md)).
- Rows in [Known limits](../../../README.md#known-limits): "Read the staleness note above the Campaigns table at a glance", "Ask chat for Amazon DSP cost per click" (the page shows it) and "Filter by brand…". Very large estates: [Sizing for large catalogs](../../../README.md#sizing-for-large-catalogs).

## Data it uses

| Source | What it supplies | Grain and windows | Freshness |
|---|---|---|---|
| [Amazon Marketing Cloud](../../sources/amc.md) | Per campaign: spend, impressions, clicks, Amazon-attributed purchases and sales, for Amazon DSP and sponsored ads | Daily per campaign, served as 1, 7, 14 and 30 days, each against the prior window. Spend response: weekly per campaign over the latest 52 settled weeks | AMC data lands about 48 hours late and keeps 13 months; attributed sales can be restated for up to 30 days; pages refresh when your pipeline lands a delivery |

No Vendor Central data is used, so this page fills in a customer deployment today.

## How it works

**Call-flow diagram — how the Campaigns page gets its figures and insight text.**

![Call-flow diagram: how the Campaigns page gets its figures and insight text, from your data to your browser. Your AMC pipeline, which you run from another AWS account, lands query results in the data lake, where they are checked against the data contracts. Each new version starts a page bake on AWS Lambda and Amazon Athena that computes every campaign for each window and channel and stores the finished pages. The sign-in and page API, on Amazon CloudFront, AWS WAF, Amazon Cognito and Lambda, serves the current page to the Campaigns portfolio, table and campaign detail in your browser. For the Contribution, Divergence and Exposure cards and the campaign-detail cards, the API gives an Amazon Bedrock model the page's own figures and gets back insight text, kept per page revision; the model follows a prompt version that is active only after its calibration passes. The Largest changes card is a fixed rule computed from the page's figures, with no model. By default pages refresh one at a time; the opt-in operational status plane, once cut over to GRAPH mode, refreshes every affected page as one set.](diagrams/how-it-works.svg)

> **Takeaway.** Figures come from the bake. Most insight cards explain them in text a model writes from a prompt that passed calibration, under the [no invented figures](../analytics-assistant/README.md#how-it-stays-trustworthy) rule; Largest changes is a fixed rule with no model.

- Your pipeline lands AMC query results, and the [platform](../platform/README.md) checks and publishes each delivery. Each new version bakes the page for every window and channel; by default pages refresh one at a time, and the opt-in operational status plane refreshes affected pages as one set once the operator cuts it over to `GRAPH` mode ([cutover](../../capabilities/operational-data-flow-status/operator-tools.md#cut-over-to-graph-mode)), live-accepted only in the dev environment.
- The bake covers the whole estate: the table is stored as ranked segments for each sortable column, so a large account pages through every campaign ([ADR-071](../../decisions/adr-071-reach-the-full-campaign-estate-through-baked-ordered-segments.md), [ADR-145](../../decisions/adr-145-serve-ten-thousand-campaigns-with-a-sharded-roster-and-streamed-writes.md)).
- The Contribution, Divergence and Exposure cards and the four campaign-detail cards are filled by direct Amazon Bedrock calls from the page's own figures, kept per page revision ([ADR-068](../../decisions/adr-068-fill-declared-insight-slots-with-direct-structured-model-calls.md), [ADR-076](../../decisions/adr-076-tier-insight-narration-across-card-and-deep-dive-models.md)). A prompt version is used only after it passes calibration ([ADR-069](../../decisions/adr-069-version-insight-prompts-in-a-calibration-gated-registry.md)).
- The Largest changes card is a fixed rule with no prompt: it lists the largest server-ranked changes ([`portfolio-movers.yaml`](../../../contracts/insights/portfolio-movers.yaml)).
- A ratio over zero, such as return with no spend, is served as absent rather than as a number ([ADR-087](../../decisions/adr-087-serve-a-ratio-over-a-zero-denominator-as-typed-absent.md)).

## Deploy it

- It deploys with the full solution; there is no separate deploy. Follow the hub's [Quickstart](../../../README.md#quickstart) and [Deploy](../../../README.md#deploy), which use `make deploy-all`.
- The page fills once your AMC deliveries land; [Load your data](../../../README.md#load-your-data) says how.
- For more campaigns than the default bake memory covers, follow [Sizing for large catalogs](../../../README.md#sizing-for-large-catalogs).

## Adapt it

| To change | Edit | Then run |
|---|---|---|
| The page's tiles, table columns or windows | Page `campaigns` in [`presentation/pages/v2/pages.yaml`](../../../presentation/pages/v2/pages.yaml) | The "page or preset view" row of [Extend it](../../../README.md#extend-it) |
| Insight cards and their prompts | [`contracts/insights/`](../../../contracts/insights/), [`contracts/prompts/insights/`](../../../contracts/prompts/insights/) | The "insight narration" row; activate the new version in [Prompt administration](../../ui/prompt-administration/README.md) |
| A metric | [`contracts/shared/metric-dictionary.yaml`](../../../contracts/shared/metric-dictionary.yaml) | The "metric" row |
| Spend response gates, labels or horizons | [`contracts/saturation/campaign-spend-response.yaml`](../../../contracts/saturation/campaign-spend-response.yaml) | `make validate-contracts`; any change also bumps `CAMPAIGN_PRESET_RENDER_FORMAT` ([ADR-164](../../decisions/adr-164-ship-a-gated-power-curve-spend-response-before-the-hierarchical-model.md)) |

## Learn more

- Page designs: [campaign portfolio](../../ui/campaign-portfolio/README.md) and its [low-level design](../../ui/campaign-portfolio/low-level-design.md), [metric focus](../../ui/metric-focus-contract.md), [insight presentation](../../ui/insight-presentation-contract.md), [visual narration](../../ui/workspace-assistant.md#5-page-owned-visual-narration).
- Decisions: ADR-068, ADR-069, ADR-071, ADR-076, ADR-087, ADR-127, ADR-145 and ADR-164, linked above.
- Related solutions: [Performance](../performance/README.md), [Analytics assistant](../analytics-assistant/README.md), [Platform](../platform/README.md).
