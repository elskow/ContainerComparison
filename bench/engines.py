"""Engine adapters: the only place engine-specific invocations live.

An Arm (engine+mode) maps to concrete CLI behavior: container run, service
management, cgroup paths, network handles. Adding an engine = adding a method
branch here, nowhere else.
"""

from __future__ import annotations

import json
import subprocess
import shutil
from pathlib import Path

from .common import Arm, run_cmd

# Sleeping image used for exec/stop/concurrency work.
SLEEP_IMAGE = "alpine:3.20"
SLEEP_CMD = ["sleep", "3600"]


def argv_prefix(arm: Arm) -> list[str]:
    """Sudo wrapper for rootful engines."""
    if arm.engine == "native":
        return []
    prefix = []
    if arm.mode == "rootful":
        prefix = ["sudo"]
    return prefix + [arm.engine]


def ensure_image(arm: Arm, image: str) -> None:
    r = run_cmd(argv_prefix(arm) + ["pull", "-q", image])
    if r.returncode != 0:
        raise RuntimeError(f"{arm.tag}: pull {image} failed: {r.stderr.strip()}")


def run_detached(arm: Arm, name: str, image: str, extra: list[str] | None = None) -> str:
    """Start a detached container; returns container id."""
    run_cmd(argv_prefix(arm) + ["rm", "-f", name])
    cmd = argv_prefix(arm) + ["run", "-d", "--name", name] + (extra or []) + [image] + SLEEP_CMD
    r = run_cmd(cmd)
    if r.returncode != 0:
        raise RuntimeError(f"{arm.tag}: run {name} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def exec_in(arm: Arm, name: str, cmd: list[str]) -> subprocess.CompletedProcess:
    return run_cmd(argv_prefix(arm) + ["exec", name] + cmd)


def stop(arm: Arm, name: str) -> subprocess.CompletedProcess:
    return run_cmd(argv_prefix(arm) + ["stop", name])


def rm(arm: Arm, name: str, force: bool = False) -> subprocess.CompletedProcess:
    cmd = argv_prefix(arm) + ["rm"] + (["-f"] if force else []) + [name]
    return run_cmd(cmd)


def cleanup_all(arm: Arm) -> None:
    """Remove all containers created by this harness (name prefix bench-)."""
    if arm.engine == "native":
        return
    r = run_cmd(argv_prefix(arm) + ["ps", "-aq", "--filter", "name=bench-"])
    if r.returncode == 0:
        for cid in r.stdout.split():
            rm(arm, cid.strip(), force=True)


def cgroup_slice(arm: Arm) -> Path | None:
    """Systemd slice holding the engine's own processes (idle-footprint group).
    Docker: system.slice/docker.service; Podman rootful: its session scope;
    rootless: under user@<uid>.service. Returns None when not discoverable."""
    if arm.engine == "docker":
        return Path("/sys/fs/cgroup/system.slice/docker.service")
    if arm.engine == "podman" and arm.mode == "rootful":
        p = Path("/sys/fs/cgroup/system.slice")
        candidates = sorted(p.glob("podman-conmon*")) if p.exists() else []
        return candidates[0] if candidates else None
    return None  # rootless podman: resolved per-process in g1


def engine_processes(arm: Arm) -> list[dict]:
    """Engine-side process inventory (pid, rss_kb, cmd) for idle-footprint math."""
    if arm.engine == "native":
        return []
    names = ["dockerd", "containerd", "containerd-shim"] if arm.engine == "docker" \
        else ["podman", "conmon", "catatonit"]
    out: list[dict] = []
    r = run_cmd(["ps", "-eo", "pid=,rss=,comm="])
    for line in r.stdout.splitlines():
        parts = line.split(maxsplit=2)
        if len(parts) == 3 and parts[2].strip() in names:
            out.append({"pid": int(parts[0]), "rss_kb": int(parts[1]), "comm": parts[2].strip()})
    return out


def ps_tree() -> str:
    r = run_cmd(["ps", "--forest", "-eo", "pid,ppid,rss,comm,args"])
    return r.stdout


def inspect_labels(arm: Arm, name: str) -> dict:
    r = run_cmd(argv_prefix(arm) + ["inspect", name])
    if r.returncode != 0:
        return {}
    data = json.loads(r.stdout)
    return data[0] if data else {}


def container_memory_peak(arm: Arm, name: str) -> int | None:
    """memory.peak (bytes) of the container's cgroup v2, best-effort."""
    info = inspect_labels(arm, name)
    if not info:
        return None
    cid = info.get("Id", "")
    # Both engines run containers under /sys/fs/cgroup/.../ (systemd driver)
    # with the 64-hex id as the leaf name; find it.
    root = Path("/sys/fs/cgroup")
    matches = list(root.rglob(cid)) if cid else []
    for m in matches:
        peak = m / "memory.peak"
        if peak.exists():
            try:
                return int(peak.read_text().strip())
            except ValueError:
                continue
    return None


def native_stress_cpu(seconds: int, ncores: int) -> str:
    r = run_cmd(["stress-ng", "--cpu", str(ncores), "--timeout", f"{seconds}s", "--metrics-brief"])
    return r.stdout


def version_report() -> dict:
    out = {}
    binaries = ("docker", "podman", "containerd", "runc", "crun", "uname", "hyperfine",
                "fio", "iperf3", "stress-ng")
    for binary in binaries:
        if binary == "uname":
            out["kernel"] = run_cmd(["uname", "-a"]).stdout.strip()
            continue
        if shutil.which(binary) is None:
            out[binary] = "not installed"
            continue
        r = run_cmd([binary, "--version"])
        out[binary] = (r.stdout or r.stderr).strip().splitlines()[0] if (r.stdout or r.stderr) else "no output"
    for info_cmd in (["docker", "info"], ["podman", "info"]):
        if shutil.which(info_cmd[0]) is None:
            continue
        r = run_cmd(info_cmd)
        if r.returncode == 0:
            out["_".join(info_cmd)] = r.stdout
    return out
