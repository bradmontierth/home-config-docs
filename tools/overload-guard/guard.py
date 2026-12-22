#!/usr/bin/env python3
"""Beelink CPU overload guard (root systemd service overload-guard.service).

Why: 2026-11-28 23:44 -> 04:05 something ran ~500 runnable threads on the 4-core
beelink; HA stopped recording, AdGuard DNS timed out, voice bridges dropped, for
4 h with nobody told. This loop runs at top CPU weight and nice -15, so it still
gets scheduled during an overload.

Every SAMPLE_S seconds it reads load, CPU pressure, package temperature, core
clocks and every leaf cgroup's cpu.stat, then (class Rules):
  THERMAL (>= THERMAL_C, or clocks < SLOW_MHZ while the CPU is busy): after SHED_S
    cap the SHED list to SHED_CORES; after HOT_S also cap the busiest unprotected
    cgroup to THROTTLE_CORES, another every ESCALATE_S (max MAX_CAPS).
  RUNAWAY (load1 > RUNAWAY_LOAD, any temperature): after HOT_S cap the busiest
    unprotected cgroup the same way. Nothing is shed.
  BUSY but cool (load1 > HOT_LOAD or pressure > HOT_PSI): real work. Never capped;
    one Pushover after BUSY_ALERT_S. (2026-12-21: a film render at load 19 and
    66 C got ten bystanders capped, voice bridges included.)
Capping never kills or restarts anything. Each action writes a snapshot to LOG_DIR.
After RELEASE_S calm every cap is restored. Pressure is ignored while caps are
on: capped tasks count as waiting, which held it at ~74% on an idle box and
would have kept the caps on forever.

Protected (never capped): every container in PROTECTED, and every non-docker
cgroup in system.slice (sshd, dockerd, containerd, tailscaled, journald, cron,
this guard) plus init.scope.

Status for the tank watcher: /run/overload-guard/status.json (world-readable).
Manual: `guard.py --release` restores all caps now; `--status` prints status.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

CG = Path("/sys/fs/cgroup")
STATE = Path("/var/lib/overload-guard/state.json")
STATUS = Path("/run/overload-guard/status.json")
LOG_DIR = Path("/var/log/overload-guard")
PUSHOVER_ENV = Path("/home/pi/cecret_lake/pushover/.env")
DOCKER_DIR = Path("/var/lib/docker/containers")

NCPU = os.cpu_count() or 4
SAMPLE_S = 15
HOT_LOAD = max(16.0, 4.0 * NCPU)       # load1 above this = overloaded
HOT_PSI = 85.0                         # or cpu "some" avg60 above this
CALM_LOAD = 2.0 * NCPU
CALM_PSI = 60.0                        # normal idle on this box is ~35-40
HOT_S = 180
RUNAWAY_LOAD = 15.0 * NCPU             # 60: capped even when cool (bad nights: 150-400)
BUSY_ALERT_S = 600
ESCALATE_S = 120
RELEASE_S = 1800
THROTTLE_CORES = 1.0
MAX_CAPS = 4
MIN_OFFENDER_CORES = 0.5

PROTECTED = {
    "homeassistant", "node-red-container-main", "adguardhome", "mosquitto",
    "zigbee2mqtt", "zwave-js-ui", "caseta2mqtt", "homebridge-homebridge-1",
    "voice-orchestrator", "snapserver", "music-assistant-server",
    "tts-router-wyoming_openai-1", "tts_router_new-wyoming_openai-1",
    "realtime",   # the roofline light show
}


# Shed first, before hunting an offender: least important, Brad's order
# (2026-11-30: "it's 4 a.m., I don't need a voice pipeline in my kids' rooms").
# Capped to SHED_CORES (effectively paused) only when the CPU is in thermal trouble; restored with the other caps after 30 min calm.
SHED = [
    "claire-voice-bridge", "simon-voice-bridge", "master-echo-dot-bridge",
    "roofline-stems.service", "pixel-monitor.service", "realtime-media-worker-1",
    "immich_machine_learning", "stirling-pdf", "loki", "spotiflac-web",
]   # NOT home-agent-runner / claude-knowledge: Brad's phone + voice agents (offender cap only)
SHED_CORES = 0.05
SHED_S = 60                            # in thermal trouble this long -> shed
THERMAL_C = 90                         # package temp at/above = throttling territory
SLOW_MHZ = 1000                        # average core clock below = throttled


class Rules:
    """Timers and decisions only (no I/O), so test_rules.py can replay a night."""

    def __init__(self) -> None:
        self.thermal_since = self.emerg_since = self.busy_since = self.calm_since = None
        self.last_cap = None
        self.shed_done = self.busy_alerted = False

    def step(self, now: float, l1: float, psi: float, temp: int, mhz: int, cores: float,
             capped: bool) -> list[str]:
        self.thermal = l1 > NCPU and (temp >= THERMAL_C or (0 < mhz < SLOW_MHZ and cores > NCPU / 2))
        emergency = self.thermal or l1 > RUNAWAY_LOAD
        busy = l1 > HOT_LOAD or (psi > HOT_PSI and not capped)
        calm = l1 < CALM_LOAD and temp < THERMAL_C - 10 and (capped or psi < CALM_PSI)
        self.thermal_since = (self.thermal_since or now) if self.thermal else None
        self.emerg_since = (self.emerg_since or now) if emergency else None
        self.busy_since = (self.busy_since or now) if busy else None
        self.calm_since = (self.calm_since or now) if calm else None
        out = []
        if self.thermal_since and now - self.thermal_since >= SHED_S and not self.shed_done:
            self.shed_done = True
            out.append("shed")
        if (self.emerg_since and now - self.emerg_since >= HOT_S
                and (self.last_cap is None or now - self.last_cap >= ESCALATE_S)):
            self.last_cap = now
            self.busy_alerted = True       # the cap alert already told Brad
            out.append("cap")
        elif self.busy_since and now - self.busy_since >= BUSY_ALERT_S and not self.busy_alerted:
            self.busy_alerted = True
            out.append("busy")
        if self.calm_since:
            self.last_cap, self.busy_alerted = None, False
            if not capped:
                self.shed_done = False
            elif now - self.calm_since >= RELEASE_S:
                out.append("release")
        return out


def log(*a):
    print(time.strftime("%F %T"), *a, flush=True)


def read(p: Path, default: str = "") -> str:
    try:
        return p.read_text()
    except OSError:
        return default


def load1() -> float:
    return float(read(Path("/proc/loadavg"), "0").split()[0])


def psi_some60() -> float:
    for line in read(Path("/proc/pressure/cpu")).splitlines():
        if line.startswith("some"):
            return float(dict(kv.split("=") for kv in line.split()[1:])["avg60"])
    return 0.0


def thermal() -> tuple[int, int]:
    """(package temp C, average core MHz); (0, 0) if unreadable."""
    temp = 0
    for h in Path("/sys/class/hwmon").glob("hwmon*"):
        if read(h / "name").strip() == "coretemp":
            for t in h.glob("temp*_input"):
                try:
                    temp = max(temp, int(read(t, "0")) // 1000)
                except ValueError:
                    pass
    mhz = [int(read(f, "0") or 0) // 1000 for f in Path("/sys/devices/system/cpu").glob("cpu*/cpufreq/scaling_cur_freq")]
    return temp, (sum(mhz) // len(mhz) if mhz else 0)


def shed_match(rel: str) -> str | None:
    name = describe(rel)[0]
    for s in SHED:
        if name == f"container {s}" or rel.endswith("/" + s):
            return s
    return None


def leaf_usage() -> dict[str, int]:
    """cgroup path (relative) -> usage_usec, for cgroups that directly hold processes."""
    out = {}
    for root, dirs, files in os.walk(CG):
        if "cgroup.procs" not in files or "cpu.stat" not in files:
            continue
        if root == str(CG) or not read(Path(root) / "cgroup.procs").strip():
            continue   # the root cgroup's cpu.stat is the whole machine
        for line in read(Path(root) / "cpu.stat").splitlines():
            if line.startswith("usage_usec"):
                out[os.path.relpath(root, CG)] = int(line.split()[1])
                break
    return out


_names: dict[str, str] = {}


def container_name(cid: str) -> str | None:
    """Name from docker's config (root-readable, no daemon call), else docker inspect, else None."""
    if cid not in _names:
        try:
            _names[cid] = json.loads(read(DOCKER_DIR / cid / "config.v2.json"))["Name"].lstrip("/")
        except (ValueError, KeyError):
            try:
                n = subprocess.run(["docker", "inspect", "-f", "{{.Name}}", cid], capture_output=True,
                                   text=True, timeout=20).stdout.strip().lstrip("/")
            except subprocess.SubprocessError:
                n = ""
            if not n:
                return None   # not cached: retry next time
            _names[cid] = n
    return _names[cid]


