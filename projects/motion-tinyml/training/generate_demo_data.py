"""Generate a deterministic synthetic dataset for pipeline tests.

This data does not represent a real room and must not be used to evaluate
physical sensing accuracy. It only provides separable samples for validating
training, export, firmware compilation, and inference plumbing.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import numpy as np


CLASS_NAMES = ("still", "walking", "sitting", "intense")
FEATURE_NAMES = (
    "jitter_mean",
    "jitter_std",
    "jitter_max",
    "jitter_range",
    "jitter_delta_mean",
    "wander_mean",
    "wander_std",
    "wander_range",
    "active_ratio",
    "state_transition_ratio",
)


_CENTERS = np.array(
    [
        [0.03, 0.01, 0.06, 0.03, 0.01, 0.02, 0.008, 0.025, 0.02, 0.02],
        [0.35, 0.18, 0.75, 0.65, 0.18, 0.20, 0.10, 0.35, 0.75, 0.20],
        [0.18, 0.20, 0.65, 0.58, 0.25, 0.10, 0.12, 0.40, 0.35, 0.30],
        [0.65, 0.25, 1.00, 0.90, 0.35, 0.45, 0.18, 0.60, 0.95, 0.15],
    ],
    dtype=np.float64,
)

_SCALES = np.array(
    [
        [0.012, 0.006, 0.020, 0.015, 0.006, 0.010, 0.005, 0.012, 0.025, 0.020],
        [0.070, 0.045, 0.090, 0.080, 0.045, 0.050, 0.025, 0.060, 0.080, 0.060],
        [0.050, 0.055, 0.080, 0.070, 0.055, 0.035, 0.035, 0.065, 0.080, 0.070],
        [0.090, 0.055, 0.080, 0.070, 0.060, 0.070, 0.035, 0.070, 0.040, 0.050],
    ],
    dtype=np.float64,
)


def generate_dataset(
    samples_per_class: int = 300,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    """Return synthetic features and integer class labels."""
    if samples_per_class < 2:
        raise ValueError("samples_per_class must be at least 2")

    random = np.random.default_rng(seed)
    feature_parts: list[np.ndarray] = []
    label_parts: list[np.ndarray] = []

    for class_id, (center, scale) in enumerate(zip(_CENTERS, _SCALES)):
        samples = random.normal(
            loc=center,
            scale=scale,
            size=(samples_per_class, len(FEATURE_NAMES)),
        )
        samples = np.clip(samples, 0.0, 1.25)
        feature_parts.append(samples)
        label_parts.append(
            np.full(samples_per_class, class_id, dtype=np.int64)
        )

    features = np.vstack(feature_parts)
    labels = np.concatenate(label_parts)
    order = random.permutation(len(labels))
    return features[order], labels[order]


def write_csv(path: Path, features: np.ndarray, labels: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(("label", *FEATURE_NAMES))
        for row, class_id in zip(features, labels):
            writer.writerow(
                (CLASS_NAMES[int(class_id)], *(f"{value:.7f}" for value in row))
            )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate synthetic data for TinyML pipeline tests."
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples-per-class", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    features, labels = generate_dataset(args.samples_per_class, args.seed)
    write_csv(args.output, features, labels)
    print(f"Wrote {len(labels)} synthetic rows to {args.output}")
    print("WARNING: synthetic data is for software validation only.")


if __name__ == "__main__":
    main()
