"""Conversion de l'heure serveur du broker vers GMT puis vers l'heure de Londres.

La plupart des brokers MT5 utilisent GMT+2 en hiver et GMT+3 quand l'heure d'été
américaine est active (minuit serveur = 17h00 à New York). Le même calcul existe
dans l'EA MQL5 (fonctions ServerToGmt / GmtToLondon) : les deux doivent rester identiques.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd


def _nth_sunday(year: int, month: int, n: int) -> dt.date:
    d = dt.date(year, month, 1)
    first_sunday = d + dt.timedelta(days=(6 - d.weekday()) % 7)
    return first_sunday + dt.timedelta(weeks=n - 1)


def _last_sunday(year: int, month: int) -> dt.date:
    nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - dt.timedelta(days=1)
    return last - dt.timedelta(days=(last.weekday() - 6) % 7)


def us_dst(day: dt.date) -> bool:
    """Heure d'été US : du 2e dimanche de mars au 1er dimanche de novembre (au jour près)."""
    return _nth_sunday(day.year, 3, 2) <= day < _nth_sunday(day.year, 11, 1)


def eu_dst(day: dt.date) -> bool:
    """Heure d'été UE/UK : du dernier dimanche de mars au dernier dimanche d'octobre."""
    return _last_sunday(day.year, 3) <= day < _last_sunday(day.year, 10)


def server_offset_hours(day: dt.date, base: int = 2, rule: str = "US") -> int:
    if rule == "US":
        return base + int(us_dst(day))
    if rule == "EU":
        return base + int(eu_dst(day))
    return base  # "NONE" : décalage fixe


def add_time_columns(df: pd.DataFrame, base: int = 2, rule: str = "US") -> pd.DataFrame:
    """Ajoute gmt, london (horodatages) et quelques champs dérivés. L'index est l'heure serveur."""
    days = pd.Series(df.index.date, index=df.index)
    uniq = {d: server_offset_hours(d, base, rule) for d in set(days)}
    offs = days.map(uniq).astype(int).to_numpy()
    gmt = df.index - pd.to_timedelta(offs, unit="h")
    gdays = pd.Series(gmt.date)
    uk = {d: int(eu_dst(d)) for d in set(gdays)}
    london = gmt + pd.to_timedelta(gdays.map(uk).astype(int).to_numpy(), unit="h")
    out = df.copy()
    out["gmt"] = gmt
    out["london"] = london
    out["lon_min"] = london.hour * 60 + london.minute  # minutes depuis minuit, heure de Londres
    out["lon_date"] = london.normalize()
    out["gmt_wd"] = gmt.weekday  # 0 = lundi
    out["gmt_hour"] = gmt.hour + gmt.minute / 60.0
    return out


def hhmm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


__all__ = ["us_dst", "eu_dst", "server_offset_hours", "add_time_columns", "hhmm"]