def describe(rel: str) -> tuple[str, bool]:
    """(friendly name, protected?)"""
    leaf = rel.rsplit("/", 1)[-1]
    if leaf.startswith("docker-") and leaf.endswith(".scope"):
        name = container_name(leaf[7:-6])
        if name is None:   # unknown = never cap (might be HA)
            return f"container {leaf[7:19]}", True
        return f"container {name}", name in PROTECTED
    if rel.startswith("system.slice") or rel == "init.scope" or "overload-guard" in rel:
        return rel, True
    return rel, False


def snapshot(rates: list[tuple[float, str]], why: str) -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / time.strftime("%Y%m%d-%H%M%S.txt")
    temp, mhz = thermal()
    lines = [f"{time.strftime('%F %T')} {why}", f"cpu package {temp}C, avg clock {mhz} MHz", f"loadavg {read(Path('/proc/loadavg')).strip()}",
             "cpu pressure: " + read(Path("/proc/pressure/cpu")).replace("\n", " | "),
             "", "== top cgroups (cores used over last sample)"]
    lines += [f"{c:6.2f}  {describe(r)[0]}" + ("  [protected]" if describe(r)[1] else "") for c, r in rates[:25]]
    try:
        ps = subprocess.run(["ps", "-eLo", "pid,tid,pcpu,stat,etime,comm,args", "--sort=-pcpu"],
                            capture_output=True, text=True, timeout=60).stdout.splitlines()
        lines += ["", "== top threads"] + [l[:220] for l in ps[:60]]
        procs = subprocess.run(["ps", "-eo", "comm", "--no-headers"], capture_output=True, text=True,
                               timeout=60).stdout.split()
        counts: dict[str, int] = {}
        for c in procs:
            counts[c] = counts.get(c, 0) + 1
        lines += ["", "== process counts by name"] + [f"{n:5d} {c}" for c, n in
                                                       sorted(counts.items(), key=lambda x: -x[1])[:25]]
    except (subprocess.SubprocessError, OSError) as exc:
        lines.append(f"ps failed: {exc}")
    path.write_text("\n".join(lines) + "\n")
    return path


