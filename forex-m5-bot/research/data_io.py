"""Lecture des barres M5 exportées depuis MetaTrader 5, et générateur de données de test."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd


def load_mt5_csv(path: str | Path) -> pd.DataFrame:
    """Format d'export MT5 (Symboles > Barres > Exporter) :
    <DATE> <TIME> <OPEN> <HIGH> <LOW> <CLOSE> <TICKVOL> <VOL> <SPREAD>, séparateur tabulation."""
    raw = pd.read_csv(path, sep=None, engine="python")
    raw.columns = [re.sub(r"[<>]", "", c).strip().lower() for c in raw.columns]
    if "time" in raw.columns and "date" in raw.columns:
        ts = pd.to_datetime(raw["date"].astype(str) + " " + raw["time"].astype(str), format="mixed")
    else:
        ts = pd.to_datetime(raw.iloc[:, 0], format="mixed")
    df = pd.DataFrame({k: raw[k].astype(float) for k in ("open", "high", "low", "close")})
    df["spread"] = raw["spread"].astype(float) if "spread" in raw.columns else 10.0
    df.index = pd.DatetimeIndex(ts, name="time")
    df = df[~df.index.duplicated()].sort_index()
    step = df.index.to_series().diff().dt.total_seconds().median()
    if step != 300:
        raise ValueError(f"{path}: ce fichier n'est pas en M5 (pas médian {step} s)")
    return df


def symbol_from_name(path: Path) -> str:
    m = re.match(r"([A-Za-z]{6})", path.stem)
    if not m:
        raise ValueError(f"Impossible de lire le symbole dans le nom {path.name} (ex. EURUSD_M5.csv)")
    return m.group(1).upper()


def synthetic_random_walk(symbol: str, start="2023-01-02", days=520, seed=1) -> pd.DataFrame:
    """Marche aléatoire SANS aucun avantage exploitable, avec une volatilité qui suit les
    sessions (plus forte à Londres et New York) et un spread réaliste. Sert à vérifier que
    la stratégie ne « gagne » pas sur du hasard, ce qui trahirait un biais du backtest."""
    rng = np.random.default_rng(seed)
    pip = 0.01 if "JPY" in symbol else 0.0001
    price = 150.0 if "JPY" in symbol else 1.10
    idx = pd.date_range(start, periods=days * 288, freq="5min")
    idx = idx[idx.weekday < 5]  # temps serveur, pas de week-end
    hour = idx.hour.to_numpy()
    vol_pips = np.where((hour >= 9) & (hour < 20), 1.6, 0.7)  # écart-type par minute, en pips
    n = len(idx)
    steps = rng.standard_normal((n, 5)) * vol_pips[:, None] * pip
    path = price + np.cumsum(steps.ravel()).reshape(n, 5)
    opens = np.r_[price, path[:-1, -1]]
    highs = np.maximum(opens, path.max(axis=1))
    lows = np.minimum(opens, path.min(axis=1))
    spread_pts = np.where((hour >= 23) | (hour < 1), 25, 9) + rng.integers(0, 4, n)
    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": path[:, -1],
                         "spread": spread_pts.astype(float)}, index=pd.DatetimeIndex(idx, name="time"))
