"""Couche portefeuille : applique les règles de risque du compte à la liste des trades.

Les trades sont simulés symbole par symbole (strategy.simulate) en multiples de R
(1R = la perte si le stop initial est touché). Ici on les rejoue dans l'ordre du temps avec
les règles de l'EA : risque fixe en % du solde, positions simultanées, exposition USD,
perte journalière maximale et coupe-circuit sur drawdown.

Approximation connue : la perte journalière et le drawdown se basent sur les trades CLÔTURÉS.
L'EA, lui, surveille aussi l'equity flottante, donc il coupe plus tôt (plus prudent).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class RiskParams:
    start_balance: float = 300.0
    risk_pct: float = 0.75
    daily_loss_pct: float = 3.0
    max_dd_pct: float = 15.0
    max_positions: int = 3
    max_same_usd: int = 2


def usd_side(symbol: str, direction: int) -> int:
    """+1 si la position est acheteuse de dollar US, -1 si vendeuse, 0 sans USD."""
    s = symbol.upper()[:6]
    if s.startswith("USD"):
        return direction
    if s.endswith("USD"):
        return -direction
    return 0


def run_portfolio(trades: pd.DataFrame, rp: RiskParams) -> tuple[pd.DataFrame, dict]:
    t = trades.sort_values("open_time").reset_index(drop=True)
    balance = peak = rp.start_balance
    killed = False
    open_ = []  # (close_time, idx, risk_amount)
    taken = np.zeros(len(t), bool)
    pnl = np.zeros(len(t))
    day, day_start, day_pnl = None, balance, 0.0
    curve = [(t.open_time.min() if len(t) else pd.Timestamp(0), balance)]

    def realize(upto):
        nonlocal balance, peak, killed, day_pnl
        open_.sort(key=lambda x: x[0])
        while open_ and (upto is None or open_[0][0] <= upto):
            ct, k, amt = open_.pop(0)
            gain = amt * t.at[k, "r"]
            balance += gain
            pnl[k] = gain
            if day is not None and ct.normalize() == day:
                day_pnl += gain
            peak = max(peak, balance)
            curve.append((ct, balance))
            if (peak - balance) / peak * 100 >= rp.max_dd_pct:
                killed = True

    for k, row in t.iterrows():
        realize(row.open_time)
        d = row.open_time.normalize()
        if d != day:
            day, day_start, day_pnl = d, balance, 0.0
        if killed:
            continue
        if -day_pnl >= day_start * rp.daily_loss_pct / 100:
            continue
        if len(open_) >= rp.max_positions:
            continue
        if any(t.at[j, "symbol"] == row.symbol for _, j, _ in open_):
            continue
        side = usd_side(row.symbol, row.direction)
        if side and sum(usd_side(t.at[j, "symbol"], t.at[j, "direction"]) == side for _, j, _ in open_) >= rp.max_same_usd:
            continue
        amt = balance * rp.risk_pct / 100
        open_.append((row.close_time, k, amt))
        taken[k] = True
    realize(None)

    out = t[taken].copy()
    out["pnl"] = pnl[taken]
    eq = pd.DataFrame(curve, columns=["time", "balance"])
    return out, summarize(out, eq, rp, killed)


def summarize(tr: pd.DataFrame, eq: pd.DataFrame, rp: RiskParams, killed: bool) -> dict:
    if tr.empty:
        return {"trades": 0}
    bal = eq.balance.to_numpy()
    dd = (np.maximum.accumulate(bal) - bal) / np.maximum.accumulate(bal) * 100
    wins, losses = tr.r[tr.r > 0].sum(), -tr.r[tr.r < 0].sum()
    r = tr.r.to_numpy()
    t_stat = r.mean() / (r.std(ddof=1) / np.sqrt(len(r))) if len(r) > 1 and r.std() > 0 else 0.0
    years = max((tr.close_time.max() - tr.open_time.min()).days / 365.25, 1 / 365.25)
    final = bal[-1]
    return {
        "trades": len(tr),
        "win_rate_%": round((r > 0).mean() * 100, 1),
        "expectancy_R": round(r.mean(), 3),
        "t_stat": round(t_stat, 2),
        "profit_factor": round(wins / losses, 2) if losses else float("inf"),
        "start_balance": rp.start_balance,
        "final_balance": round(final, 2),
        "total_return_%": round((final / rp.start_balance - 1) * 100, 1),
        "annual_return_%": round(((final / rp.start_balance) ** (1 / years) - 1) * 100, 1) if final > 0 else -100.0,
        "max_drawdown_%": round(dd.max(), 1),
        "kill_switch_triggered": killed,
        "years": round(years, 2),
    }
