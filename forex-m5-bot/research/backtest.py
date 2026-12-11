"""Backtest de la stratégie M5 sur les données exportées de MT5.

Exemples :
  python backtest.py --data ../data                 # fichiers EURUSD_M5.csv, GBPUSD_M5.csv, USDJPY_M5.csv
  python backtest.py --data ../data --baseline      # même gestion, entrées aléatoires (contrôle)
  python backtest.py --synthetic                    # marche aléatoire : la stratégie NE DOIT PAS gagner
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, fields
from pathlib import Path

import pandas as pd

from data_io import load_mt5_csv, symbol_from_name, synthetic_random_walk
from portfolio import RiskParams, run_portfolio
from strategy import Params, prepare, simulate


def run(datasets: dict[str, pd.DataFrame], p: Params, rp: RiskParams):
    rows = []
    for sym, df in datasets.items():
        rows += [t.__dict__ for t in simulate(sym, prepare(df, p), p)]
    trades = pd.DataFrame(rows)
    if trades.empty:
        return trades, {"trades": 0}
    return run_portfolio(trades, rp)


def breakdown(tr: pd.DataFrame) -> pd.DataFrame:
    if tr.empty:
        return tr
    g = tr.assign(year=tr.open_time.dt.year)
    return g.groupby(["year", "symbol", "module"]).r.agg(trades="count", expectancy_R="mean", total_R="sum").round(3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", help="dossier contenant les CSV M5 exportés de MT5")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--start", help="AAAA-MM-JJ")
    ap.add_argument("--end", help="AAAA-MM-JJ")
    ap.add_argument("--out", default="results")
    for f in fields(Params):
        if f.name not in ("baseline",):
            ap.add_argument("--" + f.name, type=type(f.default) if not isinstance(f.default, bool) else
                            (lambda s: s.lower() in ("1", "true", "oui", "yes")))
    for f in fields(RiskParams):
        ap.add_argument("--" + f.name, type=type(f.default))
    a = ap.parse_args()

    p = Params(**{f.name: getattr(a, f.name) for f in fields(Params)
                  if f.name != "baseline" and getattr(a, f.name) is not None}, baseline=a.baseline)
    rp = RiskParams(**{f.name: getattr(a, f.name) for f in fields(RiskParams) if getattr(a, f.name) is not None})

    if a.synthetic:
        data = {s: synthetic_random_walk(s, seed=i + 1) for i, s in enumerate(["EURUSD", "GBPUSD", "USDJPY"])}
    else:
        files = sorted(Path(a.data).glob("*.csv"))
        if not files:
            raise SystemExit(f"Aucun CSV dans {a.data}")
        data = {symbol_from_name(f): load_mt5_csv(f) for f in files}
    for s in data:
        if a.start:
            data[s] = data[s][data[s].index >= a.start]
        if a.end:
            data[s] = data[s][data[s].index < a.end]

    tr, summary = run(data, p, rp)
    out = Path(a.out)
    out.mkdir(exist_ok=True)
    tr.to_csv(out / "trades.csv", index=False)
    (out / "summary.json").write_text(json.dumps({"summary": summary, "params": asdict(p), "risk": asdict(rp)},
                                                 indent=2, default=str))
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(breakdown(tr).to_string())


if __name__ == "__main__":
    main()
