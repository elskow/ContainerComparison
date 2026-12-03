"""Group 1 - idle footprint: daemon memory, idle CPU, process tree, start-to-ready."""

from __future__ import annotations

import os
import time

from .. import engines
from ..common import TrialContext, run_cmd

IDLE_WAIT_S = int(os.environ.get("BENCH_IDLE_WAIT_S", "300"))
PIDSTAT_INTERVAL = int(os.environ.get("BENCH_PIDSTAT_INTERVAL_S", "60"))
PIDSTAT_COUNT = int(os.environ.get("BENCH_PIDSTAT_COUNT", "5"))


def _pidstat(arm_pids: list[int]) -> str:
    if not arm_pids:
        return ""
    pids = ",".join(map(str, arm_pids))
    r = run_cmd(
        ["pidstat", "-u", "-p", pids, str(PIDSTAT_INTERVAL), str(PIDSTAT_COUNT)]
    )
    return r.stdout


def run(ctx: TrialContext) -> None:
    arm = ctx.arm
    procs = engines.engine_processes(arm)
    rss_total_kb = sum(p["rss_kb"] for p in procs)
    ctx.log("g1", "idle", "-", "daemon_rss_sum", "KB", rss_total_kb)
    for p in procs:
        ctx.log("g1", "idle", "-", "daemon_rss", "KB", p["rss_kb"])
    ctx.save_proof(
        "processes",
        "\n".join(f"{p['pid']}\t{p['rss_kb']}\t{p['comm']}" for p in procs) or "none",
    )

    slice_path = engines.cgroup_slice(arm)
    if slice_path and slice_path.exists():
        for metric, fname in (
            ("slice_mem_current", "memory.current"),
            ("slice_mem_peak", "memory.peak"),
        ):
            f = slice_path / fname
            if f.exists():
                ctx.log("g1", "idle", "-", metric, "bytes", f.read_text().strip())

    pids = [p["pid"] for p in procs]
    if pids:
        time.sleep(IDLE_WAIT_S)
        out = _pidstat(pids)
        if out:
            ctx.save_proof("pidstat", out)
            for line in out.splitlines():
                parts = line.split()

                if len(parts) >= 9 and parts[0].isdigit():
                    try:
                        cpu_pct = float(parts[-2])
                    except ValueError:
                        continue
                    ctx.log("g1", "idle-cpu", parts[0], "cpu_pct", "%", cpu_pct)

    ctx.save_proof("ps-tree", engines.ps_tree())

    if arm.engine == "native":
        return

    t0 = time.monotonic_ns()
    name = f"bench-g1-start-{ctx.trial}"
    engines.ensure_image(arm, engines.SLEEP_IMAGE)
    engines.run_detached(arm, name, engines.SLEEP_IMAGE)
    t1 = time.monotonic_ns()
    ctx.log("g1", "start-to-ready", "-", "latency_ms", "ms", (t1 - t0) / 1e6)

    engines.rm(arm, name, force=True)
