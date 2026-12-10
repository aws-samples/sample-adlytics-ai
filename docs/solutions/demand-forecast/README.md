# Demand forecast

> **A customer deployment can't show a forecast yet.** Amazon's forecast arrives through Vendor Central's Data Kiosk, and no Data Kiosk connector ships yet. Only the dev environment, with synthetic deliveries, has it. See [Status](#status).

See Amazon's own weekly demand forecast for each product you manufacture, in units at mean, P70, P80 and P90 over a dated 4-, 8- or 13-week window, and an estimate of how many units Amazon may order from you over your lead time.

One of the [Adlytics AI solutions](../../../README.md#solutions). It deploys with the full sample, which is sample code and not production-ready: read [Cost](../../../README.md#cost) and [Security considerations](../../../README.md#security-considerations) first. It runs on the shared [platform](../platform/README.md) and reads the same Vendor Central sources as [Retail health](../retail-health/README.md).

## Who it's for

| Reader | Question | Decision it leads to |
|---|---|---|
| Brand or category manager | How much does Amazon expect each product to sell in the 4, 8 or 13 weeks starting on the date shown? | Which products to push, and what to raise with Amazon |
| Vendor or supply planner | How wide is Amazon's range, and how many units might Amazon order over my lead time? | How much stock to plan for Amazon's orders |

Every persona and view is listed in [who it is for](../../business-context.md#who-it-is-for). The product is read-only: every decision is made in your own tools.

## What you see

These screenshots come from a development deployment with synthetic data, in the light theme, captured on 2026-12-09 with the Adlytics model switched off, the default. Products, ASINs and figures are fictional. To regenerate them, see [regenerating README screenshots](../../../validation/README.md#regenerating-readme-screenshots).

![Amazon's view of the Demand forecast tab under Retail health, with its question What demand should I plan for?: 13 weeks of Amazon's forecast, chips for 28 products and Amazon forecast (Vendor Central), the labels Accuracy not yet measured and Retrieved Dec 9, 2026, and 4 weeks, 8 weeks and 13 weeks with 13 weeks chosen; then Check these first, largest forecast demand ordered by Amazon's 13-week mean, with a Find any product by ASIN box, a Totals label marked 1P sell-through, and a table ranking Northstar Home Product 8 first at a 13-week mean of 17,662 units and a P90 of 23,843, with the assistant docked on the right](../../images/demand-forecast.png)

**Which products to plan for first.** The opening view ranks products by Amazon's 13-week mean and shows each product's 13-week mean, P70, P80 and P90, labelled as 1P sell-through, and opens any product by its exact ASIN. See the [page design](../../capabilities/forecasting/low-level-design.md#demand-forecast-page).

![Amazon's forecast for Northstar Home Product 8, ASIN B0FIXTUR08, opened from Check these first: Back to Demand forecast, the chips Amazon forecast (Vendor Central), Accuracy not yet measured and Retrieved Dec 9, 2026, the week control on 13 weeks, a chart of Amazon's forecast by week with the mean as a dashed line inside a P70 to P90 band, labelled 1P sell-through, and the weekly table starting with the week of Nov 8, 2026: mean 1,319, P70 1,451, P80 1,583 and P90 1,781 units, with the assistant docked on the right](../../images/demand-forecast-product.png)

**One product's forecast.** A product opens on its own link (`?asin=`), which the browser's Back closes. It shows Amazon's weekly mean and P70 to P90 range as a chart and a table, its 4-, 8- and 13-week totals and the sell-in estimate.

## What it answers, and what it won't

What it answers, from Amazon's forecast (the default):

- For each product and each week of a 13-week window starting on Amazon's week 0 (for example "13 weeks starting Nov 8, 2026"): Amazon's forecast of customer demand on Amazon, in units, as a mean and P70, P80 and P90 percentiles. Weeks of the window can already have passed when you read it.
- The 4-, 8- and 13-week total of each band. A mean total is the sum of weekly means. A P70, P80 or P90 total adds that percentile week by week, so it is an upper sum, not the percentile of the total, and the page says so.
- **The 1P sell-in estimate.** For the chosen band (P80 by default; P70 or P90 selectable): that band summed over your lead time rounded up to whole weeks, minus Amazon's sellable on-hand units, minus your open purchase-order units. Every input is shown with its stream and the day it was retrieved. In-transit units are shown and never subtracted. It is labelled an estimate, never what Amazon will order. When an input is missing it is withheld with the reason: no lead time, a lead time past Amazon's 48 forecast weeks, no on-hand or open purchase-order figure, the product missing from the sourcing data, or the forecast and sourcing data retrieved on different days.
- **The stream of every figure:** 1P sell-through (the forecast), 1P sell-in (open purchase orders, lead time, confirmed, submitted and net received units, and the sell-in estimate) or Amazon inventory (sellable on-hand and in-transit units).
- **Accuracy:** "Accuracy not yet measured" on every forecast band and total. Amazon publishes no accuracy for it; [ADR-157](../../decisions/adr-157-show-chronos-2-only-where-it-beats-both-simple-models.md) (amendment 2026-12-09) defines how it will be scored from 13 weekly snapshots.
- Whether a product is in Amazon's forecast, and whether the forecast is fresh: when it was retrieved, when it was last published, how the last run ended, and when the next check runs.

Where you see it:

- **The Demand forecast tab in the Retail hub** (`/demand-forecast/`). Pills name the source, "Amazon forecast (Vendor Central)", and "Accuracy not yet measured". "Check these first" ranks products by Amazon's 13-week mean, beside one search box that finds any product by exact ASIN, and Browse all lists every product with a pager. A product opens on its own link with a chart of the mean and the P70 to P90 range, a weekly table and a totals table with Mean, P70, P80 and P90 columns, and the sell-in panel with its band control.
- **In chat.** Four tools read the same stored figures: `forecast_amazon_list_asins` (the top page, or one product by its ASIN), `forecast_amazon_query_asins` (weekly bands for one to five products), `forecast_amazon_compare_asins` (two to five products' totals side by side) and `forecast_sell_in_estimate` (the estimate and its inputs for one to five products).
- **Through the API.** `GET /api/amazon-forecast` and `GET /api/amazon-forecast/status`, open to any signed-in user ([read API](../../capabilities/forecasting/low-level-design.md#read-api)).

**The Adlytics model (Chronos-2) forecast, off by default.** A deployment that switches it on (`ADLYTICS_DEMAND_FORECAST_CHRONOS_ENABLED`) also runs the weekly Chronos-2 forecast of ordered and shipped units, shipped revenue and Amazon wholesale cost, backtested against SeasonalNaive and ETS ([ADR-157](../../decisions/adr-157-show-chronos-2-only-where-it-beats-both-simple-models.md)). The page then shows a source control, its four `forecast_` chat tools and the `/api/demand-forecast` routes serve, and every figure it shows is labelled 1P sell-through. Switched off, its compute stack is not deployed, its routes and tools are refused, and its stored forecasts are kept.

What it won't do:

- **Mix two forecasts in one answer.** A page view and a chat answer each use one source. Chat refuses a turn whose tool calls read both (`FORECAST_SOURCE_MIXED`).
- **Say what Amazon will order.** The sell-in estimate is arithmetic on Amazon's figures and yours, done once by the publisher; it is not a purchase order.
- **Derive revenue or cost from units.** Amazon's forecast is in units only, and none is derived ([ADR-165](../../decisions/adr-165-default-the-demand-forecast-to-amazons-data-kiosk-forecast.md)).
- **Show the 48-week horizon.** Amazon forecasts 48 weeks; the page and tools show 13, and the sell-in estimate uses all 48.
- **Forecast for a distributor, or separate Amazon Business and Fresh.** See [Known limits](#known-limits).
- **Compute a figure at read time.** The page, the tools and the API serve only the figures the publisher stored; the assistant never computes, totals or estimates a figure ([ADR-163](../../decisions/adr-163-serve-demand-forecasts-and-status-through-a-read-api.md)).

## Status

As of 2026-12-09. Each slice ships on its own.

| Slice | What it adds | Status |
|---|---|---|
| 1 to 3 | The Adlytics model (Chronos-2) forecast: engine, publish gate and store, page, chat tools and read API | Merged. Accepted in dev on synthetic data on 2026-11-15, 2026-11-18 and 2026-11-19 ([dated result](../../../validation/RESULTS.md#demand-forecast-slice-1-acceptance-on-landed-history-on-dev--2026-11-15)) |
| Data Kiosk forecast | Amazon's forecast as the default, the sell-in estimate, stream labels, and the switch that turns the Adlytics model off ([ADR-165](../../decisions/adr-165-default-the-demand-forecast-to-amazons-data-kiosk-forecast.md)) | In review. Accepted in dev on synthetic Data Kiosk deliveries on 2026-12-09 and 2026-12-10, with the known limits below ([dated result](../../../validation/RESULTS.md#data-kiosk-demand-forecast-on-dev--2026-12-09-to-2026-12-10)) |
| 4 | A Vendor Central connector (Selling Partner API, SP-API) that runs the Data Kiosk queries, so a customer deployment can load the data | Next |

## Data it uses

| Data | What it gives the forecast | Grain |
|---|---|---|
| Data Kiosk `manufacturingView` ([`vendor-demand-forecast`](../../../contracts/vendor-central/vendor-demand-forecast.yaml)) | Amazon's weekly forecast, mean, P70, P80 and P90 units, weeks 0 to 47, into `fct_vendor_demand_forecast` | Product, marketplace, weekly snapshot and forecast week |
| Data Kiosk `sourcingView` ([`vendor-sourcing-inventory`](../../../contracts/vendor-central/vendor-sourcing-inventory.yaml)) | Open purchase-order units, vendor lead time, confirmed, submitted and net received units, and sellable on-hand and in-transit units, into `fct_vendor_sourcing_inventory` | Product, marketplace and weekly snapshot |
| Vendor Central product hierarchy | Product titles | Product |

Data Kiosk keeps only the current forecast, so every weekly retrieval is kept as its own snapshot and never overwritten. The policy, including the windows, the bands and the sell-in rule, is [`contracts/forecasting/amazon-demand-forecast.yaml`](../../../contracts/forecasting/amazon-demand-forecast.yaml). The source facts and queries are in [Vendor Central](../../sources/vendor-central.md). The Adlytics model reads the Vendor Central sales and traffic reports instead ([`demand-forecast.yaml`](../../../contracts/forecasting/demand-forecast.yaml)).

## How it works

**Call-flow diagram — how the Demand forecast page and chat tools get Amazon's forecast figures.**

![Call-flow diagram: how the Demand forecast page and chat tools get Amazon's forecast figures. Weekly Vendor Central Data Kiosk deliveries, Amazon's demand forecast and its sourcing and inventory view, arrive as nested JSON Lines; a customer deployment can't load them yet, and the dev environment holds synthetic ones. The governed load path reads each delivery and refuses a distributor's error document. The governed data lake keeps every weekly retrieval as its own snapshot, never overwritten. A daily EventBridge Scheduler check runs the Amazon forecast publisher on AWS Lambda, which reads the newest forecast and sourcing snapshots, computes the totals and the sell-in estimates once, and publishes one immutable generation to the forecast store in Amazon DynamoDB under its own CURRENT pointer. The forecast read function serves stored values through two GET routes on the HTTP API, behind the session authorizer, to the Demand forecast page in the signed-in user's browser. The forecast tool function runs the same read service behind AgentCore Gateway, which carries the user's identity, and returns the stored figures to the Amazon Bedrock AgentCore agent, whose answer appears in chat beside the page. The Adlytics model (Chronos-2) forecast is off by default; switched on, its own weekly run writes separate generations to the same store, served by its own routes and tools, and no answer blends the two. Nothing is computed at read time; display rounding is the only arithmetic.](diagrams/demand-forecast.svg)

> **Takeaway.** Every forecast figure, including the sell-in estimate, is computed once by a publisher and stored; the page and the assistant only read what was stored.

Amazon's forecast:

- **Land.** Each weekly Data Kiosk delivery lands as nested JSON Lines through the governed load path, as a snapshot keyed by the day it was first observed. A distributor's error document is refused (`DATA_KIOSK_ERROR_DOCUMENT`).
- **Publish.** A daily Lambda publisher reads the newest forecast and sourcing snapshots, validates each product's weeks and bands, computes the totals and sell-in estimates in domain code, and writes one immutable generation to the existing forecast table under its own fenced `CURRENT` ([ADR-158](../../decisions/adr-158-store-demand-forecasts-as-immutable-generations-under-one-fenced-current.md)). An unchanged input publishes nothing new.
- **Serve.** The read function behind `/api/amazon-forecast` and the forecast tool function read only those stored items, so the page and the assistant show the same figures ([ADR-163](../../decisions/adr-163-serve-demand-forecasts-and-status-through-a-read-api.md) amendment).

## Known limits

- **A customer deployment has no Amazon forecast.** No Data Kiosk connector ships yet; until slice 4, only the dev environment, with synthetic deliveries, has it. See **Load Amazon's demand forecast in a customer deployment** in the hub's [Known limits](../../../README.md#known-limits).
- **Manufacturers only.** A vendor that only distributes gets no Amazon forecast; the page says none was published.
- **No Amazon Business or Fresh split.** Data Kiosk's forecast has no selling-program selector.
- **Accuracy not yet measured.** The scorer is a follow-up ([ADR-157](../../decisions/adr-157-show-chronos-2-only-where-it-beats-both-simple-models.md) amendment).
- **New-product coverage is unproven.** Whether Amazon forecasts a newly launched ASIN hasn't been measured on a live account.
- **One marketplace.** Lines for other stores in a delivery are not loaded.
- **The sell-in estimate needs both weekly retrievals on the same UTC day,** or it is withheld.
- **Products are found by exact ASIN only.** There is no search by product name.
- **Chat doesn't page through the catalog.** `forecast_amazon_list_asins` returns the top page and finds any other product by its ASIN; the page and the API page through every product.
- **Weekly only.** There is no daily forecast.
- **Chat can add its own reading to a negative on-hand.** Amazon counts backorders as negative units in sellable on-hand, and the tool says so. As of 2026-12-10 on dev, chat states the figure and that meaning correctly, then adds an unsupported reading of its own (for example, that Amazon owes customers more units than it has).
- **With both forecasts on, chat doesn't default to Amazon's.** As of 2026-12-09 on dev, with synthetic data, a 13-week forecast question that named no source was answered from the Adlytics model. The answer used one source and was labelled with it. Name the source in the question.
- **With both forecasts on, a refused blend gives its own reasons.** Asked to combine the two forecasts into one number, chat refuses with no figure, but the refusal can cite differences between the models that no tool returned; evaluation grades it Unsupported.
- **With both forecasts on, two Adlytics model answers are worse than before.** As of 2026-12-09 on dev, with synthetic data, the six-product comparison and the weekly-demand answer from the Adlytics model were graded Unsupported; both were Grounded on 2026-11-19. They are not pre-existing. The weekly-demand figures match the stored values; the wording is what was graded down. The follow-up that fixes the Adlytics model's chat answers must make both Grounded again before anyone recommends switching that model on.
- **With the Adlytics model switched on,** its own limits apply: products with too little history are withheld, one product's forecast can change when another joins the catalog ([ADR-160](../../decisions/adr-160-mount-the-jumpstart-chronos-2-artifact-and-enforce-isolation-in-iam.md)), and a run forecasts at most 200,000 products ([Weekly demand forecast](../../../README.md#weekly-demand-forecast)).

## Deploy it

- **It deploys with the full sample.** `make deploy-all` creates the Amazon forecast publisher's stack, the read function in the API stack and the forecast tool in the agent stack, and keeps the retained forecast table. Follow the hub's [Quickstart](../../../README.md#quickstart) and [Deploy](../../../README.md#deploy).
- **The Adlytics model is a per-deployment switch,** off unless `ADLYTICS_DEMAND_FORECAST_CHRONOS_ENABLED=true` in `.env`. Switched on, it needs a SageMaker Processing quota, whose default is 0; see [Prerequisites](../../../README.md#prerequisites). Switching it off after it ran does not delete its compute stack: that is a separate `cdk destroy` of `Adlytics-DemandForecast-<env>`, and its stored forecasts stay.
- **Its processing bucket and forecast table are retained** on teardown; see [Clean up](../../../README.md#clean-up).

### Test the Adlytics model's weekly schedule without waiting

With the Adlytics model switched on:

- **Start the scheduled path yourself.** Start the state machine `adlytics-<env>-demand-forecast` with the input `{"scheduled_time": "<UTC time>"}`, for example `2026-11-19T13:00:00Z`. The run takes its check date and run ID from that time, exactly as a Scheduler delivery does.
- **A future time is allowed.** It runs that day's check now, including the Thursday slot. The input build re-selects with today's date and refuses `SELECTION_MOVED` if the input differs, so nothing is published from data that isn't landed yet.
- **It takes that date's run ID, receipts and slot.** If the manual start published, the real Thursday delivery should then end `no_op_same_input` on the same input, or hold with `slot_already_consumed` on a new one.
- **A manual start that didn't publish can fail that date's real delivery.** If it ended `no_op_same_input` and the input then changes, the real delivery conflicts with its receipt, fails and raises `DemandForecastRunFailed`.
- **The real delivery still proves the eventing.** A manual start proves the run; only a Scheduler delivery proves the schedule, its role and its input. Read one delivery's execution after deploying.
- **`make demand-forecast-run` is different.** It starts an operator run for today, carries no `scheduled_time`, and isn't bound by the slot.

## Learn more

- Design: [Forecasting](../../capabilities/forecasting/README.md), its [read API](../../capabilities/forecasting/low-level-design.md#read-api) and [page](../../capabilities/forecasting/low-level-design.md#demand-forecast-page), [ADR-165](../../decisions/adr-165-default-the-demand-forecast-to-amazons-data-kiosk-forecast.md), [ADR-160](../../decisions/adr-160-mount-the-jumpstart-chronos-2-artifact-and-enforce-isolation-in-iam.md) and [ADR-163](../../decisions/adr-163-serve-demand-forecasts-and-status-through-a-read-api.md)
- Evidence: [demand forecast slice 1 acceptance](../../../validation/RESULTS.md#demand-forecast-slice-1-acceptance-on-landed-history-on-dev--2026-11-15)
- Source facts: [Vendor Central](../../sources/vendor-central.md)
- The whole solution: [Adlytics AI](../../../README.md) and the [platform](../platform/README.md)
