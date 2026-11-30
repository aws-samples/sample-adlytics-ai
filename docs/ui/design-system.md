# Design system

| | |
|---|---|
| **Type** | Shared UI visual language |
| **Status** | Phase 1 of the SaaS redesign. The owner approved the approach and authorized the build on 2026-11-28; decisions S1 to S5, S10, S11 and S13 are recorded as the review's recommended options, and its 16 open findings R2-1 to R2-16 bind as acceptance criteria. Implemented in `frontend/` and locally gated 2026-11-28. Dev conformance ([ADR-118](../decisions/adr-118-render-every-page-from-one-set-of-shared-patterns-and-extended-tokens.md) decision 10) passed on 2026-11-28 for branch head `8304487b`, deployed to dev with synthetic data: every page at 1440 and 390 px in light and dark hydrated under the site's CSP, with 0 axe violations, 0 orphan grid rows and 0 sideways scroll |
| **Owns** | The one visual language for every page: tokens, the even-grid rule, the shell and page template, the shared component rules, headline money places and the 390 px gate. It wins where a page package's mockup styling differs |
| **Parent** | [Decision Workspace UI](README.md) |

Page packages keep owning their sections, figures, states and copy. This document owns how they look.

## 1. Reference and sources

- **Reference mockup.** The SaaS UX review mockup `index.html` of 2026-11-28, SHA-256
  `72cfa9cca3bf70900ae823f88a8df8c21ddb4d36eb4e33260509e022ad42cfbe`. It isn't committed: it embeds
  dev captures. Production code reimplements it ([README §7](README.md#7-durable-mockup-policy)).
- **Token source.** The token block at the top of `frontend/app/globals.css`, between
  `/* ---------- tokens` and `/* ---------- end tokens ---------- */`. It is the only place a colour,
  size, radius, shadow or duration is written.
- **Enforcement.** `frontend/test/design-tokens.test.ts` recomputes the contrast ratios from the
  block and fails on a literal colour, px font size, px radius, ms or s duration, uppercase transform,
  positive letter-spacing or a weight other than 400, 600 or 700 outside it.
- **Stack.** No new dependency, no web font (S13: system stack), no icon library
  (`components/Icon.tsx`).

## 2. Principles

- Content leads; navigation sits on a dimmer surface than the page.
- Same element, same look, same place on every page.
- The most important figure gets the most contrast and the top of the page.
- Status colours mean status, data colours mean series, violet means AI-written.
- Every figure is a served value; the browser only formats it.

## 3. Tokens

### 3.1 Mechanism and browser floor

- Each colour is written once as `light-dark(light, dark)`. The root sets `color-scheme`: `dark` for
  `data-theme="dark"`, `light` for `"light"`, `light dark` for `"system"`. Theme selection itself is
  owned by the [theme contract](theme-preference-contract.md).
- **Browser floor:** Chrome and Edge 123, Firefox 120, Safari 17.5 (`light-dark()` Baseline,
  May 2024). There is no fallback block (R2-7). In an older browser every token-coloured property is
  invalid at computed-value time and falls back to its inherited or initial value, so those browsers
  are unsupported.

### 3.2 Colour

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#f4f7fb` | `#070b13` | Page |
| `--surface-nav` | `#eef2f7` | `#0a0f1a` | Sidebar, opaque |
| `--card` | `#ffffff` | `#141d30` | Cards, tiles, tables, dialogs, scope bar |
| `--card-raise` | `#f7fafd` | `#1b2740` | Table header, hover, absent and quiet states |
| `--line` | `#dbe3ef` | `#1f2c44` | Hairlines, decorative only |
| `--stroke-strong` | `#7b88a0` | `#66789a` | Inputs, segmented controls, fact cards |
| `--text`, `--text-dim`, `--text-faint` | `#101828`, `#4a5266`, `#5f6b80` | `#eaf0f9`, `#a7b0c3`, `#7c8aa5` | Body and figures, labels, captions |
| `--accent`, `--accent-hover`, `--on-accent` | `#0e7490`, `#0b5f76`, `#ffffff` | `#22d3ee`, `#67e8f9`, `#06202a` | The one interactive colour: primary buttons, links, selection, focus |
| `--ai` | `#6d28d9` | `#a78bfa` | AI-written content only |
| `--data-1` to `--data-5` | `#0e7490`, `#b45309`, `#1d4ed8`, `#be185d`, `#475569` | `#22d3ee`, `#fbbf24`, `#60a5fa`, `#f472b6`, `#94a3b8` | Chart series in fixed order, each with its own dash |
| `--data-prior` | `--chart-prior-strong` | same | Prior series, dashed |

- Text meets 4.5:1 and non-text 3:1 against `--card` and `--bg` in both themes.
- Data colours never reuse status green or red, or AI violet.
- The glows (`--accent-glow`, `--good-glow`, `--bad-glow`) are retired: selection uses fill, border
  and weight.

### 3.3 Type, space, radius, elevation, motion

| Group | Tokens |
|---|---|
| Type | Display 32, headline 24 (20 below a 560 px container), page title 22, section title 16, card title 14, figure 28 (20 compact), body 14, body small 13, label and caption 12 px. Weights 400, 600, 700. Sentence case; letter-spacing 0, −0.01em only at 22 px and up. No text under 12 px |
| Space | `--space-1` 4, `-2` 8, `-3` 12, `-4` 16, `-5` 20, `-6` 24, `-8` 32, `-12` 48 px |
| Radius | `--radius-sm` 6 (badges), `-md` 8 (buttons, inputs, segments), `-lg` 12 (cards, tiles, tables, pop-ups), `-xl` 16 (dialogs, assistant cards), `-full` (pills) |
| Elevation | `--elev-1` cards and tiles, always with a `--line` border; `--elev-2` menus and pop-ups; `--elev-3` dialogs |
| Motion | `--motion-fast` 120, `-base` 180, `-slow` 240 ms; loops `--motion-spin` and `--motion-shimmer`; Carbon productive easing. Every motion token is `0ms` under `prefers-reduced-motion: reduce` |
| Layout | `--content-max` 1,180 px on every page (S1); `--gutter` 24 px; `--topbar-h` 56 px, also `scroll-padding-top` on the document; `--z-topbar` 12, `-menu` 20, `-dialog` 40, `-toast` 50 |

## 4. Even grids

Every tile and card grid is even where possible: no orphan row such as 3 above 1 (owner rule,
2026-11-27; R2-13). `components/EvenGrid.tsx` (`kind="tiles"` or `"cards"`) renders a wrapper that is
its own size container. CSS picks the columns from the rendered child count with
`:has(> :nth-child(N):last-child)`; no script measures layout.

| Grid | 2 columns from | 3 columns from | 4 columns from |
|---|---|---|---|
| Stat tiles | 420 px | 640 px | 900 px |
| Cards (insight, link, channel) | 496 px | 752 px | 1,008 px |

- A column count applies only when it divides the item count; the grid takes the largest that fits.
  So 4 tiles are 2 × 2 below 900 px and 4 across from 900 px, and 8 detail tiles are 4 × 2 only
  from 900 px.
- A count that no allowed column count divides (5, 7, 11, 13, more than 16) stacks in one column.
  A lone tile is at most 420 px wide. At 390 px every grid is one column.
- Known exceptions: campaign detail's short delivery set keeps 3 tiles plus a full-width status
  card; a Scorecard with two marketplaces renders 5 retail tiles, so they stack.

## 5. Shell and page template

### 5.1 Shell

- **Sidebar** (232 px): opaque `--surface-nav`. The active hub lists its tabs under it, with
  `aria-current="page"` on the open tab (S3). The 88 px rail shows hubs only.
- **Top bar:** the Assistant toggle is the one filled control; the Theme trigger stays "Theme: …"
  ([theme contract](theme-preference-contract.md) §3); an Account button (person icon, name
  "Account") opens a menu holding Sign out (S4). Below 881 px the menu sheet keeps Theme and Sign out.
- **Glass** only on the top bar and its menus ([theme contract](theme-preference-contract.md) §4).

### 5.2 Page template

In order; a part a tab doesn't have is skipped, never shown empty.

1. **Header.** Hub eyebrow, h1, then the tab's question once (S2). The eyebrow is omitted when the
   tab label equals the hub label (R2-12). Page actions sit on the right (`AppShell.tsx` `PageActions`):
   - **Copy reference** copies the page's address (tab, open item and window query) and confirms
     with a polite "Reference copied" toast for 4 s.
   - **Ask about this page** opens the assistant with "Ask about {page}." in its composer; nothing
     is sent.
2. **Tab strip.** Labels only, 40 px, accent underline on the open tab, scrolls with an edge fade
   below 560 px. Each tab's question is a visually hidden description its link names with
   `aria-describedby`.
3. **Scope bar** (§6.3).
4. **Answer sentence**, then its basis caption.
5. **Stat tiles**, then **insight cards**, then charts and tables, then "About these figures".

Headings: one h1; section titles h2; card titles h3.

## 6. Components as built

### 6.1 Buttons, badges and cards

- **Primary:** `--accent` fill, `--on-accent` text, hover `--accent-hover` (S10). Violet marks
  AI-written content only: assistant answers, reading cards, deep analysis.
- **Secondary** on `--card` with `--stroke-strong`; **ghost** with no border; icon buttons 32 px
  (44 px below 881 px), always named.
- **Badges** sentence case on soft fills. **Cards** `--card`, `--line` border, `--radius-lg`,
  `--elev-1`; never a card inside a card. Absent and quiet content sits on `--card-raise` with a
  solid border; dashed borders are retired.

### 6.2 Stat tile

`components/StatTile.tsx`: label (wraps, never cut), value (never wraps), change chip on its own line
under the value, comparison, basis. An opener tile is the whole button, with a chevron on hover and
focus. An absent tile reads "Not available" with the served reason on `--card-raise`. Money follows §7.

- Value at `--type-figure-lg` (28 px), `--type-figure` below a 560 px container and in Retail
  health's four figure groups.
- Comparison reads "Prior: {served prior}". Retail health's tiles name their served prior window
  instead, as the mockup does.
- A basis with a pop-up clamps to 2 lines and reads in full in the pop-up.

### 6.3 Scope bar and controls

- `components/ScopeBar.tsx`, one row on `--card` on every page with a window (R2-3, R2-4). Left: the
  label, then "{range} · {n} days · compared with {prior}" ({n} from `dayCount`), the freshness and
  scope pills. Right: the window control and filters. It wraps below 720 px and stacks below 560 px.
- Label: "Current period" on date-control pages; Audiences "Latest measured month"; Demand forecast
  "Forecast". Scorecard and New customers build the text from the served period and prior period
  like every other page; their served scope sentence, which carries a calendar period's "No
  comparison" note, sits under the bar as its note.
- A control has one visible caption over it: "Window", "Channel", Demand forecast's "Weeks". The
  window control draws its own "Window"; the scope bar adds a caption only to a control with none.
- **Window control:** one segmented `radiogroup`; option label plus served dates; selected by fill,
  a 2 px accent bottom border and weight; an unavailable option at `--text-dim` with "Not available
  yet", never opacity. A served default checks no option (P1 interim until P2-01).
- **Campaigns channel filter:** segmented at a container of 1,000 px or wider with 5 options or
  fewer, a select otherwise.

### 6.4 Tables and paging

- `components/DataTable.tsx`: a card with the caption as its title; headers at most 2 lines; no
  height cap; numbers right-aligned and unbroken with the change chip on a second line; rows stack
  below an 800 px container.
- Sortable headers are buttons with an arrow inside an `aria-sort` header. Caption: "Sorted by
  {column}, highest first. Select a column header to sort by it." (names: "A to Z", "Z to A").
- A reason that repeats per row reads as a short label ("Not credited") with a pop-up, plus one line
  under the table when every row shares it.
- `components/Pager.tsx`: client-paged tables (Retail health products, Products and ads) show 25 rows,
  10 at 880 px and below (S11); the first visible row is kept across a size change; no pager on one
  page. Campaigns keeps its server segments and 10-row pages.

### 6.5 Charts

- Axis ticks in compact form ("42K USD", "1.2M USD", "0") through `formatCompactTick`; exact values
  in "Show exact values". Plot 240 px at a 720 px container and up, 180 px below.
- Series in `--data-*`, prior dashed `--data-prior`. With a prior series, or Retention's three
  lines, and a card wider than 560 px the legend hides and end labels sit right of the plot (R2-11).
  Retention's label column is as wide as its longest served label, up to 45% of the chart, so no
  label runs past the card.
- Reach's overlap bar and group swatches use `--data-1` to `--data-3`, with a texture on the
  overlap segment; Retention's lines use the same three with a dash each. Neither uses `--ai`.
- **Read-out:** the plot is one tab stop (`role="group"`, named by the title). Left, Right, Home and
  End move a guide; one polite line per move reads the date and each series' served value or "Not
  available"; Escape hides it. Its help names the exact values table only where the page renders
  one; Retail health's trend has none.
- A grain control shows only where the reader can choose between served grains; Campaigns'
  portfolio chart has one served grain and shows none.

### 6.6 Insight cards

- `components/InsightCard.tsx`: a 2 px violet left rule for AI-written readings, `--stroke-strong`
  for facts; quiet cards on `--card-raise`.
- A card that opens the insight dialog shows a visible "Read more" button named "Read more about
  {title}" and clamps its text at 5 lines; a card without a dialog shows its full text (R2-1).
- The served next-step reason renders before its button (R2-14). Card rows use the even grid.
- Every page's insight cards carry the sentence-case badge ("Fact", "Reading", "Nothing
  noteworthy").

### 6.7 Dialogs and assistant

- Dialogs: `--radius-xl`, `--elev-3`, width `min(900px, 100% − 32px)`, fade and 8 px rise; a
  sentence-case context line under the title; prev and next as 32 px icon buttons with "1 of 2".
- Assistant: Narrower and Wider as chevron icon buttons; starters as full-width text buttons; Send as
  an accent icon button; answer cards with a violet left rule. Context chip: "Answers use: {served
  label}".

### 6.8 States and loading

- **Empty, absent and permission states:** one layout (icon circle, title, one line, actions), tones
  neutral, warning and failure. Absence copy is owned by [page absence copy](page-absence-copy.md).
- **Page error:** "We couldn't load {tab}", then the page issue's line, "Try again" and "Go to
  {root}". The invariant line reads "Try again in a moment."; dependency, validation and domain lines
  are unchanged.
- **Not authorized** (Prompt administration): lock icon, "You don't have access to Prompt
  administration", "Ask your Adlytics administrator for prompt-management access."
- **Sign-in card** (400 px): the brand, "Retail-media analytics for your Amazon vendor business" and
  Sign in. Checking keeps "Checking session…"; unavailable reads "We can't reach Adlytics AI right
  now" with "Try again in a moment."
- **Not found:** the hubs as link cards with their questions.
- **Skeletons** draw the template (header, scope bar, tiles, one chart). `main` is `aria-busy` while
  any part of the page loads, with one polite "Loading {tab}…" line.
- **Growth check settles per source** (R2-2): each of its four bands renders when its source settles;
  a pending band keeps its own skeleton and `aria-busy`, and `main` stays busy until all four settle;
  the page error shows only when all four fail.

## 7. Money on tiles and answers

Tiles and answer sentences show money in whole currency units, rounded half up once from the exact
served value (S5, [ADR-084](../decisions/adr-084-display-monetary-values-at-currency-scale-from-a-server-display-value.md)
amendment of 2026-11-28). The tile's pop-up holds the two-place value.

- **Per-unit metrics keep two places** (`PER_UNIT_MONEY` in `frontend/lib/exact-format.ts`):
  `aov_attributed`, `asp_shipped`, `retail_asp_purchased`, `cost_per_new_to_brand_buyer_12mo`,
  `cost_per_ntb`, `cost_per_purchase`, `cost_per_reach`, `cpc`, `cpm`, `segment_cpm`,
  `revenue_per_exposed_shopper`, `revenue_per_glance_view`. Return "for every 1 USD spent" and New
  customers' cost per buyer also stay at two places.
- **Two places everywhere else:** tables, dialogs, metric focus and "Show exact values".

## 8. Accessibility and the 390 px gate

These are mandatory phase 1 gates (R2-10), checked at 1440 and 390 px in both themes:

- WCAG 2.2 AA, with zero axe violations.
- No sideways scroll on the document or the content column at 390 px, and every scope-bar element
  inside the scope bar.
- Full keyboard reach with visible focus: a 2 px `--accent` ring, never hidden under the top bar.
  Escape closes menus, pop-ups and dialogs and returns focus.
- Targets of 24 px at least, 32 px for icon buttons, 44 px below 881 px.

The browser checks are two e2e tests in `frontend/e2e/static-export.spec.ts`:

- "redesign shell reflows at 390 px and is axe-clean": Growth check, Campaigns, Retail health (with
  one unnamed product) and Demand forecast at 1440 and 390 px in both themes. It runs axe, checks
  sideways scroll and the scope bar's bounds, and checks that the stacked bar has no blank band.
- "redesign keyboard walk reaches the shell, scope bar, menu, chart and dialog with visible focus":
  it Tabs through Growth check and checks a focus indicator at every stop. It also opens and
  closes the account menu from the keyboard, reads a chart plot with the arrow keys, Tabs to New
  customers' window control and checks the ring on the focused option, and opens and closes an
  insight dialog with focus returned.

Dev conformance at the [ADR-118](../decisions/adr-118-render-every-page-from-one-set-of-shared-patterns-and-extended-tokens.md)
widths plus 390 px still decides when a page is done.

## 9. Pending for the owner

Not built in phase 1: S6 (serve the preset id), S7 (catalogue titles), S8 (served copy and assistant
context bundle), S9 (branded hosted sign-in) and the phase 2 items P2-01 to P2-09.
