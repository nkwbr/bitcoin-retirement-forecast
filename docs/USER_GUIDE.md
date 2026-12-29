# User Guide

## 1. Overview

Bitcoin Retirement Forecast is a local, single-user dashboard that projects whether
a Bitcoin stack can fund a retirement over the long term, under a choice of deliberately
conservative ("Bear") price scenarios. You enter your stack, spending, and optional
recurring purchases, and the app projects the trajectory year by year — including
the point, if any, where the stack would run out (the *runway*). It is an
educational modeling tool, not a price prediction or financial advice.

## 2. Getting started

Launch the app from the project directory:

```
python run.py
```

On first launch, the app creates a local database and loads it with a historical
seed of monthly BTC/USD closes (sourced from Coin Metrics — see *Data sources*
below). On every launch, it applies the seed shipped with the installed version
again (adding missing months and correcting stored closes that differ from it),
then syncs the most recent monthly closes from the CoinGecko public API (no
account or API key required) before opening a browser tab with the dashboard. If
the sync fails, the app continues to run on the data already stored locally.

## 3. Header

The header shows the app title and two controls on the right:

- **Sync badge** — a small dot and label indicating whether the locally stored
  price history is current. It turns **green ("Sync OK")** when the latest
  monthly close on file is the previous calendar month, or — within the first
  few days of a new month — the month before that (a short tolerance window that
  accounts for the new month's close not being available yet). It turns
  **red ("Sync KO")** when the data looks like it may be lagging. The badge is a
  simple data-freshness indicator: it does not reflect network or connection
  status — if you need technical detail about a sync attempt, check the
  application logs.
- **⚙ Parameters button** — opens the parameters modal, where you can review and
  edit your simulation inputs (see section 10).

## 4. Projections

The menu just below the header switches the whole dashboard between five price projections. The choice is remembered by your browser.

- **Power law (bear)** — the default: 30% of the historical power law's growth, easing to 3% per year by 2055.
- **Gold share (bear)** — Bitcoin's share of gold's market value grows along an S-curve towards a 10% cap (95% of it reached in 2050), with gold itself growing 3% per year. If Bitcoin is already near or above the cap, its share stays constant.
- **VanEck bear** — a constant 2% per year, the growth rate of VanEck's published bear case (January 2026).
- **Real stagnation** — the price only follows the inflation rate set in your parameters, so its purchasing power never changes.
- **Average of all projections** — the geometric mean of the four others, year by year. This kind of mean keeps the highest curve from dominating.

All five start from the same point, the average of the last 12 monthly closes, so every curve moves when a new close comes in. The value of gold is a December 2026 snapshot stored in the code. The 10% cap and gold's 3% growth are assumptions, not forecasts.

## 5. Crash option

The **Crash every 4 years** checkbox, next to the projection menu, works with any projection. Every 4 years (2030, 2034, ...) the price falls, then climbs back to the projection over 3 years. It never rises above the projection.

- **How deep** — extrapolated from the past cycles, by comparing each past trough with the average of the 12 months before it. With the published data, that is about 52% below the projection in 2030, shrinking to about 36% in 2070.
- **Never below the previous low** — a projected low stays at or above the one before it, as in every cycle so far. If the projection itself is lower, there is no crash.
- **Crash depth chart** — shows the past crashes, the current cycle and the extrapolated ones, only when the option is on. It measures the fall from peak to trough, on daily closes, so its figures are larger than the fall applied to the projection, which is a yearly average and not a peak.
- **Current cycle** — shown in the chart, but only used to extrapolate the depths once it is over. Its lowest close already counts as the previous low.

A year with a crash shows a low price for that whole year, including in the table. It makes selling more painful, but purchases made during a crash are cheaper: if you are still accumulating, the result can improve. With just four completed cycles, all this is an order of magnitude, not a forecast.

## 6. KPI cards

A row of summary cards sits at the top of the dashboard:

- **Theoretical ARR** — the theoretical annual rate of return the model
  projects for the upcoming year (the KPI label includes the year, e.g.
  "Theoretical ARR 2027"), under the
  selected projection.
- **MM anchor** — the multi-year moving average of annual returns used to anchor
  the projection's starting point (the bridge between observed history and the
  projected curve). Only the power law uses it, and the average through it.
- **Last Monthly Close** — the most recent monthly BTC/USD closing price on file,
  with the corresponding month shown underneath. This is the reference price used
  to value your current holdings.
- **Current stack** — your current Bitcoin holdings, in BTC, as entered in
  the parameters.
- **Estimated runway** — the estimated number of years before the stack
  would be exhausted at the projected spending and growth rates (or "∞" if
  it is never exhausted within the projection horizon). The card
  is red under 10 years, amber from 10 to 29, green from 30.

> **Note:** The "Last Monthly Close" KPI shows the most recent stored
> monthly closing price (spot). The price engine uses `anchor_price`,
> which is the rolling 12-month average of monthly closes — a distinct
> value that smooths short-term volatility. These two figures will
> generally differ, sometimes significantly.

## 7. Parameters bar