def pushover(title: str, msg: str) -> None:
    env = {}
    for line in read(PUSHOVER_ENV).splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    if not env.get("PUSHOVER_API"):
        log("pushover: no creds")
        return
    args = ["curl", "-sS", "-m", "20", "--form-string", f"token={env['PUSHOVER_API']}",
            "--form-string", f"user={env['PUSHOVER_USER']}", "--form-string", f"title={title}",
            "--form-string", f"message={msg[:1000]}"]
    if env.get("PUSHOVER_DEVICE"):
        args += ["--form-string", f"device={env['PUSHOVER_DEVICE']}"]
    url = "https://api.pushover.net/1/messages.json"
    for attempt in ("normal", "fallback-dns"):
        extra = []
        if attempt == "fallback-dns":   # local AdGuard is often the thing starved
            # DNS-over-HTTPS: the UDM redirects plain port-53 queries back to AdGuard
            extra = ["--doh-url", "https://1.1.1.1/dns-query"]
        r = subprocess.run(args + extra + [url], capture_output=True, text=True)
        if r.returncode == 0 and '"status":1' in r.stdout:
            return
        log(f"pushover {attempt} failed: {r.stderr.strip() or r.stdout.strip()}")


def load_state() -> dict:
    try:
        return json.loads(read(STATE)) or {}
    except ValueError:
        return {}


def save_state(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, indent=1))


def cap(rel: str, st: dict, cores: float = THROTTLE_CORES) -> bool:
    f = CG / rel / "cpu.max"
    before = read(f).strip() or "max 100000"
    try:
        f.write_text(f"{max(1000, int(cores * 100000))} 100000")
    except OSError as exc:
        log(f"cap {rel} failed: {exc}")
        return False
    st.setdefault("caps", {})[rel] = {"before": before, "at": time.time(), "name": describe(rel)[0],
                                     "shed": cores == SHED_CORES}
    return True


def release_all(st: dict, why: str) -> list[str]:
    names = []
    for rel, info in list(st.get("caps", {}).items()):
        try:
            (CG / rel / "cpu.max").write_text(info.get("before", "max 100000"))
        except OSError:
            pass   # cgroup gone (container restarted) = nothing to undo
        names.append(info.get("name", rel))
        del st["caps"][rel]
    if names:
        log(f"released {names}: {why}")
    return names


