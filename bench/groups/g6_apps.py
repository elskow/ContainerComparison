"""Real-app workloads: echo server, nginx, dynamic app - startup + steady-state.

Three representative containers per arm:
  - echo:     hashicorp/http-echo (tiny static Go binary) - pure engine overhead
  - nginx:    nginx:1.27-alpine + mounted static site - event loop + network
  - node:     node:22-alpine computed-response app - app runtime init (dynamic)

Each measures:
  1. startup: issue -> first successful HTTP 200 (polling, monotonic clock)
  2. steady state: wrk 5s @ 8 connections, requests/sec + latency p99
Static assets and app code are shared identically across engines.
wrk runs on the host; container serves on a per-arm loopback port.
"""

from __future__ import annotations

import os

import time
from pathlib import Path

from .. import engines
from ..common import TrialContext, binary_available, now_ns, run_cmd

EXAMPLE = Path(__file__).resolve().parents[2] / "example"
START_BUDGET_S = 30
POLL_S = 0.005
WRK_DURATION = os.environ.get("BENCH_WRK_DURATION", "5s")
WRK_CONNECTIONS = "8"

# (label, image, [run extra], [container cmd], port)
APPS: list[tuple[str, str, list[str], list[str], int]] = [
    (
        "echo",
        "hashicorp/http-echo:1.0.0",
        [],
        ["-listen=:5678", "-text=hello-bench"],
        5678,
    ),
    ("nginx", "nginx:1.27-alpine", ["-v", "SITE:/usr/share/nginx/html:ro"], [], 5680),
    (
        "node",
        "node:22-alpine",
        ["-v", "SERVER:/srv/app:ro", "-w", "/srv/app"],
        ["node", "server.js"],
        5682,
    ),
]

# port each app listens on inside its container/image defaults
CONTAINER_PORT = {"echo": 5678, "nginx": 80, "node": 5682}


def _wait_http(url: str) -> float:
    """Poll until 200; returns elapsed ms or -1 on timeout."""
    t0 = now_ns()
    while (now_ns() - t0) < START_BUDGET_S * 1_000_000_000:
        r = run_cmd(["curl", "-sf", "-o", "/dev/null", url])
        if r.returncode == 0:
            return (now_ns() - t0) / 1e6
        time.sleep(POLL_S)
    return -1.0


def _to_ms(token: str) -> float:
    """wrk latency token ('123.45us', '1.20ms', '2.00s') to milliseconds."""
    token = token.strip()
    if token.endswith("us") or token.endswith("µs") or token.endswith("u"):
        # macOS wrk truncates the 's' in 'us'
        digits = token.rstrip("usµ")
        return float(digits) / 1000
    if token.endswith("ms"):
        return float(token[:-2])
    if token.endswith("s"):
        return float(token[:-1]) * 1000
    return float(token)


def _wrk(url: str) -> dict | None:
    r = run_cmd(
        ["wrk", f"-d{WRK_DURATION}", f"-c{WRK_CONNECTIONS}", "-t2", "--latency", url]
    )
    if r.returncode != 0:
        return None
    stats: dict = {}
    for line in r.stdout.splitlines():
        if "Requests/sec" in line:
            stats["rps"] = float(line.split(":")[1].strip())
        elif line.strip().startswith("99%"):
            stats["p99_ms"] = _to_ms(line.split()[1])
        elif line.strip().startswith("50%"):
            stats["p50_ms"] = _to_ms(line.split()[1])
    return stats or None


def run(ctx: TrialContext) -> None:
    arm = ctx.arm
    native = arm.engine == "native"
    prefix = [] if native else engines.argv_prefix(arm)

    for label, image, extra, cmd, port in APPS:
        url = f"http://127.0.0.1:{port}/"
        name = f"bench-app-{label}-{ctx.trial}"
        run_extra = [
            e.replace("SITE", str(EXAMPLE / "app-start" / "www")).replace(
                "SERVER", str(EXAMPLE / "app-start" / "node")
            )
            for e in extra
        ]
        if native:
            # Same app on the host, no container; absent binary = skipped baseline.
            if label == "echo":
                if not binary_available("http-echo"):
                    ctx.log(
                        "g6",
                        f"native-{label}",
                        ctx.trial,
                        "skipped",
                        "-",
                        "binary absent",
                    )
                    continue
                proc_cmd = ["http-echo", f"-listen=:{port}", "-text=hello-bench"]
            elif label == "nginx":
                if not binary_available("nginx"):
                    ctx.log(
                        "g6",
                        f"native-{label}",
                        ctx.trial,
                        "skipped",
                        "-",
                        "nginx absent",
                    )
                    continue
                # builtin conf, port via env is not supported by nginx; run on
                # the benchmark port through -g override
                proc_cmd = [
                    "nginx",
                    "-p",
                    str(EXAMPLE / "app-start"),
                    "-g",
                    f"daemon off; listen {port};",
                ]
            else:
                if not binary_available("node"):
                    ctx.log(
                        "g6",
                        f"native-{label}",
                        ctx.trial,
                        "skipped",
                        "-",
                        "node absent",
                    )
                    continue
                proc_cmd = ["node", str(EXAMPLE / "app-start" / "node" / "server.js")]
            import signal
            from subprocess import Popen

            proc = Popen(
                proc_cmd, env=dict(os.environ, PORT=str(port)), stdout=-3, stderr=-3
            )
            try:
                _measure(ctx, label, url)
            finally:
                proc.send_signal(signal.SIGTERM)
                proc.wait(timeout=10)
        else:
            engines.ensure_image(arm, image)
            run_cmd(prefix + ["rm", "-f", name])
            t0 = now_ns()
            r = run_cmd(
                prefix
                + ["run", "-d", "--name", name, "-p", f"{port}:{CONTAINER_PORT[label]}"]
                + run_extra
                + [image]
                + cmd
            )
            t1 = now_ns()
            if r.returncode != 0:
                ctx.log("g6", f"start-{label}", ctx.trial, "error", "-", r.stderr[:200])
                continue
            ctx.log(
                "g6", f"start-{label}", ctx.trial, "run_issue_ms", "ms", (t1 - t0) / 1e6
            )
            try:
                _measure(ctx, label, url)
            finally:
                engines.rm(arm, name, force=True)


def _measure(ctx: TrialContext, label: str, url: str) -> None:
    ms = _wait_http(url)
    ctx.log("g6", f"start-{label}", ctx.trial, "ttfb_ms", "ms", ms)
    if ms <= 0:
        return
    w = _wrk(url)
    if w:
        for k, v in w.items():
            ctx.log("g6", f"steady-{label}", ctx.trial, k, "mixed", v)