Just below the KPI cards, a compact bar recaps the simulation inputs that are
currently active: the current year, monthly spending, inflation rate,
lifestyle growth rate, the ARR plateau level and the year it is reached, and
the current portfolio value (stack valued at the last monthly close). It
gives you an at-a-glance summary of what the dashboard below is based on,
without opening the parameters modal. The two plateau figures only appear with
the power law.

> **Note:** "Projection start" displays `anchor_year + 1` — the first
> year for which a projected price is computed. For example, if the
> current anchor year is 2026, the projection starts in 2027. This is
> not the current calendar year; it is the first year beyond the last
> observed data point.

## 8. Charts

Four charts visualize the projection in detail, plus a fifth when the crash option is on:

- **BTC Price — Nominal & Real** — the projected Bitcoin price over time,
  shown both in nominal terms and deflated to a fixed reference year's
  purchasing power, on a logarithmic scale.
- **BTC Stack & Portfolio** — how your Bitcoin stack (in BTC) and its dollar
  value (the portfolio) evolve year by year as contributions and withdrawals
  are applied.
- **Crash depth** — the peak-to-trough depth of past 4-year cycles, the current cycle
  so far, and the extrapolated future ones. Only shown when the crash option is on.
- **Theoretical ARR — Bear Decline** — the projected annual rate of return
  declining over time toward its long-term plateau, illustrating the Bear
  scenario's "maturing asset" assumption. With another projection, the chart shows
  that projection's yearly growth, without the plateau line.
- **Cost of living — Inflation vs Lifestyle** — the projected cost of living,
  comparing a pure-inflation trajectory against one that also compounds an
  optional spending-growth ("lifestyle creep") rate.

> **Note:** The *nominal* price is the dollar figure the model
> projects for a given year — no adjustment applied. The *real* price
> re-expresses that same figure in constant purchasing power, using the
> anchor year (the "base" year shown in the chart legend, which advances
> as new data syncs in) as the reference point:
>
> `real_price(year) = nominal_price(year) / (1 + inflation_rate)^(year − anchor_year)`
>
> It answers "how much of today's purchasing power does this future price
> represent?" rather than "what will the dollar amount be?"
>
> Whether the real price keeps rising or eventually declines depends
> entirely on how the model's projected growth rate (ARR) compares to
> your configured inflation rate. As long as the projected ARR stays
> above inflation, the real price keeps climbing — more slowly than the
> nominal price, but still climbing, because Bitcoin's modeled growth
> keeps outpacing currency debasement. Once the projected ARR drops below
> inflation — which happens around 2034 under a 7% inflation assumption,
> as ARR continues converging toward its 3% long-term plateau — the real
> price starts declining even while the nominal price keeps rising. This
> is expected Bear behavior: it means Bitcoin's modeled growth no longer
> compensates for inflation in that scenario, not a flaw in the model.
> Setting an inflation rate above the long-term ARR plateau (3%) will
> always produce a declining real price in the later projection years.

## 9. Data table

Below the charts, a full year-by-year table lists every row of the projection,
historical and projected alike.

- **Filters** — three buttons let you switch the table's view between **All**,
  **Historical** (observed past data) and **Projection** (modeled future years).
- **Columns** — year, the year offset from the projection's anchor, observed and
  theoretical annual returns, nominal and real (inflation-adjusted) Bitcoin
  prices, the projected cost of living under inflation alone and under inflation
  plus lifestyle growth, the Bitcoin amount spent or contributed that year, the
  resulting stack size, and the resulting portfolio value.
- **Color coding** — figures are shown in **green** when they represent a
  positive position (e.g. a positive return, or a stack/portfolio that remains
  above zero) and in **red** when they represent a negative one (e.g. a negative
  return, or a stack/portfolio that has gone to zero or below).

## 10. Parameters modal

Opened from the ⚙ Parameters button, this form lets you adjust the inputs that
drive the projection:

- Current Bitcoin stack (in BTC)
- Monthly expenses (in dollars)
- Annual inflation rate (%)
- Annual lifestyle/spending-growth rate (%)
- The year your Bitcoin-funded spending begins
- An optional monthly recurring purchase (DCA): its amount, its annual growth
  rate, and the year it ends

The reference price used to value your stack is no longer an editable field — it
is always taken automatically from the most recent monthly close on file, so it
stays consistent with the data shown elsewhere in the dashboard.

When you save, the form validates your entries (for example, percentages and
years must fall within sensible ranges, and inconsistent combinations are
rejected with an explanation). If validation fails, an error message explains
what to correct. On a successful save, the modal closes and the entire dashboard
— KPIs, charts, parameters bar and table — recalculates and refreshes
automatically with the new inputs.

## 11. Data sources

- **Recent prices**: synced at every launch from the public **CoinGecko** API
  (keyless — no account or API key needed). All requests stay local to your
  machine; CoinGecko is the only data service. The page also loads
  its fonts from Google; offline, it falls back to your system fonts.
- **Historical seed**: the long-term monthly close history is seeded from
  **Coin Metrics Community Data**, distributed under CC BY-NC 4.0. The peaks
  and troughs of past cycles come from the same source; the current cycle is
  updated from the daily prices in the CoinGecko answer.
  Attribution to Coin Metrics is included in the project's README.

---

© 2026 nkwbr
