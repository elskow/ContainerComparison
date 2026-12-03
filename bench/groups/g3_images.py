"""Group 3 - image operations: pull (cold cache), build (cold + incremental), disk usage."""

from __future__ import annotations

import os

import re
from pathlib import Path

from .. import engines
from ..common import TrialContext, clear_engine_caches, now_ns, run_cmd

EXAMPLE = Path(__file__).resolve().parents[2] / "example"
PULL_IMAGE = "nginx:1.27"
PULL_REPS = int(os.environ.get("BENCH_PULL_REPS", "10"))
BUILD_REPS = int(os.environ.get("BENCH_BUILD_REPS", "5"))


def _time_subprocess(cmd: list[str]) -> tuple[float, int | None, str]:
    """Wall time (ms) + max RSS (KB via /usr/bin/time -v) for stateful ops."""
    r = run_cmd(["/usr/bin/time", "-v"] + cmd)
    rss_kb = None
    rss_kb = None
    for line in (r.stderr or "").splitlines():
        m = re.search(r"Maximum resident set size \(kbytes\): (\d+)", line)
        if m:
            rss_kb = int(m.group(1))
    return r.returncode, rss_kb, (r.stdout + r.stderr)


def run(ctx: TrialContext) -> None:
    arm = ctx.arm
    if arm.engine == "native":
        return
    prefix = engines.argv_prefix(arm)

    # --- pull, cache cleared each rep ----------------------------------------------
    for rep in range(1, PULL_REPS + 1):
        clear_engine_caches(arm)
        t0 = now_ns()
        r = run_cmd(prefix + ["pull", PULL_IMAGE])
        t1 = now_ns()
        if r.returncode == 0:
            ctx.log("g3", "pull-cold", rep, "latency_ms", "ms", (t1 - t0) / 1e6)
        else:
            ctx.log("g3", "pull-cold", rep, "error", "-", r.stderr.strip()[:200])

    dockerfile = EXAMPLE / "Dockerfile.multistage"
    for rep in range(1, BUILD_REPS + 1):
        clear_engine_caches(arm)
        t0 = now_ns()
        rc, rss_kb, _ = _time_subprocess(
            prefix
            + ["build", "-f", str(dockerfile), "-t", f"bench-multistage:{arm.tag}",
               str(EXAMPLE)]
        )
        t1 = now_ns()
        if rc == 0:
            ctx.log("g3", "build-cold", rep, "latency_ms", "ms", (t1 - t0) / 1e6)
            if rss_kb is not None:
                ctx.log("g3", "build-cold", rep, "max_rss", "KB", rss_kb)

        # incremental: rewrite one RUN line, rebuild with cache
        patched = EXAMPLE / "Dockerfile.multistage.patched"
        patched.write_text(
            dockerfile.read_text().replace(
                "ARG INCREMENTAL=0", f"ARG INCREMENTAL={rep}"
            )
        )
        t2 = now_ns()
        rc, _, _ = _time_subprocess(
            prefix
            + ["build", "-f", str(patched), "-t", f"bench-multistage:{arm.tag}",
               str(EXAMPLE)]
        )
        t3 = now_ns()
        if rc == 0:
            ctx.log("g3", "build-incremental", rep, "latency_ms", "ms", (t3 - t2) / 1e6)
        patched.unlink(missing_ok=True)

    # --- disk usage for identical image set ------------------------------------------
    r = run_cmd(prefix + ["system", "df"])
    if r.returncode == 0:
        ctx.save_proof("system-df", r.stdout)