def main() -> None:
    if "--status" in sys.argv:
        print(read(STATUS) or "{}")
        return
    st = load_state()
    if "--release" in sys.argv:
        print(release_all(st, "manual") or "no caps")
        save_state(st)
        return

    os.nice(0)
    prev, prev_t = leaf_usage(), time.monotonic()
    rules = Rules()
    alerted = False
    log(f"up: shed/cap if >={THERMAL_C}C or <{SLOW_MHZ}MHz busy, cap if load>{RUNAWAY_LOAD:g}; "
        f"alert only if load>{HOT_LOAD:g} or psi>{HOT_PSI:g} for {BUSY_ALERT_S}s; ncpu={NCPU}")
    while True:
        time.sleep(SAMPLE_S)
        now_t, now = time.monotonic(), time.time()
        cur = leaf_usage()
        dt = max(now_t - prev_t, 1e-3)
        rates = sorted(((cur[k] - prev.get(k, cur[k])) / 1e6 / dt, k) for k in cur)[::-1]
        prev, prev_t = cur, now_t
        l1, psi = load1(), psi_some60()
        temp, mhz = thermal()
        caps = st.setdefault("caps", {})
        todo = rules.step(now, l1, psi, temp, mhz, sum(c for c, _ in rates), bool(caps))
        state = f"load {l1:.0f}, cpu {temp}C at {mhz} MHz, pressure {psi:.0f}%"
        top = ", ".join(f"{describe(r)[0].rsplit('/', 1)[-1]} {c:.1f}" for c, r in rates[:4])

        if "shed" in todo:
            shed = []
            for rel in cur:
                m = shed_match(rel)
                if m and rel not in caps and cap(rel, st, SHED_CORES):
                    shed.append(m)
            save_state(st)
            if shed:
                msg = (f"{state}. Paused (capped to {SHED_CORES:g} core): "
                       f"{', '.join(shed)}. Auto-restored after 30 min calm.")
                log(msg)
                pushover("Beelink overheating - shed low-priority services", msg)

        if "cap" in todo:
            why = "overheating" if rules.thermal else "runaway load"
            target = next(((c, r) for c, r in rates
                           if c >= MIN_OFFENDER_CORES and r not in caps and not describe(r)[1]), None)
            snap = snapshot(rates, f"{why} load1={l1} psi60={psi}")
            n_caps = sum(not c.get("shed") for c in caps.values())
            if target and n_caps < MAX_CAPS and cap(target[1], st):
                save_state(st)
                msg = (f"{state}. Capped {describe(target[1])[0]} "
                       f"({target[0]:.1f} cores) to {THROTTLE_CORES:g} core. Top: {top}. Snapshot {snap}")
                log(msg)
                pushover(f"Beelink {why} - capped offender", msg)
            elif not alerted:
                msg = f"{state}. Nothing cappable. Top: {top}. Snapshot {snap}"
                log(msg)
                pushover(f"Beelink {why}", msg)
            alerted = True

        if "busy" in todo:
            snap = snapshot(rates, f"busy load1={l1} psi60={psi}")
            msg = f"{state}. Not overheating; nothing was slowed down. Top: {top}. Snapshot {snap}"
            log(msg)
            pushover(f"Beelink busy for {BUSY_ALERT_S // 60} min", msg)

        if "release" in todo:
            names = release_all(st, "calm 30 min")
            save_state(st)
            pushover("Beelink calm - caps lifted", f"Released: {', '.join(names)}. Load {l1:.1f}.")
        if rules.calm_since:
            alerted = False

        # hot_for_s launches the tank's Claude at 600 s: emergencies only, not a busy box
        STATUS.parent.mkdir(parents=True, exist_ok=True)
        STATUS.write_text(json.dumps({
            "ts": now, "load1": l1, "psi_some60": psi, "cpu_temp_c": temp, "cpu_mhz": mhz, "throttled": rules.thermal,
            "hot_for_s": int(now - rules.emerg_since) if rules.emerg_since else 0,
            "busy_for_s": int(now - rules.busy_since) if rules.busy_since else 0,
            "caps": st.get("caps", {}), "top": [[round(c, 2), describe(r)[0]] for c, r in rates[:8]],
        }))
        os.chmod(STATUS, 0o644)


if __name__ == "__main__":
    main()
