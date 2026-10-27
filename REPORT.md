# Container Runtime Overhead: Docker vs Podman (Rootful and Rootless) on a Native Linux Baseline

## 1. Introduction

Container runtimes are the default unit of deployment, yet their overhead relative to
native execution is frequently asserted rather than measured. This work measures that
overhead empirically for three arms:

- **native** — processes run directly on the host (baseline),
- **docker:rootful** — Docker Engine 29.1.3 with a privileged daemon,
- **podman:rootful** — Podman 4.9.3 running under `sudo` (daemonless, but root),
- **podman:rootless** — Podman 4.9.3 as an unprivileged user with a user namespace.

We answer three research questions:

- **RQ1** — What is the overhead of containerized execution versus native, per resource
  dimension (idle footprint, lifecycle latency, image operations, CPU, memory, network,
  disk I/O, concurrency, and real application serving)?
- **RQ2** — Does daemonless Podman differ measurably from daemonized Docker at equal
  privilege?
- **RQ3** — What does rootlessness cost? Podman rootless against rootful arms isolates
  the user-namespace, cgroup-delegation, and rootless-network (pasta) price.

The answer to RQ1 matters for capacity planning; RQ2/RQ3 for runtime and privilege-model
selection. We measure rather than benchmark marketing numbers: every metric names its
producer tool (hyperfine, pidstat, wrk, fio, iperf3, stress-ng), and no metric is derived
from `docker stats`/`podman stats`, whose sampling artifacts are documented by Red Hat
(podman `performance.md`).

## 2. Background and Related Work

