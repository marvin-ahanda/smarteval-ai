import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from data_io import synthetic_random_walk  # noqa: E402
from fx_time import add_time_columns, server_offset_hours  # noqa: E402
from indicators import atr, ema, rsi, adx_wilder  # noqa: E402
from portfolio import RiskParams, run_portfolio, usd_side  # noqa: E402
from strategy import Params, prepare, simulate  # noqa: E402


def test_server_offsets():
    assert server_offset_hours(dt.date(2024, 1, 15)) == 2
    assert server_offset_hours(dt.date(2024, 7, 1)) == 3
    assert server_offset_hours(dt.date(2024, 3, 20)) == 3  # DST US active, pas encore UK


def test_london_time():
    idx = pd.DatetimeIndex([pd.Timestamp("2024-01-15 10:00"), pd.Timestamp("2024-07-01 10:00"),
                            pd.Timestamp("2024-03-20 10:00")])
    d = add_time_columns(pd.DataFrame({"x": [1, 2, 3]}, index=idx))
    # hiver : serveur GMT+2 -> 08:00 GMT = 08:00 Londres ; été : GMT+3 -> 07:00 GMT = 08:00 Londres
    # 20 mars : serveur GMT+3 (US), Londres encore en GMT -> 07:00
    assert list(d.london.dt.hour) == [8, 8, 7]


def test_indicators_basic():
    s = pd.Series(np.linspace(1, 2, 100))
    assert abs(ema(s, 10).iloc[-1] - s.ewm(span=10, adjust=False).mean().iloc[-1]) < 1e-12
    r = rsi(s, 14)
    assert r.iloc[-1] == 100.0
    h, l, c = s + 0.01, s - 0.01, s
    a = atr(h, l, c, 14)
    assert np.isnan(a.iloc[12]) and abs(a.iloc[-1] - 0.02) < 1e-3
    x = adx_wilder(h, l, c, 14).dropna()
    assert ((x >= 0) & (x <= 100)).all() and x.iloc[-1] > 90


def _sim(df, sym="EURUSD", **kw):
    p = Params(**kw)
    return simulate(sym, prepare(df, p), p)


def test_no_lookahead():
    """Couper les données à une date ne doit changer aucun trade terminé avant cette date."""
    df = synthetic_random_walk("EURUSD", days=200, seed=3)
    cut = df.index[len(df) // 2]
    full = [t for t in _sim(df) if t.close_time < cut - pd.Timedelta(days=1)]
    part = [t for t in _sim(df[df.index < cut]) if t.close_time < cut - pd.Timedelta(days=1)]
    assert len(full) > 20
    assert [(t.open_time, t.entry, t.exit) for t in full] == [(t.open_time, t.entry, t.exit) for t in part]


def test_random_walk_has_no_edge():
    """Sur une marche aléatoire, l'espérance doit être nulle ou négative (coûts)."""
    rs = []
    for i, sym in enumerate(["EURUSD", "GBPUSD", "USDJPY"]):
        rs += [t.r for t in _sim(synthetic_random_walk(sym, days=400, seed=10 + i), sym)]
    r = np.array(rs)
    t_stat = r.mean() / (r.std(ddof=1) / np.sqrt(len(r)))
    assert len(r) > 300
    assert t_stat < 2.0, f"gain suspect sur du hasard : {r.mean():.3f}R, t={t_stat:.2f}"


def test_every_trade_risk_is_bounded():
    df = synthetic_random_walk("GBPUSD", days=150, seed=5)
    for t in _sim(df, "GBPUSD"):
        assert t.r >= -1.6, t  # une perte au-delà de -1R ne vient que du gap/glissement, jamais énorme
        assert t.risk_pips > 0


def test_portfolio_rules():
    base = pd.Timestamp("2024-01-08 10:00")
    rows = [
        dict(symbol="EURUSD", module="A", direction=1, open_time=base, close_time=base + pd.Timedelta(hours=5), r=-1.0),
        dict(symbol="GBPUSD", module="A", direction=1, open_time=base + pd.Timedelta(minutes=5),
             close_time=base + pd.Timedelta(hours=5), r=-1.0),
        # 3e position vendeuse de USD au même moment : refusée (max 2 même sens USD)
        dict(symbol="AUDUSD", module="B", direction=1, open_time=base + pd.Timedelta(minutes=10),
             close_time=base + pd.Timedelta(hours=6), r=2.0),
        # même symbole déjà ouvert : refusé
        dict(symbol="EURUSD", module="B", direction=1, open_time=base + pd.Timedelta(minutes=15),
             close_time=base + pd.Timedelta(hours=6), r=2.0),
    ]
    tr, s = run_portfolio(pd.DataFrame(rows), RiskParams(start_balance=1000, risk_pct=1.0))
    assert list(tr.symbol) == ["EURUSD", "GBPUSD"]
    assert abs(s["final_balance"] - (1000 - 10 - 10)) < 1e-6
    assert usd_side("USDJPY", 1) == 1 and usd_side("EURUSD", 1) == -1


def test_kill_switch():
    t0 = pd.Timestamp("2024-01-08 10:00")
    rows = [dict(symbol="EURUSD", module="B", direction=1, open_time=t0 + pd.Timedelta(days=k),
                 close_time=t0 + pd.Timedelta(days=k, hours=1), r=-1.0) for k in range(40)]
    tr, s = run_portfolio(pd.DataFrame(rows), RiskParams(start_balance=1000, risk_pct=1.0, max_dd_pct=10))
    assert s["kill_switch_triggered"] and len(tr) == 11  # 0,99^11 < 0,90 : arrêt après la 11e perte
