"""Shoulder range of motion from accelerometer readings.

Why this works with an accelerometer alone
-----------------------------------------
When the arm is held still, the only acceleration the sensor feels is gravity, so
each still reading tells us which way "down" is in the sensor's own frame.
"Zeroing" stores that direction with the arm relaxed at the side (the reference).
When the straight arm is raised, the sensor turns with it, and the angle between
today's "down" and the reference "down" is exactly how far the arm has been
raised. That angle doesn't change if the wrist twists (a twist spins gravity
around the arm's own axis), which keeps the measurement honest.

Steps for each movement
  1. Low-pass the raw x, y, z (moving average) to strip arm-movement jolts.
  2. Find still stretches: steady readings whose size is close to 1 g.
  3. Turn each still reading into a unit "down" vector u in the sensor frame.
  4. Angle from the reference r:  angle = arccos(u · r).
  5. The movement's result is the highest angle held still for ≥ 0.8 s.
  6. Where the limb ended up: build a frame with z pointing "up" (opposite the
     reference), place the limb end (wrist for raises, wrist relative to the elbow
     for rotations) at distance L from the joint, and give that point both as
     x, y, z (cm) and as spherical coordinates (r, polar θ from +z, azimuth φ).
     Hanging straight down is θ = 180°, straight overhead is θ = 0°, so the
     movement angle is 180° − θ.
  7. Compare with healthy adult ranges (NORMS).

The routine (mobility.PROTOCOL) is one exercise: shoulder rotation lying on your
back, upper arm out to the side on the floor, elbow bent 90° so the forearm points
straight up. Rotating the forearm toward the legs (internal) or the head (external)
tips it away from vertical, and the angle between "down" now and "down" in the
start pose is exactly the rotation. Each rotation uses its own start pose (the
first still second of the step) as the reference, so a slightly different elbow
placement from the zero doesn't matter. Twisting the wrist spins gravity around
the forearm, which doesn't change that angle either. Pure accelerometers can't
see turns about the vertical, which is why rotation standing up with the elbow at
the side isn't used.

The raises (flexion, extension, abduction) are still supported for older checks.

This is a wellness check, not a diagnosis. Expect roughly ±5–10° from a
wrist-worn sensor compared with a goniometer.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

# Healthy adult active range of motion, degrees. AAOS values as tabulated by
# Greene & Heckman (1994), "The Clinical Measurement of Joint Motion"; "lower" is
# the low end of the range usually seen in healthy adults (e.g. Soucie et al. 2011).
NORMS = {
    "flexion":           {"label": "Forward raise (flexion)", "typical": 180, "lower": 160, "joint": "shoulder"},
    "extension":         {"label": "Backward reach (extension)", "typical": 60, "lower": 50, "joint": "shoulder"},
    "abduction":         {"label": "Side raise (abduction)", "typical": 180, "lower": 160, "joint": "shoulder"},
    "external_rotation": {"label": "Rotation toward your head (external)", "typical": 90, "lower": 80, "joint": "elbow"},
    "internal_rotation": {"label": "Rotation toward your legs (internal)", "typical": 70, "lower": 60, "joint": "elbow"},
}
ELEVATION = ("flexion", "extension", "abduction")
MILD_FRACTION = 0.75     # ≥ 75% of the lower normal bound: "a little under"; below: "under"

LOWPASS_S = 0.2
STILL_WINDOW_S = 0.5
STILL_TOL = 0.06         # rolling std per axis, as a fraction of 1 g
MAG_TOL = 0.12           # |‖a‖ − g| / g
MIN_HOLD_S = 0.8
MIN_ANGLE = 10.0

# Body segment lengths as a fraction of height (Drillis & Contini 1966)
UPPER_ARM, FOREARM = 0.186, 0.146
DEFAULT_HEIGHT_CM = 170.0


class MeasureError(ValueError):
    """The readings can't support a measurement (too short, never still...)."""


