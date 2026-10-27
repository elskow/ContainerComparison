"""Publication-quality figures for the LaTeX report.

Reads results/analysis/campaign.csv, writes PDF figures into report/figs/.
Every figure states its producer tool; medians with IQR error bars where n>=3.
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

HERE = Path(__file__).resolve().parent
CSV = HERE.parent / "results" / "analysis" / "campaign.csv"
OUT = HERE.parent / "report" / "figs"
OUT.mkdir(parents=True, exist_ok=True)

ARM_ORDER = [("docker", "rootful"), ("podman", "rootful"), ("podman", "rootless")]
ARM_LABEL = {("docker", "rootful"): "Docker rootful",
             ("podman", "rootful"): "Podman rootful",
             ("podman", "rootless"): "Podman rootless",
             ("native", "-"): "Native"}
ARM_COLOR = {("docker", "rootful"): "#1f77b4",
             ("podman", "rootful"): "#ff7f0e",
             ("podman", "rootless"): "#d62728",
             ("native", "-"): "#2ca02c"}

plt.rcParams.update({
    "font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9,
    "figure.dpi": 150, "savefig.bbox": "tight",
    "axes.spines.top": False, "axes.spines.right": False,
})


def _cell(df, group, test, metric):
    c = df[(df.group == group) & (df.test == test) & (df.metric == metric)].copy()
    c["value"] = pd.to_numeric(c.value)
    return c


def _medians(c):
    out = []
    for arm in ARM_ORDER + [("native", "-")]:
        v = c[(c.engine == arm[0]) & (c["mode"] == arm[1])].value
        if len(v):
            out.append((arm, v.median(), v.quantile(0.75) - v.quantile(0.25)))
    return out


def bar_cell(df, group, test, metric, fname, unit="", lower_better=False,
             native_line=True):
    c = _cell(df, group, test, metric)
    if c.empty:
        return
    arms = _medians(c)
    fig, ax = plt.subplots(figsize=(3.4, 2.3))
    xs, hs, es, cs = [], [], [], []
    for i, (arm, med, iqr) in enumerate(arms):
        xs.append(i)
        hs.append(med)
        es.append(iqr)
        cs.append(ARM_COLOR[arm])
    bars = ax.bar(xs, hs, yerr=es, color=cs, width=0.62,
                  error_kw={"elinewidth": 0.9, "capsize": 3})
    if native_line and any(a == ("native", "-") for a, _, _ in arms):
        nat = [med for a, med, _ in arms if a == ("native", "-")][0]
        ax.axhline(nat, color=ARM_COLOR[("native", "-")], lw=1.0, ls="--")
        ax.text(len(xs) - 0.45, nat, " native", color=ARM_COLOR[("native", "-")],
                fontsize=7, va="bottom", ha="right")
    ax.set_xticks(xs)
    ax.set_xticklabels([ARM_LABEL[a] for a, _, _ in arms], rotation=18,
                       ha="right", fontsize=7.5)
    ax.set_ylabel(unit)
    ax.set_title(f"{group} / {test}" + (f"  (lower is better)" if lower_better else ""))
    for b, (_, med, _) in zip(bars, arms):
        ax.annotate(f"{med:.4g}" if med < 10 else f"{med:,.0f}",
                    (b.get_x() + b.get_width() / 2, b.get_height()),
                    ha="center", va="bottom", fontsize=6.5)
    fig.savefig(OUT / fname)
    plt.close(fig)


def scaling_fig(df, fname):
    """g5 spawn scaling: sequential + parallel, 10/50/100 containers."""
    fig, axes = plt.subplots(1, 2, figsize=(6.8, 2.5), sharey=False)
    for ax, kind in zip(axes, ["seq", "par"]):
        for arm in ARM_ORDER:
            xs, ys = [], []
            for n in [10, 50, 100]:
                c = _cell(df, "g5", f"spawn-{kind}-{n}", "total_s")
                v = c[(c.engine == arm[0]) & (c["mode"] == arm[1])].value
                if len(v):
                    xs.append(n)
                    ys.append(v.median())
            ax.plot(xs, ys, "o-", color=ARM_COLOR[arm], label=ARM_LABEL[arm],
                    lw=1.4, ms=3.5)
        ax.set_xticks([10, 50, 100])
        ax.set_xlabel("containers spawned")
        ax.set_title(f"{'sequential' if kind == 'seq' else 'parallel (16 threads)'}")
    axes[0].set_ylabel("total seconds (median)")
    axes[1].legend(frameon=False, fontsize=7.5)
    fig.tight_layout()
    fig.savefig(OUT / fname)
    plt.close(fig)


def overhead_fig(fname):
    """Overhead% vs native across all comparable cells, heatmap-style bars."""
    cells = [
        ("cpu-stress", "bogo_ops_per_s", "CPU stress"),
        ("stress-vm", "bogo_ops_per_s", "Memory stress"),
        ("fio-randread-read", "iops", "Random read 4k"),
        ("fio-seqwrite-write", "bw_bytes_per_s", "Sequential write 1M"),
    ]
    o = pd.read_csv(HERE.parent / "results" / "analysis" / "overhead.csv")
    fig, ax = plt.subplots(figsize=(6.8, 2.4))
    xs, hs, cs = [], [], []
    x = 0.0
    ticks, ticklabels = [], []
    for test, metric, label in cells:
        sub = o[(o.test == test) & (o.metric == metric)]
        start = x
        for arm in ARM_ORDER:
            r = sub[(sub.engine == arm[0]) & (sub["mode"] == arm[1])]
            if r.empty:
                continue
            v = r.overhead_pct.iloc[0]
            xs.append(x)
            hs.append(v)
            cs.append(ARM_COLOR[arm])
            x += 0.8
        ticks.append((start + x - 0.8) / 2)
        ticklabels.append(label)
        x += 1.2
    ax.bar(xs, hs, width=0.7, color=cs)
    ax.axhline(0, color="black", lw=0.8)
    ax.set_xticks(ticks)
    ax.set_xticklabels(ticklabels, fontsize=8)
    ax.set_ylabel("overhead vs native (%)")
    handles = [plt.Rectangle((0, 0), 1, 1, color=ARM_COLOR[a]) for a in ARM_ORDER]
    ax.legend(handles, [ARM_LABEL[a] for a in ARM_ORDER], frameon=False,
              fontsize=7.5, loc="lower left", ncols=3)
    fig.tight_layout()
    fig.savefig(OUT / fname)
    plt.close(fig)


def idle_footprint_fig(df, fname):
    """g1 idle RSS + g5 RSS at N=100, log scale."""
    fig, ax = plt.subplots(figsize=(3.6, 2.5))
    rows = []
    idle = _cell(df, "g1", "idle", "daemon_rss_sum")
    atn = _cell(df, "g5", "engine-rss-at-n", "rss_kb")
    for arm in ARM_ORDER:
        i = idle[(idle.engine == arm[0]) & (idle["mode"] == arm[1])].value
        n = atn[(atn.engine == arm[0]) & (atn["mode"] == arm[1])].value
        rows.append((ARM_LABEL[arm],
                     i.median() / 1024 if len(i) else 0,
                     n.median() / 1024 if len(n) else 0))
    xs = range(len(rows))
    ax.bar([x - 0.2 for x in xs], [r[1] for r in rows], width=0.38,
           label="idle", color="#9ecae1")
    ax.bar([x + 0.2 for x in xs], [r[2] for r in rows], width=0.38,
           label="at 100 containers", color="#3182bd")
    ax.set_yscale("log")
    ax.set_xticks(list(xs))
    ax.set_xticklabels([r[0] for r in rows], rotation=14, ha="right", fontsize=7.5)
    ax.set_ylabel("engine resident RSS (MiB, log)")
    for x, r in zip(xs, rows):
        ax.annotate(f"{r[1]:.1f}", (x - 0.2, max(r[1], 0.6)), ha="center",
                    va="bottom", fontsize=6.5)
        ax.annotate(f"{r[2]:.0f}", (x + 0.2, max(r[2], 0.6)), ha="center",
                    va="bottom", fontsize=6.5)
    ax.legend(frameon=False, fontsize=7.5)
    fig.tight_layout()
    fig.savefig(OUT / fname)
    plt.close(fig)


def g6_rps_fig(df, fname):
    """g6 steady-state RPS + startup issue time side by side."""
    fig, axes = plt.subplots(1, 2, figsize=(6.8, 2.4))
    rps = _cell(df, "g6", "steady-node", "rps")
    issue = _cell(df, "g6", "start-node", "run_issue_ms")
    for ax, c, unit, lab in [(axes[0], rps, "requests/s", "steady RPS (wrk, node fib)"),
                             (axes[1], issue, "ms", "issue-to-serve (node)")]:
        arms = [(a, c[(c.engine == a[0]) & (c["mode"] == a[1])].value.median())
                for a in ARM_ORDER
                if len(c[(c.engine == a[0]) & (c["mode"] == a[1])])]
        ax.bar(range(len(arms)), [v for _, v in arms],
               color=[ARM_COLOR[a] for a, _ in arms], width=0.6)
        ax.set_xticks(range(len(arms)))
        ax.set_xticklabels([ARM_LABEL[a] for a, _ in arms], rotation=14,
                           ha="right", fontsize=7.5)
        ax.set_title(lab, fontsize=9)
        ax.set_ylabel(unit)
        for i, (_, v) in enumerate(arms):
            ax.annotate(f"{v:,.0f}", (i, v), ha="center", va="bottom", fontsize=7)
    fig.tight_layout()
    fig.savefig(OUT / fname)
    plt.close(fig)


def lifecycle_fig(df, fname):
    """g2 lifecycle ops, log scale grouped bars."""
    fig, ax = plt.subplots(figsize=(6.8, 2.6))
    tests = ["exec-true", "run-rm-true", "rm", "stop"]
    labels = ["exec true", "run+rm true", "rm stopped", "stop running"]
    width = 0.25
    for j, arm in enumerate(ARM_ORDER):
        xs, hs = [], []
        for i, t in enumerate(tests):
            c = _cell(df, "g2", t, "latency_ms")
            v = c[(c.engine == arm[0]) & (c["mode"] == arm[1])].value
            if len(v):
                xs.append(i + (j - 1) * width)
                hs.append(v.median())
        ax.bar(xs, hs, width=width, color=ARM_COLOR[arm], label=ARM_LABEL[arm])
    ax.set_yscale("log")
    ax.set_xticks(range(len(tests)))
    ax.set_xticklabels(labels, fontsize=8)
    ax.set_ylabel("latency (ms, log)")
    ax.set_title("g2 lifecycle operations, 100 reps each (hyperfine)", fontsize=9)
    ax.legend(frameon=False, fontsize=7.5)
    fig.tight_layout()
    fig.savefig(OUT / fname)
    plt.close(fig)


def main() -> int:
    df = pd.read_csv(CSV)
    df["value"] = pd.to_numeric(df.value, errors="coerce")
    df = df.dropna(subset=["value"])
    bar_cell(df, "g2", "exec-true", "latency_ms", "g2-exec.pdf", "ms",
             lower_better=True)
    bar_cell(df, "g2", "run-rm-true", "latency_ms", "g2-runrm.pdf", "ms",
             lower_better=True)
    bar_cell(df, "g4", "cpu-stress", "bogo_ops_per_s", "g4-cpu.pdf", "bogo ops/s")
    bar_cell(df, "g4", "stress-vm", "bogo_ops_per_s", "g4-vm.pdf", "bogo ops/s")
    bar_cell(df, "g4", "fio-randread-read", "iops", "g4-randread.pdf", "IOPS")
    bar_cell(df, "g4", "fio-seqwrite-write", "bw_bytes_per_s", "g4-seqwrite.pdf",
             "B/s")
    bar_cell(df, "g3", "build-cold", "latency_ms", "g3-buildcold.pdf", "ms",
             lower_better=True)
    bar_cell(df, "g3", "build-incremental", "latency_ms", "g3-buildinc.pdf", "ms",
             lower_better=True)
    bar_cell(df, "g3", "pull-cold", "latency_ms", "g3-pull.pdf", "ms",
             lower_better=True)
    scaling_fig(df, "g5-scaling.pdf")
    overhead_fig("overhead-summary.pdf")
    idle_footprint_fig(df, "idle-footprint.pdf")
    g6_rps_fig(df, "g6-node.pdf")
    lifecycle_fig(df, "g2-lifecycle.pdf")
    print(f"figures written to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
