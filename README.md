

## Overview

This repository contains the Round 1 trading algorithm for the [IMC Prosperity](https://prosperity.imc.com/) algorithmic trading challenge, along with a grid-search harness used to tune its parameters offline against the official backtester.

The strategy trades two products simultaneously:

| Product | Approach |
|---------|----------|
| `ASH_COATED_OSMIUM` | Market-making around a stable fair value of 10,000, using L1 order book imbalance to shift the fair price in real time, with grid-tuned bid/ask edges and inventory skew to stay balanced |
| `INTARIAN_PEPPER_ROOT` | Long-only directional accumulation — aggressively lifts the offer when price is favourable and uses a time-weighted urgency function to ensure a full position is built before session close |

---

## Strategy Deep-Dive

### ASH_COATED_OSMIUM — Market Making

ASH is a mean-reverting product with a known fair value of **10,000**. The strategy acts as a market maker: it posts passive bids and asks around the fair price and lifts/hits aggressively when the market is clearly mispriced.

**Fair value adjustment via L1 imbalance**

At every timestep the fair value is nudged based on the Level 1 order book imbalance:

```
fair = 10,000 + (bid_vol - ask_vol) / (bid_vol + ask_vol) * ASH_IMB_MULT
```

When there are more buyers than sellers at the touch, the fair value rises slightly, and vice versa. This prevents the algorithm from posting a passive bid directly into an incoming wave of sell orders.

**Taker logic (`make_orders`)**

Before posting any passive quotes, the algorithm scans the existing order book for mispriced resting orders:

- **Buy** if any ask price is below `fair − ASH_BUY_EDGE`
- **Sell** if any bid price is above `fair + ASH_SELL_EDGE`
- **Cover shorts** by buying up to `fair` when the position is negative
- **Reduce longs** by selling down to `fair` when the position is positive

**Passive quoting with inventory skew**

After taking, remaining position capacity is filled with passive quotes. The quoted prices are:

- Anchored just inside the current best bid/ask (penny-in logic)
- Adjusted downward/upward by an inventory skew term: `inv_skew = (pos / limit) * ASH_INV_STRENGTH`

This skew means that when the algorithm is long, it quotes a lower bid (less eager to buy more) and a lower ask (more eager to sell). When short, it does the reverse. This keeps the inventory close to flat over time and reduces the risk of being stuck with a large directional position at a bad price.

**Parameter tuning**

`ASH_BUY_EDGE`, `ASH_SELL_EDGE`, `ASH_IMB_MULT`, and `ASH_INV_STRENGTH` were tuned with `ash_edge_sweep.py` on three days of Round 1 backtest data. The best configuration found was:

```python
ASH_BUY_EDGE      = 1.0
ASH_SELL_EDGE     = 1.0
ASH_IMB_MULT      = 1.5
ASH_INV_STRENGTH  = 4.0
```

**Experimental "radical" mode**

A second ASH strategy (`ASH_STRATEGY = "radical"`) was developed but ultimately not used in the final submission. It replaces the fixed fair value with a microprice (volume-weighted average of the top N levels), anchors only 12% on 10,000, widens the edge dynamically with the quoted spread, and suppresses passive quoting on the side with high inventory. This mode performed better on local backtests but worse on official validation data, so the simpler "classic" mode was kept.

---

### INTARIAN_PEPPER_ROOT — Directional Long Accumulation

Pepper is a **trending/drifting** product. Statistical analysis (Ljung–Box, Variance Ratio, ADF — see `eda_all_rounds.ipynb`) confirmed that its mid price follows a random walk with positive drift over the session. The correct strategy is simple: **get long as early and cheaply as possible and hold the full position limit of 80 units until the end.**

**Dynamic lift cap**

The algorithm computes a `lift_cap` — the highest price it is willing to pay for a fill — at each timestep:

```
lift_cap = ref + LIFT_BASE + SPREAD_FRAC * spread + urgency * LIFT_URGENCY + time_boost
```

Where:
- `ref` = `max(wall_mid, EMA of mid)` — a conservative estimate of fair value that resists temporary ask spikes
- `LIFT_BASE = 2.0` — minimum premium above fair value the algorithm is willing to pay
- `SPREAD_FRAC * spread` — widens the cap proportionally to the current bid-ask spread
- `urgency = (limit − pos) / limit` — rises from 0 (fully long) to 1 (flat); makes the algorithm more aggressive the further it is from the position limit
- `time_boost = t² * PEPPER_TIME_URGENCY` — a quadratic time-pressure term that accelerates towards session close, ensuring the position is built even if early fills were missed

**Execution**

The algorithm sweeps the ask side of the book up to `lift_cap`, filling as many levels as needed. Any remaining buy budget is placed at either:
- `best_ask` if it is within the cap, or
- `best_bid + 1` (touch bid) if the ask is too far away

This ensures the algorithm is always expressing a resting buy interest even when the market is temporarily expensive.

---

## Repository Structure

```
.
├── meme_trader.py           # Main trading algorithm (submit this)
├── ash_edge_sweep.py        # Grid-search harness for ASH edge parameters
├── imc-prosperity-4-backtester/   # Local backtester (git submodule or clone)
└── bt_data/                 # Round 1 backtest data CSVs
```

The backtester is a community-built tool by [@kevin-fu1](https://github.com/kevin-fu1):
**[imc-prosperity-4-backtester](https://github.com/kevin-fu1/imc-prosperity-4-backtester/tree/main)**

Clone it into the repo root before running `ash_edge_sweep.py`:

```bash
git clone https://github.com/kevin-fu1/imc-prosperity-4-backtester.git
```

---

## Usage

### Running the backtester manually

First, ensure the backtester is cloned (see [Repository Structure](#repository-structure)), then:

```bash
python -m prosperity4bt meme_trader.py 1 --data bt_data --no-vis
```

### Grid-searching ASH edges (quick mode — day 1-0 only, 9 combos)

```bash
python ash_edge_sweep.py --quick
```

### Full edge sweep with custom ranges

```bash
python ash_edge_sweep.py \
  --be-from 0.5 --be-to 1.5 \
  --se-from 0.5 --se-to 1.5 \
  --step 0.1 \
  --confirm
```

The sweep patches `ASH_BUY_EDGE` and `ASH_SELL_EDGE` directly in a copy of the trader, runs the backtester for each combination, and prints a ranked table of results:

```
rank         total          ash       pepper        be        se
----  -----------  -----------  ----------  --------  --------
   1   98,412.00    71,209.00   27,203.00     1.000     1.000
   2   97,844.00    70,881.00   26,963.00     0.900     1.000
  ...
```

### Command-line reference

| Flag | Default | Description |
|------|---------|-------------|
| `--source` | `meme_trader.py` | Trader file to patch and sweep |
| `--round-day` | `1` (full), `1-0` (quick) | Backtest round/day string |
| `--quick` | off | Day 1-0 only, edges 0.5–1.0 step 0.25 |
| `--step` | `0.1` | Grid step size |
| `--be-from / --be-to` | `0.5 / 1.0` | Buy edge range |
| `--se-from / --se-to` | `0.5 / 1.0` | Sell edge range |
| `--be / --se` | — | Explicit value lists (overrides range flags) |
| `--max-runs` | `200` | Safety cap; use `--confirm` to exceed |
| `--keep-generated` | off | Keep patched trader files after run |

---

## Key Parameters

### ASH_COATED_OSMIUM

| Parameter | Value | Effect |
|-----------|-------|--------|
| `ASH_FAIR` | `10_000` | Anchor fair value |
| `ASH_BUY_EDGE` | `1.0` | Min discount below fair to lift an ask |
| `ASH_SELL_EDGE` | `1.0` | Min premium above fair to hit a bid |
| `ASH_IMB_MULT` | `1.5` | L1 imbalance → fair value adjustment scaling |
| `ASH_INV_STRENGTH` | `4.0` | How aggressively quotes are skewed against current inventory |

### INTARIAN_PEPPER_ROOT

| Parameter | Value | Effect |
|-----------|-------|--------|
| `PEPPER_LIFT_BASE` | `2.0` | Minimum premium above ref willing to pay |
| `PEPPER_LIFT_URGENCY` | `16.0` | Scales lift cap with distance from position limit |
| `PEPPER_TIME_URGENCY` | `24.0` | End-of-session quadratic urgency multiplier |
| `PEPPER_EMA_ALPHA` | `0.06` | Smoothing factor for the EMA mid-price reference |

---

## Results

| Metric | Value |
|--------|-------|
| Competition | IMC Prosperity 4 — Round 1 |
| Global rank | Top 3% |
| Round 1 PnL | ~98,000 XIREC |
| Best ASH PnL | ~71,000 XIREC |
| Best Pepper PnL | ~27,000 XIREC |

---

## Dependencies

- Python 3.10+
- [`imc-prosperity-4-backtester`](https://github.com/kevin-fu1/imc-prosperity-4-backtester/tree/main) by @kevin-fu1 — local clone required for `ash_edge_sweep.py`
- `scipy` — optional, used for Ljung–Box p-values in the EDA notebook
- `statsmodels` — optional, used for ADF test in the EDA notebook

The trader itself (`meme_trader.py`) has no external dependencies beyond the competition's `datamodel` module.
