"""Group 5 - concurrency / scaling: spawn N containers, CLI latency under load,
aggregate memory, idle-footprint re-check after churn."""

from __future__ import annotations

import os

from concurrent.futures import ThreadPoolExecutor

from .. import engines
from ..common import TrialContext, now_ns, run_cmd

CONTAINER_MEM_LIMIT = "64m"
CONTAINER_CPUS = "0.5"
SPAWN_SIZES = tuple(int(x) for x in os.environ.get("BENCH_SPAWN_SIZES", "10,50,100").split(","))
CLI_LATENCY_REPS = int(os.environ.get("BENCH_CLI_LATENCY_REPS", "30"))
PARALLEL_WORKERS = 16


def _spawn(
    prefix: list[str], n: int, base: str, parallel: bool
) -> tuple[float, list[str]]:
    """Spawn n limited sleeping containers; returns total seconds + names."""

    def one(i: int) -> str | None:
        name = f"{base}-{i}"
        r = run_cmd(
            prefix
            + [
                "run",
                "-d",
                "--name",
                name,
                "--memory",
                CONTAINER_MEM_LIMIT,
                "--cpus",
                CONTAINER_CPUS,
                engines.SLEEP_IMAGE,
            ]
            + engines.SLEEP_CMD
        )
        return name if r.returncode == 0 else None

    t0 = now_ns()
    if parallel:
        with ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as pool:
            names = [nm for nm in pool.map(one, range(n)) if nm]
    else:
        names = [nm for nm in map(one, range(n)) if nm]
    t1 = now_ns()
    return (t1 - t0) / 1e9, names


def _cli_latency(ctx: TrialContext, prefix: list[str]) -> None:
    for rep in range(1, CLI_LATENCY_REPS + 1):
        t0 = now_ns()
        run_cmd(prefix + ["ps", "-q"])
        t1 = now_ns()
        ctx.log("g5", "cli-latency", rep, "latency_ms", "ms", (t1 - t0) / 1e6)


def _engine_rss(ctx: TrialContext, label: str, n: str | int) -> None:
    procs = engines.engine_processes(ctx.arm)
    if procs:
        ctx.log("g5", label, n, "rss_kb", "KB", sum(p["rss_kb"] for p in procs))


def run(ctx: TrialContext) -> None:
    arm = ctx.arm
    if arm.engine == "native":
        # Native fork baseline for concurrency lives in g2 (native-true);
        # a native sleep-farm would only reproduce g2's number at higher N.
        for n in SPAWN_SIZES:
            ctx.log("g5", "native-note", n, "note", "-", "baseline = g2 native-true")
        return

    prefix = engines.argv_prefix(arm)
    engines.ensure_image(arm, engines.SLEEP_IMAGE)
    base = f"bench-g5-{ctx.trial}"

    for n in SPAWN_SIZES:
        for kind in ("seq", "par"):
            total_s, names = _spawn(
                prefix, n, f"{base}-{kind}{n}", parallel=(kind == "par")
            )
            ctx.log(
                "g5", f"spawn-{kind}-{n}", ctx.trial, "total_s", "s", round(total_s, 3)
            )
            _engine_rss(ctx, "engine-rss-at-n", n)
            _cli_latency(ctx, prefix)
            for nm in names:
                engines.rm(arm, nm, force=True)

    # idle-footprint re-check after churn (leak/retention)
    _engine_rss(ctx, "engine-rss-after-churn", "-")
    ctx.save_proof("ps-tree-after-churn", engines.ps_tree())
