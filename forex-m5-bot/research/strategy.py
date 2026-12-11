"""Stratégie M5 « London Breakout + Trend Pullback », simulée barre par barre.

Ce fichier est la RÉFÉRENCE de la logique. L'EA MQL5 (mql5/ForexM5Bot.mq5) applique les
mêmes règles ; toute modification doit être faite aux deux endroits.

Règles d'exécution pessimistes :
- On achète au prix ask (bid + spread), on vend au bid ; spread de la barre + spread ajouté.
- Glissement ajouté à chaque entrée et à chaque sortie stop / temps.
- Si stop-loss et take-profit sont touchés dans la même barre M5, on compte le stop-loss.
- Le passage au break-even ne s'applique qu'à partir de la barre suivante.
- Aucune donnée future : chaque décision n'utilise que des barres déjà clôturées.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from fx_time import add_time_columns, hhmm
from indicators import adx_wilder, atr, ema, rsi


@dataclass
class Params:
    # Heure du broker
    server_gmt_base: int = 2
    server_dst_rule: str = "US"  # "US", "EU" ou "NONE"

    # Module A : cassure du range asiatique à l'ouverture de Londres (heures de Londres)
    a_enabled: bool = True
    a_range_start: str = "00:00"
    a_start: str = "07:00"
    a_end: str = "10:30"          # plus de nouvelle entrée A après cette heure
    a_exit: str = "16:00"         # sortie forcée des trades A
    a_min_width_atr: float = 0.15  # largeur du range / ATR(D1,14)
    a_max_width_atr: float = 0.60
    a_min_width_pips: float = 10.0
    a_buffer_pips: float = 1.0
    a_sl_frac: float = 0.5        # stop placé à 50 % du range sous le niveau d'entrée
    a_tp_r: float = 2.0
    a_trend_filter: bool = True   # acheter seulement si EMA50 H1 > EMA200 H1 (inverse pour vendre)
    a_min_bars: int = 60          # barres M5 minimum dans le range asiatique (données complètes)

    # Module B : pullback dans la tendance H1
    b_enabled: bool = True
    b_start: str = "07:00"
    b_end: str = "15:30"
    b_exit: str = "19:00"
    b_adx_min: float = 20.0
    b_lookback: int = 6           # le pullback doit avoir eu lieu dans les 6 dernières barres
    b_rsi_pull: float = 40.0      # RSI(14) M5 sous 40 pendant le pullback (60 en vente)
    b_swing_bars: int = 10
    b_sl_atr_buf: float = 0.3
    b_min_stop_pips: float = 6.0
    b_max_stop_atr: float = 4.0
    b_tp_r: float = 2.0
    b_cooldown_bars: int = 6      # attente après une perte

    # Gestion commune
    be_at_r: float = 1.0          # stop au break-even à +1R
    be_offset_pips: float = 0.5
    max_spread_pips: float = 2.0
    extra_spread_pips: float = 0.2
    slippage_pips: float = 0.2
    commission_pips: float = 0.0  # compte standard démo : 0 ; compte Raw : ~0.7
    no_entry_gmt_from: float = 20.5  # pas d'entrée entre 20:30 et 23:00 GMT (rollover)
    no_entry_gmt_to: float = 23.0
    friday_last_entry_gmt: float = 16.0
    friday_close_gmt: float = 20.0

    # Ligne de base aléatoire (test de contrôle)
    baseline: bool = False
    seed: int = 7


def pip_size(symbol: str) -> float:
    return 0.01 if "JPY" in symbol.upper() else 0.0001


def prepare(df: pd.DataFrame, p: Params) -> pd.DataFrame:
    """Ajoute heures et indicateurs. df : index = ouverture de la barre (heure serveur),
    colonnes open, high, low, close, spread (en points)."""
    d = add_time_columns(df, p.server_gmt_base, p.server_dst_rule)
    d["ema20"] = ema(d.close, 20)
    d["ema50"] = ema(d.close, 50)
    d["rsi"] = rsi(d.close, 14)
    d["atr"] = atr(d.high, d.low, d.close, 14)

    # H1 : une valeur n'est utilisable qu'une fois la bougie H1 clôturée.
    h1 = d[["open", "high", "low", "close"]].resample("1h", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    h1["h1_ema50"] = ema(h1.close, 50)
    h1["h1_ema200"] = ema(h1.close, 200)
    h1["h1_adx"] = adx_wilder(h1.high, h1.low, h1.close, 14)
    h1["h1_close"] = h1.close
    h1["avail"] = h1.index + pd.Timedelta(hours=1)

    # D1 (jour serveur) : ATR(14) du jour précédent.
    d1 = d[["high", "low", "close"]].resample("1D").agg({"high": "max", "low": "min", "close": "last"}).dropna()
    d1["d1_atr"] = atr(d1.high, d1.low, d1.close, 14)
    d1["avail"] = d1.index + pd.Timedelta(days=1)

    d["decision"] = d.index + pd.Timedelta(minutes=5)  # clôture de la barre M5
    left = d.reset_index().rename(columns={d.index.name or "index": "time"}).sort_values("decision")
    left = pd.merge_asof(left, h1[["avail", "h1_ema50", "h1_ema200", "h1_adx", "h1_close"]].sort_values("avail"),
                         left_on="decision", right_on="avail", direction="backward").drop(columns="avail")
    left = pd.merge_asof(left, d1[["avail", "d1_atr"]].sort_values("avail"),
                         left_on="decision", right_on="avail", direction="backward").drop(columns="avail")
    return left.set_index("time")


@dataclass
class _Pos:
    module: str
    direction: int  # +1 achat, -1 vente
    entry: float
    sl: float
    tp: float
    risk: float
    open_time: pd.Timestamp
    exit_min: int
    lon_day: object = None
    be_done: bool = False


@dataclass
class Trade:
    symbol: str
    module: str
    direction: int
    open_time: pd.Timestamp
    close_time: pd.Timestamp
    entry: float
    exit: float
    risk_pips: float
    r: float
    reason: str


@dataclass
class _State:
    pos: _Pos | None = None
    a_day: pd.Timestamp | None = None
    a_levels: tuple | None = None   # (buy_level, sell_level, sl_dist)
    a_done_day: pd.Timestamp | None = None
    b_pending: tuple | None = None  # (direction, sl_price)
    cooldown_until: int = -1
    trades: list = field(default_factory=list)


def simulate(symbol: str, d: pd.DataFrame, p: Params) -> list[Trade]:
    pip = pip_size(symbol)
    point = pip / 10
    rng = np.random.default_rng(p.seed)
    a_rs, a_st, a_en, a_ex = map(hhmm, (p.a_range_start, p.a_start, p.a_end, p.a_exit))
    b_st, b_en, b_ex = map(hhmm, (p.b_start, p.b_end, p.b_exit))

    o, h, l, c = (d[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    spr = d["spread"].to_numpy(float) * point + p.extra_spread_pips * pip
    lon_min = d["lon_min"].to_numpy()
    lon_date = d["lon_date"].to_numpy()
    wd = d["gmt_wd"].to_numpy()
    gh = d["gmt_hour"].to_numpy()
    e20, e50, rs, at = (d[k].to_numpy(float) for k in ("ema20", "ema50", "rsi", "atr"))
    he50, he200, hadx, hcl = (d[k].to_numpy(float) for k in ("h1_ema50", "h1_ema200", "h1_adx", "h1_close"))
    datr = d["d1_atr"].to_numpy(float)
    times = d.index
    slip = p.slippage_pips * pip
    S = _State()

    def close(i: int, price: float, reason: str) -> None:
        pos = S.pos
        pnl = (price - pos.entry) * pos.direction
        r = pnl / pos.risk - (p.commission_pips * pip) / pos.risk
        S.trades.append(Trade(symbol, pos.module, pos.direction, pos.open_time, times[i], pos.entry, price,
                              pos.risk / pip, r, reason))
        if r < 0 and pos.module == "B":
            S.cooldown_until = i + p.b_cooldown_bars
        S.pos = None

    def can_enter(i: int) -> bool:
        if S.pos is not None:
            return False
        if spr[i] > p.max_spread_pips * pip:
            return False
        if p.no_entry_gmt_from <= gh[i] < p.no_entry_gmt_to:
            return False
        if wd[i] >= 5 or (wd[i] == 4 and gh[i] >= p.friday_last_entry_gmt):
            return False
        return True

    def open_pos(i, module, direction, entry, sl, tp_r, exit_min):
        risk = (entry - sl) * direction
        if risk <= 0:
            return
        S.pos = _Pos(module, direction, entry, sl, entry + direction * tp_r * risk, risk, times[i], exit_min,
                     lon_date[i])

    for i in range(1, len(d)):
        # 1) Entrée B en attente : au prix d'ouverture de cette barre
        if S.b_pending is not None:
            direction, sl = S.b_pending
            S.b_pending = None
            if can_enter(i):
                entry = (o[i] + spr[i] + slip) if direction > 0 else (o[i] - slip)
                open_pos(i, "B", direction, entry, sl, p.b_tp_r, b_ex)

        # 2) Mise en place du range asiatique (module A), avec les seules barres passées
        if p.a_enabled and S.a_day != lon_date[i] and a_st <= lon_min[i] < a_en:
            S.a_day = lon_date[i]
            S.a_levels = None
            j = i - 1
            idx = []
            while j >= 0 and lon_date[j] == lon_date[i] and lon_min[j] >= a_rs:
                if lon_min[j] < a_st:
                    idx.append(j)
                j -= 1
            # i - 1 : seules les valeurs connues à l'OUVERTURE de la barre i
            if len(idx) >= p.a_min_bars and not np.isnan(datr[i - 1]):
                hi, lo = h[idx].max(), l[idx].min()
                w = hi - lo
                if (p.a_min_width_atr * datr[i - 1] <= w <= p.a_max_width_atr * datr[i - 1]
                        and w >= p.a_min_width_pips * pip):
                    buf = p.a_buffer_pips * pip
                    S.a_levels = (hi + buf, lo - buf, w * p.a_sl_frac + buf)

        # 3) Gestion de la position ouverte
        if S.pos is not None:
            pos = S.pos
            friday_close = wd[i] == 4 and gh[i] >= p.friday_close_gmt
            if lon_min[i] >= pos.exit_min or friday_close or lon_date[i] != pos.lon_day:
                px = (o[i] - slip) if pos.direction > 0 else (o[i] + spr[i] + slip)
                close(i, px, "temps")
            else:
                if pos.direction > 0:
                    if l[i] <= pos.sl:
                        close(i, min(pos.sl, o[i]) - slip, "stop")
                    elif h[i] >= pos.tp:
                        close(i, pos.tp, "objectif")
                    elif not pos.be_done and h[i] - pos.entry >= p.be_at_r * pos.risk:
                        pos.sl = max(pos.sl, pos.entry + p.be_offset_pips * pip)
                        pos.be_done = True
                else:
                    ah, al = h[i] + spr[i], l[i] + spr[i]
                    if ah >= pos.sl:
                        close(i, max(pos.sl, o[i] + spr[i]) + slip, "stop")
                    elif al <= pos.tp:
                        close(i, pos.tp, "objectif")
                    elif not pos.be_done and pos.entry - al >= p.be_at_r * pos.risk:
                        pos.sl = min(pos.sl, pos.entry - p.be_offset_pips * pip)
                        pos.be_done = True

        # 4) Déclenchement des niveaux A (ordres stop virtuels)
        if (S.a_levels is not None and S.a_done_day != lon_date[i] and a_st <= lon_min[i] < a_en
                and can_enter(i)):
            buy_lv, sell_lv, sl_dist = S.a_levels
            trend = he50[i - 1] - he200[i - 1]  # tendance H1 connue à l'ouverture de la barre
            allow_buy = (not p.a_trend_filter) or trend > 0
            allow_sell = (not p.a_trend_filter) or trend < 0
            if p.baseline:
                allow_buy = allow_sell = True
            hit_buy = allow_buy and h[i] + spr[i] >= buy_lv
            hit_sell = allow_sell and l[i] <= sell_lv
            if hit_buy and hit_sell:  # les deux dans la même barre : on garde le plus proche de l'ouverture
                hit_buy = abs(buy_lv - (o[i] + spr[i])) <= abs(o[i] - sell_lv)
                hit_sell = not hit_buy
            direction = 1 if hit_buy else (-1 if hit_sell else 0)
            if direction and p.baseline:
                direction = 1 if rng.random() < 0.5 else -1
            if direction > 0:
                entry = max(buy_lv, o[i] + spr[i]) + slip
                open_pos(i, "A", 1, entry, entry - sl_dist, p.a_tp_r, a_ex)
            elif direction < 0:
                entry = min(sell_lv, o[i]) - slip
                open_pos(i, "A", -1, entry, entry + sl_dist, p.a_tp_r, a_ex)
            if direction:
                S.a_done_day = lon_date[i]
                # Barre d'entrée : contrôle immédiat du stop (pessimiste)
                pos = S.pos
                if pos is not None:
                    if pos.direction > 0 and l[i] <= pos.sl:
                        close(i, pos.sl - slip, "stop")
                    elif pos.direction < 0 and h[i] + spr[i] >= pos.sl:
                        close(i, pos.sl + slip, "stop")

        # 5) Signal B à la clôture de la barre i (entrée à l'ouverture suivante)
        if (p.b_enabled and S.pos is None and S.b_pending is None and i >= p.b_swing_bars
                and i > S.cooldown_until and b_st <= lon_min[i] < b_en
                and not np.isnan(hadx[i]) and not np.isnan(at[i]) and not np.isnan(rs[i])):
            up = he50[i] > he200[i] and hcl[i] > he50[i] and hadx[i] >= p.b_adx_min
            dn = he50[i] < he200[i] and hcl[i] < he50[i] and hadx[i] >= p.b_adx_min
            k0 = i - p.b_lookback + 1
            sig = 0
            if p.baseline:
                if (up or dn) and rng.random() < 0.02:
                    sig = 1 if rng.random() < 0.5 else -1
            elif up and e20[i] > e50[i]:
                pulled = (l[k0:i + 1] <= e20[k0:i + 1]).any() and rs[k0:i + 1].min() <= p.b_rsi_pull
                if pulled and c[i] > e20[i] and c[i] > h[i - 1] and c[i] > o[i]:
                    sig = 1
            elif dn and e20[i] < e50[i]:
                pulled = (h[k0:i + 1] >= e20[k0:i + 1]).any() and rs[k0:i + 1].max() >= 100 - p.b_rsi_pull
                if pulled and c[i] < e20[i] and c[i] < l[i - 1] and c[i] < o[i]:
                    sig = -1
            if sig:
                s0 = i - p.b_swing_bars + 1
                ref = c[i] + (spr[i] if sig > 0 else 0)
                if sig > 0:
                    sl = l[s0:i + 1].min() - p.b_sl_atr_buf * at[i]
                    sl = min(sl, ref - p.b_min_stop_pips * pip)
                else:
                    sl = h[s0:i + 1].max() + p.b_sl_atr_buf * at[i] + spr[i]
                    sl = max(sl, ref + p.b_min_stop_pips * pip)
                if abs(ref - sl) <= max(p.b_max_stop_atr * at[i], p.b_min_stop_pips * pip):
                    S.b_pending = (sig, sl)

    if S.pos is not None:  # fin des données
        last = len(d) - 1
        close(last, c[last] if S.pos.direction > 0 else c[last] + spr[last], "fin_donnees")
    return S.trades
