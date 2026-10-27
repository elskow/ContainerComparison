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

## Method conventions implemented

- Interleaved trials (engine order shuffled per trial) to decorrelate drift
- 3 warmup runs discarded; per-run times recorded, not just summaries
- Cooldown between engine arms; cache cleared before pull/build cells
- Host-side monotonic timestamps; never trust container clocks
- fio datasets sized above RAM; direct I/O to bypass page cache
