"""CLI driver: interleaved campaign runner.

One trial = g1..g5 for every arm, arm order shuffled per trial (native first).
Usage:
    uv run python -m bench.cli bench --group all --trials 5
    uv run python -m bench.cli bench --group g2 --trials 5 --modes docker:rootful,podman:rootless
    uv run python -m bench.cli env-report
"""
from __future__ import annotations

import shutil

import argparse
import json
import random
import sys
from pathlib import Path

from . import engines
from .common import (ENV_DIR, Arm, CsvWriter, NATIVE_ARM, TrialContext, engine_available,
                     shuffle_arms)
from .groups import g1_idle, g2_lifecycle, g3_images, g4_workload, g5_concurrency, g6_apps

GROUPS = {
    "g1": g1_idle,
    "g2": g2_lifecycle,
    "g3": g3_images,
    "g4": g4_workload,
    "g5": g5_concurrency,
    "g6": g6_apps,
}


def parse_modes(spec: str) -> list[Arm]:
    """'docker:rootful,podman:rootful,podman:rootless' -> [Arm, ...]"""
    arms = []
    for part in spec.split(","):
        engine, _, mode = part.strip().partition(":")
        arms.append(Arm(engine.strip(), mode.strip() or "-"))
    return arms


def run_trial(trial: int, arm: Arm, writer: CsvWriter, rng: random.Random, groups: list[str]) -> None:
    if not engine_available(arm):
        print(f"[skip] {arm.tag}: binary not found", flush=True)
        return
    ctx = TrialContext(trial=trial, arm=arm, writer=writer, rng=rng)
    print(f"=== trial {trial} | {arm.tag} ===", flush=True)
    try:
        for g in groups:
            print(f"  -> {g}", flush=True)
            GROUPS[g].run(ctx)
    except Exception as exc:  # keep the campaign alive; the row gap marks the hole
        import traceback
        print(f"[error] trial {trial} {arm.tag}: {exc!r}", flush=True)
        traceback.print_exc()
    finally:
        engines.cleanup_all(arm)


def cmd_bench(args: argparse.Namespace) -> int:
    arms = parse_modes(args.modes)
    if "native" not in {a.engine for a in arms}:
        arms = [NATIVE_ARM] + arms
    groups = list(GROUPS) if args.group == "all" else [args.group]
    writer = CsvWriter()
    rng = random.Random(args.seed)
    try:
        for trial in range(1, args.trials + 1):
            for arm in shuffle_arms(arms, rng):
                run_trial(trial, arm, writer, rng, groups)
            print(f"--- trial {trial}/{args.trials} complete ---", flush=True)
    finally:
        writer.close()
    print(f"results: {writer.path}", flush=True)
    return 0


def cmd_env_report(args: argparse.Namespace) -> int:
    ENV_DIR.mkdir(parents=True, exist_ok=True)
    for src, name in ((Path("/proc/cpuinfo"), "cpuinfo.txt"),
                      (Path("/proc/meminfo"), "meminfo.txt")):
        if src.exists():
            (ENV_DIR / name).write_text(src.read_text())
    for probe, fname in ((["lscpu"], "lscpu.txt"),
                         (["lsblk", "-d", "-o", "NAME,ROTA,SIZE,TYPE"], "lsblk.txt")):
        if shutil.which(probe[0]):
            (ENV_DIR / fname).write_text(engines.run_cmd(probe).stdout)
    print(f"environment manifest written to {ENV_DIR}/", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="container-bench")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("bench")
    b.add_argument("--group", choices=list(GROUPS) + ["all"], default="all")
    b.add_argument("--trials", type=int, default=5)
    b.add_argument("--modes", default="docker:rootful,podman:rootful,podman:rootless")
    b.add_argument("--seed", type=int, default=42)
    b.set_defaults(fn=cmd_bench)

    e = sub.add_parser("env-report")
    e.set_defaults(fn=cmd_env_report)

    args = ap.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