@dataclass
class Samples:
    t: np.ndarray          # seconds
    a: np.ndarray          # (n, 3) acceleration incl. gravity, any unit

    @classmethod
    def from_payload(cls, p: dict) -> "Samples":
        try:
            t = np.asarray(p["t"], dtype=float) / 1000.0
            a = np.column_stack([np.asarray(p[k], dtype=float) for k in ("x", "y", "z")])
        except (KeyError, TypeError, ValueError) as e:
            raise MeasureError(f"Readings are malformed: {e}") from None
        if len(t) != len(a) or len(t) < 5:
            raise MeasureError("Too few readings.")
        ok = np.isfinite(t) & np.isfinite(a).all(axis=1)
        t, a = t[ok], a[ok]
        order = np.argsort(t, kind="stable")
        return cls(t[order], a[order])

    def between(self, start: float, end: float) -> "Samples":
        m = (self.t >= start) & (self.t <= end)
        return Samples(self.t[m], self.a[m])

    @property
    def rate(self) -> float:
        d = np.diff(self.t)
        d = d[d > 0]
        return float(1.0 / np.median(d)) if len(d) else 0.0


def _moving_avg(x: np.ndarray, n: int) -> np.ndarray:
    if n <= 1:
        return x
    k = np.ones(n) / n
    pad = n // 2
    xp = np.pad(x, ((pad, n - 1 - pad), (0, 0)), mode="edge")
    return np.column_stack([np.convolve(xp[:, i], k, mode="valid") for i in range(x.shape[1])])


def _rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    mean = _moving_avg(x, n)
    var = _moving_avg(x * x, n) - mean * mean
    return np.sqrt(np.clip(var, 0, None))


def analyse(s: Samples, g: float | None = None) -> dict:
    """Low-passed unit "down" vectors and a stillness mask."""
    if len(s.t) < 5 or s.rate <= 0:
        raise MeasureError("Too few readings.")
    fs = s.rate
    lp = _moving_avg(s.a, max(1, round(fs * LOWPASS_S)))
    mag = np.linalg.norm(lp, axis=1)
    g = g or float(np.median(np.linalg.norm(s.a, axis=1)))
    if g <= 0:
        raise MeasureError("Readings are all zero.")
    std = _rolling_std(s.a, max(3, round(fs * STILL_WINDOW_S))).max(axis=1) / g
    still = (std < STILL_TOL) & (np.abs(mag / g - 1) < MAG_TOL)
    u = lp / np.where(mag > 0, mag, 1)[:, None]
    return {"t": s.t, "u": u, "still": still, "g": g, "fs": fs}


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """[start, end) index pairs of True stretches."""
    out, start = [], None
    for i, v in enumerate(mask):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i))
            start = None
    if start is not None:
        out.append((start, len(mask)))
    return out


