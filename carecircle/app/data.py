"""Per-person wearable data, read from the preprocessed tables.

`RealSource` serves the actual Sensor Bio export. `SyntheticSource` derives a
believable second person from the same data (days reordered, levels shifted) so a
circle can have more than one wearer, and can inject a "rough stretch" scenario for
demos. Both expose the same interface, so swapping in the live Sensor Bio API later
means writing one more class.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from .config import DERIVED_DIR, TZ


@lru_cache(maxsize=8)
def _load(derived: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = Path(derived)
    minutes = pd.read_csv(d / "minutes.csv")
    minutes["minute"] = pd.to_datetime(minutes["minute"], utc=True).dt.tz_convert(TZ)
    minutes = minutes.set_index("minute").sort_index()
    daily = pd.read_csv(d / "daily.csv", parse_dates=["date"])
    daily["date"] = daily["date"].dt.date
    daily = daily.set_index("date").sort_index()
    minutes, daily = _drop_charging(minutes, daily)
    return minutes, daily


# what a band on its charger "measures" isn't the person: leave it out
_NOT_WHILE_CHARGING = ("steps", "active_seconds", "hr", "rr", "hrv", "bbi_hr", "bbi_rmssd", "cadence_spm")


def _drop_charging(minutes: pd.DataFrame, daily: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    from .charging import detect
    if "charging" not in minutes:
        minutes["charging"] = detect(minutes)
    c = minutes["charging"].astype(bool)
    if "worn" in minutes:
        minutes.loc[c, "worn"] = False
    if "activity" in minutes:
        minutes.loc[c, "activity"] = "not_worn"
    for col in _NOT_WHILE_CHARGING:
        if col in minutes:
            minutes.loc[c, col] = float("nan")
    per_day = minutes.groupby(minutes.index.date)
    daily["charging_min"] = per_day["charging"].sum().reindex(daily.index).fillna(0).astype(int)
    if "worn" in minutes and "worn_min" in daily:
        daily["worn_min"] = per_day["worn"].sum().reindex(daily.index).fillna(daily["worn_min"])
    return minutes, daily


class DataSource:
    def minutes(self) -> pd.DataFrame:  # index: tz-aware minute
        raise NotImplementedError

    def daily(self) -> pd.DataFrame:  # index: date
        raise NotImplementedError

    def span(self) -> tuple[pd.Timestamp, pd.Timestamp]:
        m = self.minutes()
        return m.index.min(), m.index.max()

    def minutes_between(self, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
        m = self.minutes()
        return m[(m.index >= start) & (m.index < end)]

    def minute_at(self, t: pd.Timestamp) -> pd.Series | None:
        m = self.minutes()
        t = t.floor("min")
        if t in m.index:
            return m.loc[t]
        return None

    def daily_upto(self, day) -> pd.DataFrame:
        d = self.daily()
        return d[d.index <= day]


@dataclass
class RealSource(DataSource):
    derived: str = str(DERIVED_DIR)

    def minutes(self):
        return _load(self.derived)[0]

    def daily(self):
        return _load(self.derived)[1]


@dataclass
class SyntheticSource(DataSource):
    """A different person built from the real recording.

    day_order: permutation of real day offsets, so their week has a different rhythm
    steps_scale / hr_shift / sleep_scale: level differences between people
    rough_from: ISO date; from this day on, apply a rough-stretch scenario
    """

    seed: int = 1
    steps_scale: float = 1.0
    hr_shift: float = 0.0
    sleep_scale: float = 1.0
    rough_from: str | None = None
    derived: str = str(DERIVED_DIR)
    _cache: dict = field(default_factory=dict, repr=False)

    def _build(self):
        if "m" in self._cache:
            return
        real_m, real_d = _load(self.derived)
        days = list(real_d.index)
        rng = np.random.default_rng(self.seed)
        order = list(rng.permutation(len(days)))
        mapping = {days[i]: days[j] for i, j in enumerate(order)}  # target day ← source day

        m_parts = []
        for target, source in mapping.items():
            src = real_m[real_m.index.date == source].copy()
            if src.empty:
                continue
            delta = pd.Timestamp(target) - pd.Timestamp(source)
            src.index = src.index + delta
            m_parts.append(src)
        m = pd.concat(m_parts).sort_index()
        m = m[~m.index.duplicated()]
        d = real_d.loc[[mapping[t] for t in days]].copy()
        d.index = days
        d = d.astype({c: float for c in d.columns if pd.api.types.is_numeric_dtype(d[c])})
        m["steps"] = m["steps"].astype(float)
        m["hr"] = m["hr"].astype(float)

        m["steps"] = m["steps"] * self.steps_scale
        m["hr"] = m["hr"] + self.hr_shift
        d["steps"] = d["steps"] * self.steps_scale
        d["day_hr"] = d["day_hr"] + self.hr_shift
        d["resting_hr"] = d["resting_hr"] + self.hr_shift
        d["sleep_min"] = d["sleep_min"] * self.sleep_scale

        if self.rough_from:
            start = pd.Timestamp(self.rough_from).date()
            rough = d.index >= start
            n = np.arange(rough.sum()) + 1  # gets a little worse each day
            d.loc[rough, "sleep_min"] *= np.clip(0.8 - 0.05 * n, 0.55, 1)
            d.loc[rough, "resting_hrv"] *= np.clip(0.8 - 0.06 * n, 0.5, 1)
            d.loc[rough, "resting_hr"] += 2 + n
            d.loc[rough, "recovery_score"] = np.clip(d.loc[rough, "recovery_score"] * 0.6, 5, 100)
            d.loc[rough, "sleep_score"] = np.clip(d.loc[rough, "sleep_score"] * 0.75, 10, 100)
            d.loc[rough, "steps"] *= np.clip(0.6 - 0.05 * n, 0.3, 1)
            d.loc[rough, "active_min"] *= np.clip(0.6 - 0.05 * n, 0.3, 1)
            d.loc[rough, "bed_hour"] += 1.0 + 0.3 * n
            rough_m = m.index.date >= start
            m.loc[rough_m, "steps"] *= 0.5
            moving = rough_m & m["activity"].isin(["walking", "running", "strength", "moving"]).values
            # half of their movement minutes become still
            flip = moving & (np.random.default_rng(self.seed + 7).random(len(m)) < 0.5)
            m.loc[flip, "activity"] = "still"
            # tense afternoons: heart rate up while sitting still, 2–4pm
            hours = m.index.hour
            tense = rough_m & (hours >= 14) & (hours < 16) & m["activity"].isin(["still", "light"]).values
            m.loc[tense, "hr"] = m.loc[tense, "hr"] + 22
        # bands report whole numbers
        whole = [c for c in ("steps", "sleep_min", "resting_hr", "resting_hrv", "sleep_score", "recovery_score",
                             "activity_score", "active_min", "day_hr") if c in d.columns]
        d[whole] = d[whole].round()
        self._cache["m"], self._cache["d"] = m, d

    def minutes(self):
        self._build()
        return self._cache["m"]

    def daily(self):
        self._build()
        return self._cache["d"]


# ------------------------------------------------------------------ recorded datasets
# data/derived is the original demo week; data/private/<alias>/derived holds others'
# imported exports (pipeline/import_raw.py), git-ignored and known only by alias.
PRIVATE_DIR = DERIVED_DIR.parent / "private"
_ALIAS = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")


def dataset_dir(name: str | None) -> Path:
    if not name or name == "default":
        return DERIVED_DIR
    if not _ALIAS.fullmatch(name) or not (PRIVATE_DIR / name / "derived" / "daily.csv").exists():
        raise ValueError(f"unknown dataset {name!r}")
    return PRIVATE_DIR / name / "derived"


def datasets() -> list[dict]:
    out = [{"name": "default", "label": "Recorded demo week", "days": None}]
    if PRIVATE_DIR.exists():
        for d in sorted(PRIVATE_DIR.iterdir()):
            meta = d / "derived" / "meta.json"
            if _ALIAS.fullmatch(d.name) and (d / "derived" / "daily.csv").exists():
                info = json.loads(meta.read_text()) if meta.exists() else {}
                out.append({"name": d.name, "label": f"Recorded data: {d.name}", "days": info.get("days")})
    return out


def recorded(name: str | None = None) -> "RealSource":
    return RealSource(derived=str(dataset_dir(name)))


def demo_band_source(dataset: str | None, spec: dict | None = None) -> DataSource:
    """What a demo band replays: a recorded dataset, or a synthetic person built from one
    (demo accounts from scripts/seed_web_demo.py), so a demo cast doesn't all look alike."""
    if spec and spec.get("kind") == "synthetic":
        return source_from_spec(spec)
    return recorded(dataset)


def source_from_spec(spec: dict | None) -> DataSource | None:
    """Users store a small JSON spec saying where their data comes from."""
    if not spec:
        return None
    kind = spec.get("kind")
    if kind == "real":
        return recorded(spec.get("dataset"))
    if kind == "synthetic":
        params = {k: v for k, v in spec.items() if k != "kind"}
        return _synthetic_cached(tuple(sorted(params.items())))
    raise ValueError(f"unknown data source {kind!r}")


@lru_cache(maxsize=32)
def _synthetic_cached(params: tuple) -> SyntheticSource:
    return SyntheticSource(**dict(params))
