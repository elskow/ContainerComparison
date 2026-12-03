"""Shared harness infrastructure: config, result logging, engine-arm orchestration.

Everything writes observations in long format CSV:
    ts, trial, engine, mode, group, test, rep, metric, unit, value
"""

from __future__ import annotations

import os

import csv
import json
import random
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

RESULTS_DIR = Path("results")
RAW_DIR = RESULTS_DIR / "raw"
ENV_DIR = RESULTS_DIR / "env"
PROOFS_DIR = RESULTS_DIR / "proofs"

CSV_FIELDS = [
    "ts",
    "trial",
    "engine",
    "mode",
    "group",
    "test",
    "rep",
    "metric",
    "unit",
    "value",
]

COOLDOWN_SECONDS = float(os.environ.get("BENCH_COOLDOWN_S", "60"))
WARMUP_RUNS = 3


@dataclass(frozen=True)
class Arm:
    """One engine configuration under test. `native` is the baseline arm."""

    engine: str  # "docker" | "podman" | "native"
    mode: str  # "rootful" | "rootless" | "-" for native

    @property
    def tag(self) -> str:
        return f"{self.engine}-{self.mode}"


NATIVE_ARM = Arm("native", "-")


@dataclass
class TrialContext:
    """State for one (trial, arm) measurement session."""

    trial: int
    arm: Arm
    writer: "CsvWriter"
    rng: random.Random
    scratch: Path = field(default_factory=lambda: RAW_DIR)
    _deadline_host: float = 0.0

    def log(
        self,
        group: str,
        test: str,
        rep: int | str,
        metric: str,
        unit: str,
        value: float | int | str,
    ) -> None:
        self.writer.log(self.trial, self.arm, group, test, rep, metric, unit, value)

    def raw_path(self, group: str, test: str, suffix: str) -> Path:
        p = self.scratch / f"{group}-{test}-{self.arm.tag}-trial{self.trial}{suffix}"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def cooldown(self) -> None:
        time.sleep(COOLDOWN_SECONDS)

    def save_proof(self, name: str, text: str) -> Path:
        """Non-numeric evidence snapshot (process trees, info dumps)."""
        p = PROOFS_DIR / f"trial{self.trial}-{self.arm.tag}-{name}.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p


class CsvWriter:
    """Appends observations to one campaign CSV; flushes every row."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = (
            path
            or RESULTS_DIR
            / f"run-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.csv"
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a", newline="")
        self._csv = csv.writer(self._fh)
        if self.path.stat().st_size == 0:
            self._csv.writerow(CSV_FIELDS)
            self._fh.flush()

    def log(
        self,
        trial: int,
        arm: Arm,
        group: str,
        test: str,
        rep: int | str,
        metric: str,
        unit: str,
        value: float | int | str,
    ) -> None:
        self._csv.writerow(
            [
                datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                trial,
                arm.engine,
                arm.mode,
                group,
                test,
                rep,
                metric,
                unit,
                value,
            ]
        )
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


def binary_available(name: str) -> bool:
    """True when the binary exists on PATH (missing binary is a skip, not a crash)."""
    return shutil.which(name) is not None


def run_cmd(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    """Run a command; never shell strings, always argv lists."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, **kw)
    except FileNotFoundError:
        return subprocess.CompletedProcess(cmd, 127, "", f"{cmd[0]}: command not found")


def now_ns() -> int:
    """Host-side monotonic-epoch nanoseconds (srdecny/Khan convention)."""
    return time.monotonic_ns()


def ns_to_ms(ns: int) -> float:
    return ns / 1e6


def clear_engine_caches(arm: Arm) -> None:
    """Best-effort cache clear before pull/build cells. Failures are non-fatal
    (engine may already be clean) but are surfaced via stderr."""
    cmds: dict[str, list[list[str]]] = {
        "docker": [
            ["docker", "system", "prune", "-af"],
            ["docker", "builder", "prune", "-af"],
        ],
        "podman": [["podman", "system", "prune", "-af"]],
    }
    if arm.engine == "native":
        return
    prefix = ["sudo"] if arm.mode == "rootful" else []
    for c in cmds.get(arm.engine, []):
        r = run_cmd(prefix + c)
        if r.returncode != 0:
            print(
                f"[warn] cache clear failed for {arm.tag}: {r.stderr.strip()}",
                flush=True,
            )


def hyperfine(
    cmds: list[str],
    runs: int,
    warmup: int = WARMUP_RUNS,
    export_json: Path | None = None,
) -> dict:
    """Delegate timing to hyperfine; returns parsed JSON (per-run times included)."""
    argv = [
        "hyperfine",
        "--warmup",
        str(warmup),
        "--runs",
        str(runs),
        "--style",
        "none",
        "--export-json",
        str(export_json or "/dev/null"),
    ] + cmds  # positional; hyperfine >=1.18 uses -c only for --cleanup
    r = run_cmd(argv)
    if r.returncode != 0:
        raise RuntimeError(f"hyperfine failed: {r.stderr.strip()}")
    if export_json and export_json.exists():
        return json.loads(export_json.read_text())
    return {}


def shuffle_arms(arms: list[Arm], rng: random.Random) -> list[Arm]:
    """Per-trial shuffled order; native baseline always measured first per trial
    (it warms nothing for either engine and defines the trial's host state)."""
    engine_arms = [a for a in arms if a.engine != "native"]
    rng.shuffle(engine_arms)
    return [NATIVE_ARM] + engine_arms


def engine_available(arm: Arm) -> bool:
    if arm.engine == "native":
        return True
    binary = {"docker": "docker", "podman": "podman"}[arm.engine]
    return shutil.which(binary) is not None
