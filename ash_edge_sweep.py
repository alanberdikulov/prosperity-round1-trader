"""
Grid-search ASH_BUY_EDGE and ASH_SELL_EDGE for meme_trader (or a copy) using the
local imc-prosperity-4-backtester + bt_data.

Examples:
  python ash_edge_sweep.py --quick
      # day 1-0 only, edges 0.5..1.0 step 0.25 (9 combos).
  python ash_edge_sweep.py --be-from 0.5 --be-to 1.0 --se-from 0.5 --se-to 1.0 --step 0.1 --confirm
      # full round 1, 6x6=36 runs (needs --confirm if over --max-runs).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BT_REPO = ROOT / "imc-prosperity-4-backtester"
DATA_DIR = ROOT / "bt_data"
OUT_DIR = ROOT / "_ash_edge_sweep_generated"
DEFAULT_SOURCE = ROOT / "meme_trader.py"


def float_range(lo: float, hi: float, step: float) -> list[float]:
    if step <= 0:
        raise ValueError("step must be positive")
    if lo > hi:
        return []
    n = int(round((hi - lo) / step)) + 1
    out: list[float] = []
    for i in range(n):
        x = lo + i * step
        if x > hi + 1e-9:
            break
        out.append(round(x, 6))
    return out


def parse_final_pnls(activities_log: str) -> dict[str, float]:
    best: dict[str, tuple[tuple[int, int], float]] = {}
    lines = activities_log.strip().split("\n")
    if len(lines) < 2:
        return {}
    for line in lines[1:]:
        cols = line.split(";")
        if len(cols) < 17:
            continue
        try:
            day = int(cols[0])
            ts = int(cols[1])
            product = cols[2]
            pnl = float(cols[16])
        except (ValueError, IndexError):
            continue
        key = (day, ts)
        if product not in best or key >= best[product][0]:
            best[product] = (key, pnl)
    return {p: v[1] for p, v in best.items()}


def patch_edges(source_code: str, buy_edge: float, sell_edge: float) -> str:
    out, n1 = re.subn(
        r"^ASH_BUY_EDGE\s*=\s*[0-9.]+\s*$",
        f"ASH_BUY_EDGE = {float(buy_edge)}",
        source_code,
        count=1,
        flags=re.MULTILINE,
    )
    out, n2 = re.subn(
        r"^ASH_SELL_EDGE\s*=\s*[0-9.]+\s*$",
        f"ASH_SELL_EDGE = {float(sell_edge)}",
        out,
        count=1,
        flags=re.MULTILINE,
    )
    if n1 != 1 or n2 != 1:
        raise ValueError(
            "Expected exactly one ASH_BUY_EDGE and one ASH_SELL_EDGE assignment "
            f"(got {n1}, {n2}). Check --source file."
        )
    return out


def run_backtest(trader_path: Path, round_day: str, json_out: Path) -> dict[str, float]:
    py_path = str(BT_REPO / "prosperity4bt")
    env = os.environ.copy()
    env["PYTHONPATH"] = py_path
    cmd = [
        sys.executable,
        "-m",
        "prosperity4bt",
        str(trader_path),
        round_day,
        "--data",
        str(DATA_DIR),
        "--no-vis",
        "--no-progress",
        "--out",
        str(json_out),
    ]
    r = subprocess.run(
        cmd,
        cwd=str(BT_REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    if r.returncode != 0:
        raise RuntimeError(
            f"Backtest failed:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
        )
    with open(json_out, encoding="utf-8") as f:
        data = json.load(f)
    al = data.get("activitiesLog", "")
    pnls = parse_final_pnls(al)
    ash = pnls.get("ASH_COATED_OSMIUM", 0.0)
    pepper = pnls.get("INTARIAN_PEPPER_ROOT", 0.0)
    total = ash + pepper
    return {"ash": ash, "pepper": pepper, "total": total}


def main() -> None:
    p = argparse.ArgumentParser(description="Sweep ASH_BUY_EDGE x ASH_SELL_EDGE.")
    p.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE,
        help="Trader .py with ASH_BUY_EDGE / ASH_SELL_EDGE lines (default: meme_trader.py).",
    )
    p.add_argument(
        "--round-day",
        default=None,
        help='e.g. "1", "1-0". Default: "1-0" with --quick else "1".',
    )
    p.add_argument(
        "--quick",
        action="store_true",
        help="Day 1-0 only; edges 0.5..1.0 step 0.25 (9 combos).",
    )
    p.add_argument("--step", type=float, default=0.1, help="Grid step (default 0.1).")
    p.add_argument("--be-from", type=float, default=None)
    p.add_argument("--be-to", type=float, default=None)
    p.add_argument("--se-from", type=float, default=None)
    p.add_argument("--se-to", type=float, default=None)
    p.add_argument(
        "--be",
        type=float,
        nargs="*",
        help="Explicit buy_edge list (overrides --be-from/--be-to/--step).",
    )
    p.add_argument(
        "--se",
        type=float,
        nargs="*",
        help="Explicit sell_edge list (overrides --se-from/--se-to/--step).",
    )
    p.add_argument("--max-runs", type=int, default=200)
    p.add_argument(
        "--confirm",
        action="store_true",
        help="Allow grid larger than --max-runs.",
    )
    p.add_argument(
        "--keep-generated",
        action="store_true",
        help="Keep _ash_edge_sweep_generated after run.",
    )
    args = p.parse_args()

    if not BT_REPO.is_dir():
        sys.exit(f"Missing backtester at {BT_REPO}")
    if not DATA_DIR.is_dir():
        sys.exit(f"Missing data at {DATA_DIR}")
    if not args.source.is_file():
        sys.exit(f"Missing --source {args.source}")

    src_text = args.source.read_text(encoding="utf-8")
    step = float(args.step)

    if args.quick:
        round_day = args.round_day if args.round_day is not None else "1-0"
        if args.be is not None and len(args.be) > 0:
            bes = list(args.be)
        else:
            lo = args.be_from if args.be_from is not None else 0.5
            hi = args.be_to if args.be_to is not None else 1.0
            bes = float_range(lo, hi, 0.25)
        if args.se is not None and len(args.se) > 0:
            ses = list(args.se)
        else:
            lo = args.se_from if args.se_from is not None else 0.5
            hi = args.se_to if args.se_to is not None else 1.0
            ses = float_range(lo, hi, 0.25)
    else:
        round_day = args.round_day if args.round_day is not None else "1"
        if args.be is not None and len(args.be) > 0:
            bes = list(args.be)
        else:
            lo = args.be_from if args.be_from is not None else 0.5
            hi = args.be_to if args.be_to is not None else 1.0
            bes = float_range(lo, hi, step)
        if args.se is not None and len(args.se) > 0:
            ses = list(args.se)
        else:
            lo = args.se_from if args.se_from is not None else 0.5
            hi = args.se_to if args.se_to is not None else 1.0
            ses = float_range(lo, hi, step)

    ncomb = len(bes) * len(ses)
    if ncomb > args.max_runs and not args.confirm:
        sys.exit(
            f"Grid has {ncomb} combinations (>{args.max_runs}). "
            "Narrow ranges, increase --step, or pass --confirm."
        )

    shutil.rmtree(OUT_DIR, ignore_errors=True)
    gen_dir = OUT_DIR / "traders"
    json_dir = OUT_DIR / "json"
    gen_dir.mkdir(parents=True, exist_ok=True)
    json_dir.mkdir(parents=True, exist_ok=True)

    rows: list[tuple[float, float, float, float, float]] = []
    idx = 0
    for be, se in product(bes, ses):
        stem = f"edge_{idx:04d}_be{be}_se{se}".replace(".", "p")
        code = patch_edges(src_text, be, se)
        tp = gen_dir / f"{stem}.py"
        tp.write_text(code, encoding="utf-8")
        jout = json_dir / f"{stem}.json"
        try:
            pnls = run_backtest(tp, round_day, jout)
        except Exception as e:
            print(f"FAIL {stem}: {e}")
            idx += 1
            continue
        rows.append((pnls["total"], pnls["ash"], pnls["pepper"], be, se))
        idx += 1

    rows.sort(reverse=True, key=lambda r: r[0])
    print(
        f"Round/day: {round_day}  |  buy_edges: {len(bes)} ({bes[0]}..{bes[-1]})  "
        f"|  sell_edges: {len(ses)} ({ses[0]}..{ses[-1]})  |  ran: {len(rows)}"
    )
    print()
    hdr = f"{'rank':>4}  {'total':>12}  {'ash':>12}  {'pepper':>12}  {'be':>8}  {'se':>8}"
    print(hdr)
    print("-" * len(hdr))
    for i, (tot, ash, pep, be, se) in enumerate(rows[:40], 1):
        print(
            f"{i:>4}  {tot:>12,.2f}  {ash:>12,.2f}  {pep:>12,.2f}  {be:>8.3f}  {se:>8.3f}"
        )

    if rows:
        best = rows[0]
        print()
        print(
            f"Best: total={best[0]:,.2f}  ash={best[1]:,.2f}  pepper={best[2]:,.2f}  "
            f"ASH_BUY_EDGE={best[3]}  ASH_SELL_EDGE={best[4]}"
        )

    if not args.keep_generated:
        shutil.rmtree(OUT_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