def _unit(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    if n == 0:
        raise MeasureError("Couldn't find which way is down.")
    return v / n


def calibrate(s: Samples) -> dict:
    """The "zero": the arm relaxed at the side and still. Returns the stored reference."""
    an = analyse(s)
    still = an["still"]
    if still.mean() < 0.6:
        raise MeasureError("Your arm moved while zeroing. Get into the start position and keep still, then try again.")
    raw = s.a[still].mean(axis=0)
    ref = _unit(an["u"][still].mean(axis=0))
    return {"reference": ref.round(6).tolist(), "gravity": round(an["g"], 5),
            "raw_mean": raw.round(5).tolist(), "still_fraction": round(float(still.mean()), 3),
            "samples": int(len(s.t)), "rate_hz": round(an["fs"], 1)}


def _frame(ref: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Orthonormal ex, ey, ez with ez opposite the reference ("up")."""
    ez = -ref
    seed = np.eye(3)[int(np.argmin(np.abs(ref)))]
    ex = _unit(seed - seed.dot(ez) * ez)
    return ex, np.cross(ez, ex), ez


def _start_pose(an: dict) -> np.ndarray:
    """Reference for a rotation: the first still stretch in the first 40% of the step."""
    t = an["t"]
    cutoff = t[0] + 0.4 * (t[-1] - t[0])
    n = max(2, round(an["fs"] * 1.0))
    for a, b in _runs(an["still"]):
        if t[a] <= cutoff and t[b - 1] - t[a] >= 0.5:
            # only the first second: a slow move can look "still" and would drag the start along
            return _unit(an["u"][a:min(b, a + n)].mean(axis=0))
    raise MeasureError("Couldn't find the start position. Hold it still for a second before moving.")


def measure(movement: str, s: Samples, reference: list[float], gravity: float | None,
            height_cm: float | None = None) -> dict:
    if movement not in NORMS:
        raise MeasureError(f"Unknown movement {movement!r}")
    an = analyse(s, gravity)
    ref = _start_pose(an) if movement not in ELEVATION else _unit(np.asarray(reference, dtype=float))
    angles = np.degrees(np.arccos(np.clip(an["u"] @ ref, -1, 1)))

    # A slow movement also looks "still" to an accelerometer, so a still stretch can include
    # the way up and down. Within each one, take the best 0.8 s window: the hold.
    n = max(2, round(an["fs"] * MIN_HOLD_S))
    best = None
    for a, b in _runs(an["still"] & (angles >= MIN_ANGLE)):
        if b - a < n:
            continue
        win = np.lib.stride_tricks.sliding_window_view(angles[a:b], n)
        med = np.median(win, axis=1)
        i = int(np.argmax(med))
        ang = float(med[i])
        if best is None or ang > best[0]:
            near = np.abs(angles[a:b] - ang) <= 3          # how long they stayed at that position
            best = (ang, _unit(an["u"][a + i:a + i + n].mean(axis=0)), float(near.sum() / an["fs"]))
    if best is None:
        raise MeasureError("Couldn't find a held end position. Hold at your furthest point for 2 seconds.")
    angle, u, held = best

    # where the limb ended up, relative to its joint (z up)
    h = height_cm or DEFAULT_HEIGHT_CM
    if movement in ELEVATION:
        # straight arm from the shoulder; hanging down = (0, 0, −L). x, y come from the sensor's
        # own axes until orient() turns them so the forward raise points along +x.
        length = h * (UPPER_ARM + FOREARM)
        ex, ey, ez = _frame(ref)
        gx, gy, gz = u.dot(ex), u.dot(ey), u.dot(ez)
        limb = _unit(np.array([-gx, -gy, gz]))
    else:
        # forearm from the elbow, lying on your back: starts pointing straight up (+z);
        # external rotation tips the hand toward your head (+x), internal toward your legs (−x).
        # The polar angle θ is then the rotation itself.
        length = h * FOREARM
        a = math.radians(angle)
        toward = 1.0 if movement == "external_rotation" else -1.0
        limb = np.array([toward * math.sin(a), 0.0, math.cos(a)])
    p = limb * length
    out = _position(p, NORMS[movement]["joint"])

    norm = NORMS[movement]
    status = ("normal" if angle >= norm["lower"]
              else "slightly_under" if angle >= MILD_FRACTION * norm["lower"] else "under")
    return {
        "movement": movement, "label": norm["label"],
        "angle": round(angle, 1),
        "normal": {"typical": norm["typical"], "lower": norm["lower"]},
        "percent_of_typical": round(100 * angle / norm["typical"]),
        "status": status,
        "held_s": round(float(held), 1),
        **out,
    }


def _position(p: np.ndarray, joint: str) -> dict:
    r = float(np.linalg.norm(p))
    polar = math.degrees(math.acos(max(-1.0, min(1.0, p[2] / r)))) if r else 0.0
    azimuth = math.degrees(math.atan2(p[1], p[0])) if r else 0.0
    return {"position_cm": {"x": round(float(p[0]), 1), "y": round(float(p[1]), 1), "z": round(float(p[2]), 1),
                            "relative_to": joint},
            "spherical": {"r_cm": round(r, 1), "polar_deg": round(polar, 1), "azimuth_deg": round(azimuth, 1)}}


def orient(results: list[dict]) -> list[dict]:
    """Turn the raises so forward is azimuth 0° (taken from the forward raise), and check
    the side raise really went out to the side."""
    flex = next((r for r in results if r.get("movement") == "flexion" and "angle" in r), None)
    if not flex or flex["angle"] < 30:
        return results
    off = flex["spherical"]["azimuth_deg"]
    for r in results:
        if r.get("movement") not in ELEVATION or "angle" not in r:
            continue
        sp = r["spherical"]
        az = math.radians(sp["azimuth_deg"] - off)
        pol = math.radians(sp["polar_deg"])
        p = sp["r_cm"] * np.array([math.sin(pol) * math.cos(az), math.sin(pol) * math.sin(az), math.cos(pol)])
        r.update(_position(p, r["position_cm"]["relative_to"]))
        r["spherical"]["azimuth_deg"] = round((math.degrees(az) + 180) % 360 - 180, 1)
        if r["movement"] == "abduction" and r["angle"] >= 30:
            side = abs(abs(r["spherical"]["azimuth_deg"]) - 90)
            if side > 35:
                r["note"] = "Your arm drifted forward or back. Keep it out to the side, in line with your body."
    return results


SUMMARY = {
    "normal": "Within the normal range for healthy adults",
    "slightly_under": "A little under the normal range",
    "under": "Under the normal range",
}


def summarise(results: list[dict]) -> dict:
    measured = [r for r in results if "angle" in r]
    if not measured:
        return {"status": "incomplete", "text": "Nothing could be measured. Try again, holding each end position."}
    worst = max(measured, key=lambda r: ["normal", "slightly_under", "under"].index(r["status"]))
    under = [r["label"] for r in measured if r["status"] == "under"]
    slight = [r["label"] for r in measured if r["status"] == "slightly_under"]
    if not under and not slight:
        text = SUMMARY["normal"]
    else:
        parts = ([f"Under the normal range for {', '.join(under)}"] if under else []) +                 ([f"{'a' if under else 'A'} little under for {', '.join(slight)}"] if slight else [])
        text = "; ".join(parts)
    if len(measured) < len(results):
        text += f" ({len(results) - len(measured)} movement{'s' if len(results) - len(measured) > 1 else ''} couldn't be measured)"
    return {"status": worst["status"], "text": text}


# ------------------------------------------------------------------ simulation (tests, practice mode)
def _rot(axis: np.ndarray, deg: float) -> np.ndarray:
    axis = axis / np.linalg.norm(axis)
    a = math.radians(deg)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + math.sin(a) * k + (1 - math.cos(a)) * k @ k


def simulate(angles: dict[str, float], rate: float = 50.0, noise: float = 0.01, g: float = 9.81,
             seed: int = 1, shake: float = 0.12) -> tuple[dict, dict, list[dict]]:
    """Fake readings for a sensor on the wrist: (zero payload, capture payload, steps).

    Sensor frame: x along the forearm toward the hand, y toward the thumb, z out of
    the back of the wrist. Arm hanging, thumb forward: gravity is +x in the sensor frame.
    Lying on your back with the forearm pointing up: gravity is −x (toward the elbow).
    The zero is taken hanging if there are raises, else in the lying start pose.
    """
    rng = np.random.default_rng(seed)
    down = np.array([1.0, 0, 0])                         # gravity in the sensor frame, arm hanging
    up = np.array([-1.0, 0, 0])                          # lying on your back, forearm pointing at the ceiling
    plan = {"flexion": (down, np.array([0, 0, 1.0])), "extension": (down, np.array([0, 0, -1.0])),
            "abduction": (down, np.array([0, -1.0, 0])),
            "external_rotation": (up, np.array([0, 1.0, 0])), "internal_rotation": (up, np.array([0, -1.0, 0]))}

    def segment(t0: float, base: np.ndarray, axis: np.ndarray, legs: list[tuple[float, float, float]]):
        """legs: (seconds, angle from, angle to); gravity is `base` turned by the angle."""
        ts, vs, t = [], [], t0
        for dur, a0, a1 in legs:
            n = max(1, int(dur * rate))
            for k in range(n):
                ang = a0 + (a1 - a0) * k / n
                jolt = 0.0 if a0 == a1 else shake
                vs.append(_rot(axis, ang) @ base * g + rng.normal(0, noise * g + jolt * g, 3))
                ts.append(t)
                t += 1 / rate
        return ts, vs

    def payload(ts, vs):
        a = np.array(vs)
        return {"t": [round(x * 1000) for x in ts], "x": a[:, 0].round(4).tolist(),
                "y": a[:, 1].round(4).tolist(), "z": a[:, 2].round(4).tolist()}

    zero_base = down if any(m in ELEVATION for m in angles) else up
    zero = payload(*segment(0, zero_base, np.array([0, 0, 1.0]), [(3.0, 0, 0)]))

    t, all_t, all_v, steps = 10.0, [], [], []
    for mv, ang in angles.items():
        base, axis = plan[mv]
        ts, vs = segment(t, base, axis, [(2.5, 0, 0), (2.5, 0, ang), (2.5, ang, ang), (2.0, ang, 0), (1.5, 0, 0)])
        steps.append({"movement": mv, "start": round(t * 1000), "end": round(ts[-1] * 1000)})
        all_t += ts
        all_v += vs
        t = ts[-1] + 1.0
    return zero, payload(all_t, all_v), steps
