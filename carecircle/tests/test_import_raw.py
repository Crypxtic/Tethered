"""Importing someone's raw export: ids stay out, dates move, PPG is never read; datasets link per person."""
import json
import shutil
import zipfile
from datetime import date

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import config as cfg
from app import data, db
from app.main import app
from app.mobility import parse_imu_csv
from pipeline import import_raw
from pipeline.preprocess import TZ

USER_ID = "u0secretuserid4242"
JOB_ID = "jobid0secret9999"


def make_zip(tmp_path, minutes=60):
    start = pd.Timestamp("2026-11-01 15:00", tz=TZ).tz_convert("UTC")
    t0 = start.value                                         # ns since epoch
    n = minutes * 60 * import_raw.FS
    rng = np.random.default_rng(0)
    ts = t0 + np.arange(n) * (1_000_000_000 // import_raw.FS)
    acc = np.c_[np.ones(n), np.zeros(n), np.zeros(n)] + rng.normal(0, 0.004, (n, 3))
    imu = "ts(ns),accX,accY,accZ\n" + "\n".join(f"{t},{x:.4f},{y:.4f},{z:.4f}" for t, (x, y, z) in zip(ts, acc))
    beats = np.arange(t0, t0 + minutes * 60 * 10**9, 900_000_000)
    bbi = "ts(ns),bbiVal\n" + "\n".join(f"{t},900" for t in beats)
    temp = "ts(ns),temperature_degC\n" + "\n".join(f"{t},33.5" for t in beats[::60])
    zp = tmp_path / f"csv_from_2026-11-01_to_2026-11-01_jobid_{JOB_ID}.zip"
    with zipfile.ZipFile(zp, "w") as z:
        day = f"{USER_ID}/20261101/"
        z.writestr(day + "imu.csv", imu)
        z.writestr(day + "bbi.csv", bbi)
        z.writestr(day + "skin_temperature.csv", temp)
        z.writestr(day + "ppg.csv", "ts(ns),ppg_green,ppg_red,ppg_ir\n1,2,3,4\n")
    return zp


def test_import_keeps_ids_out_and_moves_dates(tmp_path, monkeypatch):
    zp = make_zip(tmp_path)
    opened = []
    real_open = zipfile.ZipFile.open
    monkeypatch.setattr(zipfile.ZipFile, "open", lambda self, name, *a, **k: (
        opened.append(getattr(name, "filename", name)), real_open(self, name, *a, **k))[1])
    out = import_raw.build([zp], "person-t", tmp_path / "private", end_on=date(2026, 12, 1))

    assert not any(p.endswith("ppg.csv") for p in opened)
    for f in out.iterdir():
        text = f.read_text()
        assert USER_ID not in text and JOB_ID not in text, f.name
    assert USER_ID not in str(out) and JOB_ID not in str(out)
    meta = json.loads((out / "meta.json").read_text())
    assert meta["alias"] == "person-t" and meta["dates_shifted_by_days"] == 30
    m = pd.read_csv(out / "minutes.csv")
    first = pd.to_datetime(m.minute, utc=True).dt.tz_convert(TZ).min()
    assert first.date() == date(2026, 12, 1) and first.hour == 0     # whole days only: time of day kept
    assert m.hr.dropna().round().eq(67).all()                         # 900 ms beats


def test_import_refuses_unsafe_alias(tmp_path):
    with pytest.raises(SystemExit):
        import_raw.build([tmp_path / "x.zip"], "../Real Name", tmp_path)


def night(moves_every=25):
    """Minute features for 6 pm → noon: a still night 11 pm–7 am with a turn every `moves_every` min."""
    idx = pd.date_range("2026-11-01 18:00", "2026-11-02 12:00", freq="min", tz=TZ, inclusive="left")
    m = pd.DataFrame(index=idx)
    m["imu_samples"] = 3000.0
    m["skin_temp"] = 33.0
    asleep = (idx.hour >= 23) | (idx.hour < 7)
    rng = np.random.default_rng(1)
    m["mag_sd"] = np.where(asleep, 0.002, 0.09)
    m["pitch"] = np.where(asleep, 10.0, rng.normal(0, 25, len(idx)))
    turns = asleep & (np.arange(len(idx)) % moves_every == 0)
    m.loc[turns, "mag_sd"] = 0.2
    m.loc[turns, "pitch"] = -40.0
    m["bbi_hr"] = np.where(asleep, 55.0, 80.0)
    m["bbi_rmssd"] = np.where(asleep, 60.0, 30.0)
    return m


def test_sleep_rides_over_turns_in_the_night():
    s = import_raw.find_sleep(night())
    assert len(s) == 1
    row = s.iloc[0]
    bed, wake = pd.Timestamp("2026-11-01 23:00", tz=TZ), pd.Timestamp("2026-11-02 07:00", tz=TZ)
    assert abs(row.start - bed) <= pd.Timedelta(minutes=10) and abs(row.end - wake) <= pd.Timedelta(minutes=10)
    assert 420 <= row.asleep_min <= 480 and row.resting_hr == 55.0


def test_awake_day_is_not_sleep():
    m = night()
    m["mag_sd"], m["pitch"] = 0.09, np.random.default_rng(2).normal(0, 25, len(m))
    assert import_raw.find_sleep(m).empty


# ------------------------------------------------------------------ datasets in the app
@pytest.fixture
def private(tmp_path, monkeypatch):
    root = tmp_path / "private"
    shutil.copytree(cfg.DERIVED_DIR, root / "person-t" / "derived")    # any app-format dataset will do
    monkeypatch.setattr(data, "PRIVATE_DIR", root)
    return root


def test_dataset_names_are_checked(private):
    assert data.dataset_dir("person-t") == private / "person-t" / "derived"
    assert data.dataset_dir(None) == cfg.DERIVED_DIR
    for bad in ("../derived", "Person-T", "person-x", "a/b"):
        with pytest.raises(ValueError):
            data.dataset_dir(bad)
    assert [d["name"] for d in data.datasets()] == ["default", "person-t"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "d.db")
    monkeypatch.setattr(db, "DB_PATH", cfg.DB_PATH)
    db.reset(cfg.DB_PATH)
    c = TestClient(app)
    c.post("/api/auth/signup", json={"name": "Ana", "email": "ana@example.com", "password": "long enough pw"})
    return c


def test_link_a_recorded_dataset(client, private):
    assert client.post("/api/band/demo", json={"dataset": "nope"}).status_code == 404
    assert client.post("/api/band/demo", json={"dataset": "../derived"}).status_code == 404
    assert [d["name"] for d in client.get("/api/band").json()["datasets"]] == ["default", "person-t"]

    client.post("/api/band/demo")
    assert client.get("/api/dashboard").status_code == 200
    uid = db.q1("SELECT id FROM users")["id"]
    assert db.q1("SELECT COUNT(*) n FROM daily_metrics WHERE user_id=?", uid)["n"] > 0

    link = client.post("/api/band/demo", json={"dataset": "person-t"}).json()["link"]
    assert link["provider"] == "demo" and link["external_id"] == "person-t"
    # history from the old source is gone, so it can't skew the new baseline
    assert db.q1("SELECT COUNT(*) n FROM daily_metrics WHERE user_id=?", uid)["n"] == 0
    assert client.get("/api/dashboard").json()["linked"] is True
    # relinking the same dataset keeps history
    client.get("/api/dashboard")
    n = db.q1("SELECT COUNT(*) n FROM daily_metrics WHERE user_id=?", uid)["n"]
    client.post("/api/band/demo", json={"dataset": "person-t"})
    assert db.q1("SELECT COUNT(*) n FROM daily_metrics WHERE user_id=?", uid)["n"] == n > 0


def test_real_export_imu_headers():
    rows = [f"{1_765_000_000_000_000_000 + i * 20_000_000},{0.1 * i:.1f},-0.5,0.8" for i in range(10)]
    r = parse_imu_csv("ts(ns),accX,accY,accZ\n" + "\n".join(rows))
    assert r["t"][0] == 1_765_000_000_000 and r["t"][1] - r["t"][0] == pytest.approx(20)
    assert r["x"][3] == pytest.approx(0.3) and r["y"][0] == -0.5 and r["z"][0] == 0.8
    # same columns, different order: names win over position
    r = parse_imu_csv("ts(ns),accZ,accX,accY\n" + "\n".join(rows))
    assert r["z"][3] == pytest.approx(0.3) and r["x"][0] == -0.5 and r["y"][0] == 0.8
