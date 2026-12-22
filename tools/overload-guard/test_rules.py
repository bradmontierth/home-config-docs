#!/usr/bin/env python3
"""Replay scenarios through guard.Rules: python3 test_rules.py (no root, touches nothing)."""
import guard


def run(minutes, capped=False, **kw):
    r, got = kw.pop("rules", None) or guard.Rules(), []
    t0 = kw.pop("t0", 1000)
    for t in range(t0, t0 + minutes * 60, guard.SAMPLE_S):
        got += [(t - t0, a) for a in r.step(t, kw["l1"], kw["psi"], kw["temp"], kw["mhz"], kw["cores"], capped)]
    return r, got


def names(got):
    return [a for _, a in got]


COOL = dict(temp=66, mhz=2900, cores=4.0)
assert run(6, l1=19, psi=80, **COOL)[1] == [], "2026-12-21 render: no action"
assert run(30, l1=14, psi=87, temp=60, mhz=2900, cores=3.0)[1] == [], "quota-limited render: silent"
r, got = run(60, l1=19, psi=95, **COOL)
assert got == [(600, "busy")] and r.emerg_since is None, "long cool render: one alert, tank not triggered"
_, got = run(8, l1=150, psi=94, temp=97, mhz=200, cores=3.9)
assert got[0] == (60, "shed") and names(got).count("shed") == 1 and got[1] == (180, "cap"), "2026-11-30 heat"
assert names(run(8, l1=30, psi=90, temp=70, mhz=200, cores=3.9)[1])[0] == "shed", "slow clock alone"
assert run(8, l1=5, psi=12, temp=45, mhz=900, cores=1.0)[1] == [], "idle clocks are not throttling"
_, got = run(8, l1=80, psi=95, **COOL)
assert got[0] == (180, "cap") and "shed" not in names(got), "cool runaway: cap, no shed"
_, got = run(31, capped=True, l1=2.5, psi=74, temp=44, mhz=2900, cores=1.0)
assert got[0] == (1800, "release"), "caps lift although capped tasks hold pressure at 74%"
r, _ = run(5, l1=150, psi=94, temp=97, mhz=200, cores=3.9)
run(2, rules=r, t0=2000, l1=2, psi=10, temp=45, mhz=2900, cores=1.0)
assert "shed" in names(run(3, rules=r, t0=3000, l1=150, psi=94, temp=97, mhz=200, cores=3.9)[1]), "re-arms"
assert guard.describe("system.slice/x.service")[1] and "realtime" in guard.PROTECTED
print("ok")
