"""Analysis: medians, IQR, p95, Wilcoxon signed-rank on paired interleaved trials,
overhead vs native baseline, summary tables + figures.

Reads only results/*.csv (long format). Never runs measurements.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from scipy.stats import wilcoxon

CORE_PAIRS = [("docker", "rootful", "podman", "rootful"),
              ("docker", "rootful", "podman", "rootless")]


def load(results_dir: Path) -> pd.DataFrame:
    frames = [pd.read_csv(p) for p in sorted(results_dir.glob("*.csv"))
              if p.name not in {"summary.csv", "overhead.csv", "wilcoxon.csv",
                                "combined.csv"}]
    if not frames:
        raise SystemExit(f"no CSVs in {results_dir}")
    df = pd.concat(frames, ignore_index=True)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df.dropna(subset=["value"])


def summary_tables(df: pd.DataFrame, out: Path) -> pd.DataFrame:
    g = df.groupby(["group", "test", "engine", "mode", "metric"])["value"]
    s = g.agg(n="count", median="median",
              q1=lambda x: x.quantile(0.25), q3=lambda x: x.quantile(0.75),
              p95=lambda x: x.quantile(0.95)).reset_index()
    s["iqr"] = s["q3"] - s["q1"]
    s.to_csv(out / "summary.csv", index=False)
    return s


# (group, container test) -> native baseline test within the same group.
# Only ops with a true native analog: fork+exit of `true` maps to
# exec-true (exec into running container) and run-rm-true (run+rm cycle).
NATIVE_BASELINE = {
    ("g2", "exec-true"): "native-true",
    ("g2", "run-rm-true"): "native-true",
}


def overhead_vs_native(df: pd.DataFrame, out: Path) -> pd.DataFrame:
    rows = []
    df = df.copy()
    df["native_baseline"] = float("nan")
    for (group, test), native_test in NATIVE_BASELINE.items():
        sub = df[(df.group == group) & (df.test == native_test)]
        if sub.empty:
            continue
        idx = (df.group == group) & (df.test == test)
        df.loc[idx, "native_baseline"] = sub.value.median()
    for (group, test, metric), cell in df.groupby(["group", "test", "metric"]):
        native = cell[cell.engine == "native"]
        if not native.empty:
            base = native.value.median()
        elif "native_baseline" in cell and cell["native_baseline"].notna().any():
            base = cell["native_baseline"].iloc[0]
        else:
            continue
        if base == 0:
            continue
        arms = cell[cell.engine != "native"][["engine", "mode"]].drop_duplicates()
        for _, arm_row in arms.iterrows():
            arm_med = cell[(cell.engine == arm_row["engine"]) &
                           (cell["mode"] == arm_row["mode"])].value.median()
            if pd.isna(arm_med):
                continue
            rows.append({"group": group, "test": test, "metric": metric,
                         "engine": arm_row["engine"], "mode": arm_row["mode"],
                         "native_median": base, "arm_median": arm_med,
                         "overhead_pct": (arm_med - base) / abs(base) * 100})
    ov = pd.DataFrame(rows)
    ov.to_csv(out / "overhead.csv", index=False)
    return ov


def paired_tests(df: pd.DataFrame, out: Path) -> pd.DataFrame:
    """Wilcoxon signed-rank on (trial, test) pairs between engine arms."""
    rows = []
    tests = [t for t in df[["group", "test", "metric"]].drop_duplicates().itertuples(index=False)]
    for t in tests:
        cell = df[(df.group == t.group) & (df.test == t.test) & (df.metric == t.metric)]
        for e1, m1, e2, m2 in CORE_PAIRS:
            a = cell[(cell.engine == e1) & (cell["mode"] == m1)].set_index("trial").value
            # per-trial medians pair the interleaved design
            b = cell[(cell.engine == e2) & (cell["mode"] == m2)].set_index("trial").value
            a = a.groupby(level=0).median().dropna()
            b = b.groupby(level=0).median().dropna()
            common = a.index.intersection(b.index)
            if len(common) < 5:
                continue
            stat, p = wilcoxon(a.loc[common], b.loc[common])
            rows.append({"group": t.group, "test": t.test, "metric": t.metric,
                         "a": f"{e1}:{m1}", "b": f"{e2}:{m2}",
                         "n_trials": len(common), "stat": stat, "p_value": p})
    pt = pd.DataFrame(rows)
    pt.to_csv(out / "wilcoxon.csv", index=False)
    return pt


def figures(df: pd.DataFrame, out: Path) -> None:
    figdir = out / "figures"
    figdir.mkdir(exist_ok=True)
    # one figure per (group,test): median latency by engine/mode
    for (group, test), cell in df.groupby(["group", "test"]):
        med = cell.groupby(["engine", "mode"]).value.median()
        if len(med) < 2:
            continue
        fig, ax = plt.subplots(figsize=(6, 3.5))
        med.plot.barh(ax=ax)
        ax.set_xlabel(cell.metric.iloc[0] if "metric" in cell else "value")
        ax.set_title(f"{group} / {test}")
        fig.tight_layout()
        fig.savefig(figdir / f"{group}-{test}.png", dpi=150)
        plt.close(fig)


def main() -> int:
    ap = argparse.ArgumentParser(prog="bench.analyze")
    ap.add_argument("--results", type=Path, default=Path("results"))
    args = ap.parse_args()
    df = load(args.results)
    summary_tables(df, args.results)
    overhead_vs_native(df, args.results)
    paired_tests(df, args.results)
    figures(df, args.results)
    print(f"analysis written: summary.csv, overhead.csv, wilcoxon.csv, figures/ "
          f"in {args.results}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
