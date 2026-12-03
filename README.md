# Reproducible Docker vs Podman benchmark harness

Measures engine overhead of Docker vs Podman (rootful + rootless) against a
native baseline on **native Linux only**. macOS/WSL2 hosts are invalid for the
primary campaign (both engines run in a VM there — you would measure the VM).

## Layout

- `bench/common.py` — config, CSV writer (long format), cache-clear, cooldown
- `bench/engines.py` — engine adapters (docker / podman rootful / podman rootless)
- `bench/cli.py` — interleave driver: one trial = every group × every engine mode
- `bench/groups/g1..g5` — idle footprint, lifecycle latency, image ops, workload, concurrency
- `bench/analyze.py` — medians, IQR, p95, Wilcoxon signed-rank, overhead vs native
- `example/` — Dockerfiles, fio jobfiles (identical inputs for both engines)
- `machine/configuration.nix` — NixOS benchmark host: governor, services, engines pinned
- `flake.nix` — pins nixpkgs for the VM image; Python env is managed by uv

## Data model

One long-format CSV row = one observation:

```
ts, trial, engine, mode, group, test, rep, metric, unit, value
```

`engine == "native"` is the baseline arm; analysis normalizes
`overhead% = (containerized − native) / native` against it.

## Run (on the benchmark VM)

```bash
# provision once (VM image; governor/services/engines pinned declaratively)
nix build .#nixosConfigurations.bench.config.system.build.vm

# per campaign — uv manages the Python environment
uv sync
make env-report        # environment manifest -> results/env/ (commit this)
make bench-all         # trials x {g1..g5} x {docker, podman rootful, podman rootless}
make analyze           # tables + figures from raw CSV
```

Raw hyperfine JSON and fio JSON are kept under `results/raw/` so per-run times
survive any later schema change.

## Short demo (showing the procedure in minutes)

A demo run uses the same code path and the same measurement tools; only
durations and repetition counts shrink. It is for showing how the campaign
works, not for reporting numbers.

```bash
make demo-quick     # g2 lifecycle only, about 1-2 min per arm
make demo           # all groups, 1 trial, about 5 min per arm (~20 min for four arms)
```

Equivalent direct calls, plus the knobs the demo profile sets (all are
environment variables read at import time, so they can be overridden
individually for any run):

```bash
uv run python -m bench.cli demo --group all --trials 1
```

Tunable knobs, all read at import time:

```bash
BENCH_COOLDOWN_S=2          # idle wait between arms (default 60)
BENCH_LIFECYCLE_RUNS=3      # hyperfine runs per lifecycle op (default 20)
BENCH_IDLE_WAIT_S=10        # idle settle before pidstat (default 300)
BENCH_PIDSTAT_INTERVAL_S=2  # pidstat sampling interval (default 60)
BENCH_PULL_REPS=2           # cold pulls (default 10)
BENCH_BUILD_REPS=1          # cold builds (default 5)
BENCH_STRESS_SECONDS=5      # stress-ng window (default 30)
BENCH_FIO_RUNTIME_S=5       # fio window (default 30)
BENCH_FIO_SIZE_MB=512       # fio dataset (default 8192, must exceed RAM)
BENCH_SPAWN_SIZES=5,10      # concurrency counts (default 10,50,100)
BENCH_CLI_LATENCY_REPS=5    # CLI round-trip samples (default 30)
BENCH_WRK_DURATION=1s       # steady-state load (default 5s)
```

The full campaign profile is what runs when none of these are set. Demo CSVs
are written to `results/demo/`, separate from campaign runs, so they never
enter the analysis.

## Method conventions implemented

- Interleaved trials (engine order shuffled per trial) to decorrelate drift
- 3 warmup runs discarded; per-run times recorded, not just summaries
- Cooldown between engine arms; cache cleared before pull/build cells
- Host-side monotonic timestamps; never trust container clocks
- fio datasets sized above RAM; direct I/O to bypass page cache
