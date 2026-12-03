"""Group 2 - lifecycle latency via hyperfine: run/exec/stop/rm + real-app startup.

hyperfine owns the timing primitive (per-run times exported to JSON, kept raw);
this module translates its output into long-format rows.
"""

from __future__ import annotations

import os
import time

from .. import engines
from ..common import TrialContext, hyperfine, now_ns, run_cmd

LIFECYCLE_RUNS = int(os.environ.get("BENCH_LIFECYCLE_RUNS", "20"))
APP_START_RUNS = int(os.environ.get("BENCH_APP_START_RUNS", "20"))
APP_POLL_INTERVAL_S = 0.005


def _log_hyperfine(ctx: TrialContext, test: str, hf_json: dict) -> None:
    for result in hf_json.get("results", []):
        times_ms = [t * 1000 for t in result.get("times", [])]
        if not times_ms:  # fallback: summary statistics only
            times_ms = [result.get("mean", 0) * 1000]
        for i, ms in enumerate(times_ms, start=1):
            ctx.log("g2", test, i, "latency_ms", "ms", round(ms, 3))
        # percentiles computed by analyze.py from per-run values, never here


def run(ctx: TrialContext) -> None:
    arm = ctx.arm

    if arm.engine == "native":
        # Baseline: bare fork-exec of /bin/true, the denominator for lifecycle overhead.
        out = ctx.raw_path("g2", "run-true", ".json")
        hf = hyperfine(["/bin/true"], LIFECYCLE_RUNS, export_json=out)
        _log_hyperfine(ctx, "native-true", hf)
        return

    prefix = engines.argv_prefix(arm)

    # --- run --rm ---------------------------------------------------------------
    out = ctx.raw_path("g2", "run-rm", ".json")
    hf = hyperfine(
        [f"{' '.join(prefix)} run --rm {engines.SLEEP_IMAGE} true".strip()],
        LIFECYCLE_RUNS,
        export_json=out,
    )
    _log_hyperfine(ctx, "run-rm-true", hf)

    # --- exec into a running container --------------------------------------------
    name = f"bench-g2-exec-{ctx.trial}"
    engines.ensure_image(arm, engines.SLEEP_IMAGE)
    engines.run_detached(arm, name, engines.SLEEP_IMAGE)
    try:
        out = ctx.raw_path("g2", "exec", ".json")
        hf = hyperfine(
            [f"{' '.join(prefix)} exec {name} true".strip()],
            LIFECYCLE_RUNS,
            export_json=out,
        )
        _log_hyperfine(ctx, "exec-true", hf)
    finally:
        # --- stop / rm measured separately (outside hyperfine: stateful ops) -------
        for rep in range(1, LIFECYCLE_RUNS + 1):
            tmp = f"{name}-r{rep}"
            engines.run_detached(arm, tmp, engines.SLEEP_IMAGE)
            t0 = now_ns()
            engines.stop(arm, tmp)
            t1 = now_ns()
            ctx.log("g2", "stop", rep, "latency_ms", "ms", (t1 - t0) / 1e6)
            t2 = now_ns()
            engines.rm(arm, tmp)
            t3 = now_ns()
            ctx.log("g2", "rm", rep, "latency_ms", "ms", (t3 - t2) / 1e6)
        engines.rm(arm, name, force=True)

    # --- real app startup: nginx time-to-first-200 --------------------------------
    app = f"bench-g2-nginx-{ctx.trial}"
    engines.ensure_image(arm, "nginx:1.27-alpine")
    port = 18000 + ctx.trial % 1000
    engines.run_cmd(
        prefix + ["run", "-d", "--name", app, "-p", f"{port}:80", "nginx:1.27-alpine"]
    )
    try:
        for rep in range(1, APP_START_RUNS + 1):
            engines.rm(arm, app, force=True)
            engines.run_cmd(
                prefix
                + ["run", "-d", "--name", app, "-p", f"{port}:80", "nginx:1.27-alpine"]
            )
            t0 = now_ns()
            ok = False
            while (now_ns() - t0) < 30_000_000_000:  # 30s budget
                r = run_cmd(
                    ["curl", "-sf", "-o", "/dev/null", f"http://127.0.0.1:{port}/"]
                )
                if r.returncode == 0:
                    ok = True
                    break
                time.sleep(APP_POLL_INTERVAL_S)
            t1 = now_ns()
            ctx.log(
                "g2",
                "app-start-nginx",
                rep,
                "ttfb_ms",
                "ms",
                (t1 - t0) / 1e6 if ok else "timeout",
            )
    finally:
        engines.rm(arm, app, force=True)