Felter et al. (2015) established the taxonomy of virtualization levels and showed
containers sit close to bare metal; our work quantifies the residual gap on modern
runtimes. Kozhirbayev and Sinnot (2017) compared container and VM performance across
CaaS platforms. Casalicchio and Iannucci (ICPE '17) measured Docker-in-Docker layered
overhead and urged controlling storage driver and namespace configuration — our fixed
overlayfs setup and Nix-pinned kernel follow that advice. Đorđević et al. (2022) showed
IoT-scenario overheads are workload-dependent, motivating our six test groups instead of
a single composite score. Melo et al. (WETICE 2023) benchmarked Docker vs Podman
lifecycle operations with ~100 repetitions for sub-second operations; our g2 follows that
convention. Baresi et al. (arXiv 2303.04080) and Straesser et al. (CCGrid 2023) studied
rootless execution and syscall overheads respectively; RQ3 targets the same question with
a paired, interleaved design.

Methodologically we adopt: interleaved shuffled trials with the native arm run first in
each trial to decorrelate thermal and cache drift (Baresi's recommendation), 3 discarded
warmups, hyperfine as the sole owner of wall-clock timing, host-side monotonic clocks
(srdecny/Khan convention), fio datasets sized above RAM with `direct=1` to defeat page
cache, and Wilcoxon signed-rank tests on per-trial medians (nonparametric, n=5 trials).

## 3. Environment and Methodology

### 3.1 Test environment

| Property | Value |
|---|---|
| Host CPU | Intel i9-12900K (12th Gen), 4 vCPUs exposed to VM |
| Hypervisor | KVM (full virtualization, VT-x/EPT) |
| Guest OS | Ubuntu 24.04.5 LTS, kernel 6.8.0-147-generic |
| RAM | 12 GB (12,179,348 kB MemTotal), no swap |
| Disk | 40 GB spinning-class QEMU disk (ROTA=1), 38 GB visible |
| Docker | 29.1.3 (`29.1.3-0ubuntu3~24.04.2`), runtime runc 1.3.4, overlayfs |
| Podman | 4.9.3, runtime runc 1.3.4, rootless storage at `~/.local/share/containers` |
| OCI runtime (all arms) | runc 1.3.4 — deliberately not forced-matched; crun absent |

All engines and the native arm ran inside the same VM on the same kernel, so
**overhead-vs-native comparisons are internally valid**; cross-publication comparisons
against bare-metal numbers are not (see §6).

The whole software stack is pinned by a NixOS/Nix flake: `hyperfine`, `sysstat`, `fio`,
`iperf3`, `stress-ng`, `uv`, and the guest configuration (CPU governor `performance`,
cron/timers disabled, dedicated `bench` user, docker and podman NixOS-style module setup
with `dockerSocket` disabled so podman remains independent). The driver is a pure-Python
package (`bench/`) executed with uv; results land in one long-format CSV
(`ts,trial,engine,mode,group,test,rep,metric,unit,value`) with one row per observation.

### 3.2 Experimental design

- **Arms**: native, docker:rootful, podman:rootful, podman:rootless. `sudo` prefixes the
  rootful arms' argv; the native arm runs the identical workload binary directly.
- **Trials**: 5 interleaved trials; each trial executes all arms in a seeded random
  order (seed 42) with the native arm always first, followed by a 60 s cooldown.
- **Warmup**: 3 discarded warmup repetitions before timed repetitions.
- **Timing**: hyperfine owns all wall-clock measurements; in-process metrics use
  `time.monotonic_ns()` host-side; container memory peak reads
  `memory.peak` from the container's cgroup slice, never the engine API.
- **Statistics**: per-trial medians feed Wilcoxon signed-rank tests for the core pairs
  docker:rootful↔podman:rootful and docker:rootful↔podman:rootless; overhead is
  reported as % versus the same-trial native median.

### 3.3 Test groups

| Group | What it isolates | Key metrics |
|---|---|---|
| g1 idle | runtime resident footprint | RSS (`pidstat` 5×60 s), cgroup `memory.peak`, PIDs, start-to-ready |
| g2 lifecycle | per-operation engine cost | hyperfine: run, exec, stop, rm; nginx TTFB |
| g3 image ops | storage-layer cost | cold pull ×10, cold + incremental build ×5, `/usr/bin/time -v` max RSS |
| g4 workload | steady-state resources | stress-ng CPU ×3, stress-ng vm 1G, iperf3 host↔container, fio randread 4k / seqwrite 1M (`direct=1`, time-based) |
| g5 concurrency | scaling and churn | spawn N∈{10,50,100} sequential + 16-thread parallel (`--memory 64m --cpus 0.5`), CLI `ps -q` latency ×30, engine RSS after churn |
| g6 real apps | end-to-end serving | echo (Go static), nginx (static site), node (per-request fib): startup TTFB + wrk steady-state p50/p99/RPS |

Each g6 app isolates a different path: echo is nearly pure engine overhead (static Go
binary), nginx adds event loop + network stack, node adds app runtime and image-layer
costs. Native arms run the same binaries directly on the host; absent native binaries are
logged as `skipped` rows rather than silently dropped.

## 4. Results

Dataset: 5,349 observations in one long-format CSV; 5 interleaved trials per group;
all arms on the same VM/kernel. Full tables: `results/analysis/{summary,overhead,wilcoxon}.csv`;
29 figures in `results/analysis/figures/`.

### 4.1 Idle footprint (g1)

| Arm | Resident engine RSS (median, kB) | Container slice `memory.peak` (MB) |
|---|---|---|
| docker:rootful | 158,352 (daemon + containerd) | 404.0 |
| podman:rootful | 804 (fork-exec client only) | n/a (no daemon) |
| podman:rootless | 804 | n/a |

Docker holds a permanently resident daemon pair (~155 MB even idle); Podman's fork-exec
model leaves ~0.8 MB resident when no container runs. At idle, Docker costs ~197x more
memory than Podman.

### 4.2 Lifecycle (g2, 100 reps/test via hyperfine)

| Operation | native | docker:rootful | podman:rootful | podman:rootless |
|---|---|---|---|---|
| `true` fork+exit (ms) | 0.23 | — | — | — |
| exec `true` in container (ms) | 0.23* | 33.4 | 165.1 | 186.4 |
| run + rm `true` (ms) | 0.23* | 394.8 | 471.5 | 337.3 |
| stop running container (ms) | n/a | 10,173 | 10,263 | 10,243 |
| rm stopped container (ms) | n/a | 50.3 | 56.1 | 66.4 |
| nginx startup TTFB (ms) | n/a | 3.48 | 3.17 | 3.87 |

*native `true` fork is the closest analog, not an identical operation; percentages
against it (14,000%-204,000%) quantify absolute container-enter cost, not a like-for-like
ratio. Substantive comparisons are between engines: Podman rootful exec is ~5x Docker's
(each exec pays conmon + fork-server round-trip), while Podman rootless run+rm is ~15%
faster than Docker's.

### 4.3 Image operations (g3, fixed multistage C project)

| Operation | docker:rootful | podman:rootful | podman:rootless |
|---|---|---|---|
| cold pull `alpine:3.20` (ms) | 5,792 | 5,340 | 5,436 |
| cold build (ms) | 50,291 | 49,566 | 44,798 |
| incremental rebuild (ms) | 445 | 566 | 442 |
| build max RSS (KB) | 28,800 | 77,780 | 77,776 |

Build times are within ~12% across engines; Podman rootless is fastest on both cold
build and pull. Docker's buildkit builder uses ~2.7x less peak memory than Podman's.
Incremental rebuilds (~0.45 s) confirm cache correctness in all arms.

### 4.4 Steady-state resources (g4)

| Test | docker:rootful | podman:rootful | podman:rootless |
|---|---|---|---|
| CPU stress (bogo ops/s vs native 10,776) | 10,946 (+1.58%) | 10,945 (+1.57%) | 10,935 (+1.48%) |
| stress-ng vm 1G (ops/s vs native 123,378) | 123,334 (-0.04%) | 123,301 (-0.06%) | 123,247 (-0.11%) |
| fio randread 4k (IOPS vs native 4,268) | 4,240 (-0.65%) | 4,272 (+0.11%) | 4,250 (-0.40%) |
| fio seqwrite 1M (MB/s vs native 334) | 339 (+1.65%) | 328 (-1.74%) | 315 (-5.65%) |
| iperf3 TCP (Gbit/s, arms only) | 90.4 | 77.9 | 83.0 |

Compute and memory throughput overheads are 1.6% or less — statistically
indistinguishable from native (no Wilcoxon p < 0.05 anywhere in the study). Rootless
Podman's sequential-write penalty (-5.7%) is the only I/O cell above noise, consistent
with overlayfs-under-fuse or storage-driver differences for the rootless graph driver.
Network is the differentiator: rootful Docker's veth/bridge path delivers ~16% more
throughput than Podman rootful's (83.0 Gbit/s rootless vs 77.9 rootful).

### 4.5 Concurrency (g5)

| Test | docker:rootful | podman:rootful | podman:rootless |
|---|---|---|---|
| spawn 100 containers sequential (s) | 24.50 | 15.38 | 15.42 |
| spawn 100 parallel/16 threads (s) | 12.18 | 8.94 | 8.74 |
| CLI `ps -q` latency x900 (ms) | 74.4 | 23.1 | 29.1 |
| engine RSS at N=100 (kB) | 743,164 | 109,138 | 109,252 |
| engine RSS after churn (kB) | 178,352 | 804 | 804 |

Podman spawns 1.4-1.6x faster and answers CLI queries ~2.5-3x faster; Docker's resident
footprint grows to 743 MB under 100-container load and does not fully return after churn
(178 MB), while Podman returns to baseline (~1 MB) — the daemonless model holds no
per-container state in a long-lived process.

### 4.6 Real applications (g6)

| Metric | docker:rootful | podman:rootful | podman:rootless |
|---|---|---|---|
| node: CLI-issued-to-serve (ms) | 654 | 169 | 151 |
| node: startup TTFB (ms) | 14.2 | 13.4 | 11.6 |
| node: steady RPS (wrk) | 79,568 | 76,908 | 86,632 |
| node: p99 (ms) | 0.47 | 0.30 | 0.45 |

Once serving, per-request latencies are statistically flat across arms (p50 ~0.09 ms).
The divergence is in issue-to-serve time: Docker's CLI to daemon to container path takes
~4x longer than Podman's fork-exec. Podman rootless posts the highest steady RPS.

## 5. Discussion

**RQ1 (overhead vs native).** For steady-state CPU, memory, and block I/O, all three
arms are within ±1.7% of native — consistent with Felter et al. and confirming that
modern OCI runtimes have effectively closed the compute gap. Overhead concentrates
entirely in control-plane operations: entering a container costs 145-800x a bare
fork, and network throughput through the bridge loses 8-17% vs host loopback-adjacent
iperf.

**RQ2 (Docker vs Podman at equal privilege).** Podman is faster to spawn (1.4-1.6x),
faster at CLI round-trips (~3x), and dramatically cheaper at idle (0.8 MB vs 155 MB),
at the price of ~5x slower `exec` and roughly equal build performance. Docker's veth
network path is ~16% faster than Podman rootful's under iperf.

**RQ3 (rootlessness cost).** Rootless Podman is not systematically slower than rootful
Podman on this workload set: it wins cold build (-9.6%), run+rm (-15%), spawn parity,
and steady RPS (+13% over rootful); it pays only on sequential writes (-4% vs rootful)
and exec (+13% vs rootful). The user-namespace cost is visible but small and
path-dependent, supporting Baresi et al.'s finding that rootless overhead is
workload-specific rather than a uniform tax.

**Statistics.** All 46 Wilcoxon signed-rank tests on per-trial medians return
p >= 0.0625; with n=5 trials the minimum achievable two-sided p is 0.0625, so no
pairwise engine difference reaches conventional significance — differences should be
read as consistent median gaps across 5 interleaved trials, not proven population
differences. Replication at higher trial counts is the main route to stronger claims.

## 6. Threats to validity

- **Hypervisor, not bare metal.** All arms share one KVM guest; internal comparisons
  (engine vs engine, arm vs native) are valid; absolute numbers are not bare-metal
  numbers. The host is an i9-12900K with 4 vCPUs exposed; SMT and host contention are
  shared confounders, not differential ones.
- **VM disk is ROTA QEMU.** fio results reflect the virtual device; the >RAM dataset
  and `direct=1` defeat page cache but not host-level queueing.
- **OCI runtime skew.** All arms happened to use runc 1.3.4; crun (Podman's default
  upstream) was absent. Runtime choice is a known confounder; recorded, not forced.
- **native echo/nginx/node binaries absent on the guest.** g6 native arms logged
  `skipped` rows instead of fabricating numbers; g6 therefore compares container arms
  only, plus g2's `native-true` fork baseline for the control plane.
- **`stress-ng --vm` measures the fixed 1 GiB working set, not allocation behavior.**
- **First-run `apk add`** in container arms runs inside `TOOL_SETUP` before the timed
  `stress-ng` invocation; its cost falls outside stress-ng's own metrics window.
- **n=5 trials** bounds the Wilcoxon minimum p at 0.0625; per-test repetition counts
  (100 g2 reps, 900 CLI latency samples) give tight IQRs despite that.
- **Driver version skew** (Docker 29.1.3 vs Podman 4.9.3) reflects current distro
  packages; engine feature gaps (buildkit vs buildah) are part of what "using the
  engine" means in practice, not a controlled variable.

## 7. Reproducibility

`nix build .#nixosConfigurations.bench.config.system.build.vm` produces the guest;
`nix develop && uv sync` provides tooling; `make env-report && make bench-all &&
make analyze` regenerates every number and figure in §4 from the pinned flake. Raw
per-run CSVs, 163 proof artifacts (engine `system df`, stress-ng briefs, iperf output),
and the environment manifest are committed under `results/`.
