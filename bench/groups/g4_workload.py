"""Group 4 - workload overhead: CPU / memory / network / disk I/O.

Every test runs on the native arm (baseline) and in containers; analyze.py
computes overhead% = (containerized - native) / native per (trial, test).

fio and stress-ng run INSIDE the container from the host's installed binaries
via engine exec/run, the container image (alpine) does not need to package
them; we mount the host toolchain instead is NOT portable, so each container
arm installs stress-ng/fio via apk (cached after first run of the campaign).
"""

from __future__ import annotations

import os

import json
import re
import shutil
import time
from pathlib import Path

from .. import engines
from ..common import TrialContext, run_cmd

EXAMPLE = Path(__file__).resolve().parents[2] / "example"
NCPUS = 4  # workload width; host keeps >=1 core for engine side
STRESS_SECONDS = int(os.environ.get("BENCH_STRESS_SECONDS", "30"))
FIO_RUNTIME_S = int(os.environ.get("BENCH_FIO_RUNTIME_S", "30"))
FIO_SIZE_MB = int(os.environ.get("BENCH_FIO_SIZE_MB", "8192"))
TOOL_SETUP = "apk add -q stress-ng fio iperf3 >/dev/null 2>&1"


def _bogo_ops(out: str) -> float | None:
    m = re.search(r"cpu\s+\d+\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+([\d.]+)\s", out)
    return float(m.group(1)) if m else None


def _run_stress(
    ctx: TrialContext, test: str, rep: int, prefix: list[str], pre: list[str] | None = None
) -> None:
    pre = pre or []
    cmd = (
        prefix
        + pre
        + [
            "stress-ng",
            "--cpu",
            str(NCPUS),
            "--timeout",
            f"{STRESS_SECONDS}s",
            "--metrics-brief",
        ]
    )
    r = run_cmd(cmd)
    ops = _bogo_ops(r.stdout)
    if ops is not None:
        ctx.log("g4", test, rep, "bogo_ops_per_s", "ops/s", ops)
    else:
        ctx.save_proof(f"g4-{test}-out", r.stdout + r.stderr)


def _parse_fio_json(ctx: TrialContext, test: str, rep: int, out: Path) -> None:
    if not out.exists():
        ctx.log("g4", test, rep, "error", "-", "no fio output")
        return
    data = json.loads(out.read_text())
    for job in data.get("jobs", []):
        for direction in ("read", "write"):
            bw = job[direction].get("bw_bytes")
            iops = job[direction].get("iops")
            if bw is not None:
                ctx.log("g4", f"{test}-{direction}", rep, "bw_bytes_per_s", "B/s", bw)
            if iops is not None:
                ctx.log("g4", f"{test}-{direction}", rep, "iops", "IOPS", iops)


