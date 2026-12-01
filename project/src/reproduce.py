"""Replay the frozen VIS-06 primary test and draw its forest plot on CPU."""
import argparse
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import score_cache as stats
import numpy as np

TOLERANCE = 1e-9
FIGURE = "vis06_primary.png"
DIFF = "primary_comparison.json"


def output_path(arg):
    path = arg.resolve()
    protected = (stats.ARTIFACTS, stats.ROOT / "figures", stats.ROOT / "_archive")
    if any(path.is_relative_to(folder.resolve()) for folder in protected):
        raise ValueError("Choose an output directory outside artifacts, figures, and _archive")
    return path


def reproduce():
    ledger = stats.read(stats.ARTIFACTS / "holdout_completed.json")
    lock = stats.ARTIFACTS / "holdout_opened.json"
    if ledger["pass_number"] != 1 or stats.sha(lock) != ledger["lock_sha256"]:
        raise ValueError("Invalid one-pass holdout ledger")
    design_file = stats.ARTIFACTS / "VIS-06_prereg.json"
    if stats.sha(design_file) != stats.read(lock)["prereg_sha256"][design_file.name]:
        raise ValueError("Preregistration checksum mismatch")
    design = stats.read(design_file)
    protocol = design["primary"]
    bootstrap = protocol["bootstrap"]
    cache = stats.load(protocol["split"], ledger)
    if cache["seeds"].tolist() != design["train_seeds"]:
        raise ValueError("Cached seed order differs from the preregistration")

    boot = stats.RoomBootstrap(cache["scene_id"], bootstrap["replicates"], bootstrap["seed"])
    seed_ids = [str(seed) for seed in cache["seeds"]]
    decisions = cache["decision"]
    stage = cache["readouts"].tolist().index(protocol["stage"])
    full = cache["model"].tolist().index("full")
    zero = cache["model"].tolist().index("zero")
    labels = cache["moved"].astype(bool)
    subset = np.ones_like(labels)

    def dprime_gap(delay):
        delay_index = cache["delays"].tolist().index(delay)
        return np.array([
            boot.metrics(a, labels, subset)["dprime"] - boot.metrics(b, labels, subset)["dprime"]
            for a, b in zip(decisions[full, :, stage, delay_index], decisions[zero, :, stage, delay_index])
        ])

    interaction = dprime_gap(-1) - dprime_gap(0)
    return {
        "metric_dprime_interaction": stats.summary(interaction.mean(axis=0)),
        "per_seed": {seed: stats.summary(series) for seed, series in zip(seed_ids, interaction)},
    }


def compare(reproduced, expected):
    if set(reproduced["per_seed"]) != set(expected["per_seed"]):
        raise ValueError("Reference seed IDs differ from the reproduced seed IDs")
    pairs = [("metric_dprime_interaction", reproduced["metric_dprime_interaction"],
              expected["metric_dprime_interaction"])]
    pairs.extend((f"per_seed.{seed}", row, expected["per_seed"][seed])
                 for seed, row in reproduced["per_seed"].items())
    differences = {}
    for path, result, reference in pairs:
        fields = (
            ("metric_value", result["metric_value"], reference["metric_value"]),
            ("metric_ci95.0", result["metric_ci95"][0], reference["metric_ci95"][0]),
            ("metric_ci95.1", result["metric_ci95"][1], reference["metric_ci95"][1]),
        )
        for field, observed, archived in fields:
            if not math.isfinite(observed) or not math.isfinite(archived):
                raise ValueError(f"Non-finite value at {path}.{field}")
            delta = observed - archived
            differences[f"confirmatory.{path}.{field}"] = {
                "reproduced": observed, "reference": archived,
                "difference": delta, "absolute_difference": abs(delta),
                "within_tolerance": abs(delta) <= TOLERANCE,
            }
    largest = max(row["absolute_difference"] for row in differences.values())
    return {"reference": "artifacts/main_test.json", "absolute_tolerance": TOLERANCE,
            "max_absolute_difference": largest, "passed": largest <= TOLERANCE,
            "differences": differences}


def draw_primary(result, target):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    paper, ink, teal, blue = "#f7f5ef", "#142c3a", "#087f79", "#325e9b"
    fig = plt.figure(figsize=(9.6, 4.7), facecolor=paper)
    fig.text(.065, .90, "Advance rotation helps when eye feedback is missing",
             color=ink, fontsize=19, weight="bold")
    fig.text(.065, .82, "Early readout · missing minus immediate feedback · shared frozen threshold",
             color=ink, fontsize=10)
    ax = fig.add_axes([.19, .23, .72, .49], facecolor=paper)
    entries = [("Equal-weight mean", result["metric_dprime_interaction"])]
    entries.extend((f"Seed {seed}", row) for seed, row in result["per_seed"].items())
    positions = list(reversed(range(len(entries))))
    for pos, (_, row) in zip(positions, entries):
        point = row["metric_value"]
        lo, hi = row["metric_ci95"]
        color = teal if pos == positions[0] else blue
        ax.hlines(pos, lo, hi, color=color, linewidth=2)
        ax.vlines([lo, hi], pos - .07, pos + .07, color=color)
        ax.plot(point, pos, "o", color=color)
    ax.set(yticks=positions, yticklabels=[label for label, _ in entries],
           ylim=(-.45, len(entries) - .55), xlabel="Difference in full minus command-zero d′", axisbelow=True)
    ax.axvline(0, ls="--", color="#415967", lw=1)
    ax.grid(axis="x", color="#d2d8d5")
    ax.spines[["top", "right", "left"]].set_visible(False)
    fig.text(.065, .075, "Markers are point estimates. Bars are paired room-bootstrap 95% confidence intervals.",
             color=ink, fontsize=10)
    fig.savefig(target, dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=stats.ROOT / "repro_out",
                        help="Output directory (default: project/repro_out)")
    args = parser.parse_args()
    try:
        destination = output_path(args.output_dir)
    except ValueError as error:
        parser.error(str(error))
    result = reproduce()
    comparison = compare(result, stats.read(stats.ARTIFACTS / "main_test.json")["confirmatory"])
    rendered = json.dumps(comparison, indent=2, allow_nan=False) + "\n"
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".quick-", dir=destination) as directory:
        staging = Path(directory)
        os.environ["MPLCONFIGDIR"] = str(staging / "mpl")
        draw_primary(result, staging / FIGURE)
        (staging / DIFF).write_text(rendered, encoding="utf-8")
        (staging / FIGURE).replace(destination / FIGURE)
        (staging / DIFF).replace(destination / DIFF)
    print(rendered, end="")
    return 0 if comparison["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
