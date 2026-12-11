"""Indicateurs calculés comme dans MetaTrader 5, pour que le backtest Python et l'EA donnent
les mêmes valeurs après la période de chauffe.

- EMA  = iMA(MODE_EMA)  : démarre sur le premier prix, k = 2/(n+1).
- RSI  = iRSI           : moyenne simple des n premières variations, puis lissage de Wilder.
- ATR  = iATR           : moyenne SIMPLE du True Range (et non le lissage de Wilder).
- ADX  = iADXWilder     : ADX de Wilder (iADX de MT5 est une autre formule, on ne l'utilise pas).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(x: pd.Series, n: int) -> pd.Series:
    return x.ewm(span=n, adjust=False).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    c = close.to_numpy(float)
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return pd.Series(out, index=close.index)
    d = np.diff(c)
    up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
    ag, al = up[:n].mean(), dn[:n].mean()
    out[n] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n + 1, len(c)):
        ag = (ag * (n - 1) + up[i - 1]) / n
        al = (al * (n - 1) + dn[i - 1]) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return pd.Series(out, index=close.index)


def true_range(h: pd.Series, l: pd.Series, c: pd.Series) -> pd.Series:
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    tr.iloc[0] = h.iloc[0] - l.iloc[0]
    return tr


def atr(h: pd.Series, l: pd.Series, c: pd.Series, n: int = 14) -> pd.Series:
    return true_range(h, l, c).rolling(n).mean()


def adx_wilder(h: pd.Series, l: pd.Series, c: pd.Series, n: int = 14) -> pd.Series:
    hh, ll, cc = (s.to_numpy(float) for s in (h, l, c))
    m = len(cc)
    out = np.full(m, np.nan)
    if m < 2 * n + 1:
        return pd.Series(out, index=c.index)
    up = hh[1:] - hh[:-1]
    dn = ll[:-1] - ll[1:]
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    ndm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = np.maximum.reduce([hh[1:] - ll[1:], np.abs(hh[1:] - cc[:-1]), np.abs(ll[1:] - cc[:-1])])
    s_tr, s_p, s_n = tr[:n].sum(), pdm[:n].sum(), ndm[:n].sum()
    dx = []
    for i in range(n, len(tr) + 1):
        if i > n:
            s_tr = s_tr - s_tr / n + tr[i - 1]
            s_p = s_p - s_p / n + pdm[i - 1]
            s_n = s_n - s_n / n + ndm[i - 1]
        pdi = 100 * s_p / s_tr if s_tr else 0.0
        ndi = 100 * s_n / s_tr if s_tr else 0.0
        dx.append(100 * abs(pdi - ndi) / (pdi + ndi) if (pdi + ndi) else 0.0)
        if len(dx) == n:
            adx = float(np.mean(dx))
            out[i] = adx
        elif len(dx) > n:
            adx = (adx * (n - 1) + dx[-1]) / n
            out[i] = adx
    return pd.Series(out, index=c.index)