def run(ctx: TrialContext) -> None:
    arm = ctx.arm
    native = arm.engine == "native"
    prefix = engines.argv_prefix(arm)
    setup = (
        [] if native else ["run", "--rm", "alpine:3.20", "sh", "-c", TOOL_SETUP + ";"]
    )

    # --- CPU ------------------------------------------------------------------------
    for rep in range(1, 4):
        if native:
            _run_stress(ctx, "cpu-stress", rep, [])
        else:
            full = prefix + ["run", "--rm", "alpine:3.20", "sh", "-c",
                             TOOL_SETUP + "; stress-ng --cpu " + str(NCPUS)
                             + " --timeout " + str(STRESS_SECONDS) + "s --metrics-brief"]
            r = run_cmd(full)
            ops = _bogo_ops(r.stdout)
            if ops is not None:
                ctx.log("g4", "cpu-stress", rep, "bogo_ops_per_s", "ops/s", ops)
            else:
                ctx.save_proof(f"g4-cpu-stress-{arm.tag}-r{rep}", r.stdout + r.stderr)

    # --- memory: fixed 1GiB working set ---------------------------------------------
    for rep in range(1, 4):
        if native:
            r = run_cmd(
                [
                    "stress-ng",
                    "--vm",
                    "1",
                    "--vm-bytes",
                    "1G",
                    "--timeout",
                    "10s",
                    "--metrics-brief",
                ]
            )
        else:
            r = run_cmd(
                prefix
                + [
                    "run",
                    "--rm",
                    "alpine:3.20",
                    "sh",
                    "-c",
                    TOOL_SETUP + "; stress-ng --vm 1 --vm-bytes 1G "
                    "--timeout 10s --metrics-brief",
                ]
            )
        ctx.save_proof(f"g4-mem-{'native' if native else arm.tag}-r{rep}", r.stdout)

    # --- network: iperf3, host client <-> container server, 10s TCP --------------------
    if not native:
        port = 5201 + (ctx.trial % 100)
        cid_name = f"bench-g4-net-{ctx.trial}"
        run_cmd(
            prefix
            + [
                "run",
                "-d",
                "--name",
                cid_name,
                "-p",
                f"{port}:5201",
                "alpine:3.20",
                "sh",
                "-c",
                f"{TOOL_SETUP}; exec iperf3 -s -1",
            ]
        )
        try:
            time.sleep(8.0)
            r = run_cmd(
                ["iperf3", "-c", "127.0.0.1", "-p", str(port), "-t", "10", "-J"]
            )
            if r.returncode == 0:
                data = json.loads(r.stdout)
                ctx.log(
                    "g4",
                    "net-tcp",
                    ctx.trial,
                    "bw_bits_per_s",
                    "bit/s",
                    data["end"]["sum_sent"].get("bits_per_second", 0),
                )
            else:
                ctx.log("g4", "net-tcp", ctx.trial, "error", "-", r.stderr[:200])
        finally:
            engines.rm(arm, cid_name, force=True)
    # --- disk I/O: fio randread/seqwrite, native and volume-mounted container ----------
    scratch = ctx.raw_path("g4", "fio-scratch", ".d").resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    jobs = [
        ("fio-randread", "--name=rr --rw=randread --bs=4k --direct=1"),
        ("fio-seqwrite", "--name=sw --rw=write --bs=1M --direct=1"),
    ]
    for test, jobargs in jobs:
        for rep in range(1, 4):
            out = ctx.raw_path("g4", test, ".json")
            if native:
                fio_args = [
                    f"--directory={scratch}",
                    f"--runtime={FIO_RUNTIME_S}",
                    f"--size={FIO_SIZE_MB}M",
                    "--time_based",
                    "--output-format=json",
                    f"--output={scratch / f'{test}-{rep}.json'}",
                ] + jobargs.split()
                r = run_cmd(["fio"] + fio_args)
                _parse_fio_json(ctx, test, rep, scratch / f"{test}-{rep}.json")
            else:
                fio_args = [
                    "--directory=/scratch",
                    f"--runtime={FIO_RUNTIME_S}",
                    f"--size={FIO_SIZE_MB}M",
                    "--time_based",
                    "--output-format=json",
                    f"--output=/scratch/{test}-{rep}.json",
                ] + jobargs.split()
                full = prefix + [
                    "run",
                    "--rm",
                    "-v",
                    f"{scratch}:/scratch",
                    "alpine:3.20",
                    "sh",
                    "-c",
                    TOOL_SETUP + "; fio " + " ".join(fio_args),
                ]
                r = run_cmd(full)
                if not (scratch / f"{test}-{rep}.json").exists():
                    ctx.log("g4", test, rep, "error", "-", f"rc={r.returncode} {r.stderr[:300]}")
                _parse_fio_json(ctx, test, rep, scratch / f"{test}-{rep}.json")
            shutil.rmtree(scratch)
            scratch.mkdir(parents=True, exist_ok=True)


def _native_out(scratch: Path, test: str, rep: int) -> Path:
    return scratch / f"{test}-{rep}.json"
