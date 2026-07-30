"""Train a tiny 10→12→4 MLP and export it as a C header."""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

from generate_demo_data import CLASS_NAMES, FEATURE_NAMES


@dataclass
class TinyModel:
    feature_mean: np.ndarray
    feature_scale: np.ndarray
    hidden_weights: np.ndarray
    hidden_bias: np.ndarray
    output_weights: np.ndarray
    output_bias: np.ndarray
    description: str


def load_csv_files(paths: Sequence[Path]) -> tuple[np.ndarray, np.ndarray]:
    feature_rows: list[list[float]] = []
    labels: list[int] = []
    class_to_id = {name: index for index, name in enumerate(CLASS_NAMES)}

    for path in paths:
        with path.open(newline="", encoding="utf-8") as csv_file:
            reader = csv.DictReader(csv_file)
            required = {"label", *FEATURE_NAMES}
            missing = required.difference(reader.fieldnames or [])
            if missing:
                raise ValueError(
                    f"{path} is missing columns: {', '.join(sorted(missing))}"
                )

            for line_number, row in enumerate(reader, start=2):
                label = (row.get("label") or "").strip()
                if label not in class_to_id:
                    raise ValueError(
                        f"{path}:{line_number}: unsupported label {label!r}"
                    )
                try:
                    values = [float(row[name]) for name in FEATURE_NAMES]
                except (TypeError, ValueError) as error:
                    raise ValueError(
                        f"{path}:{line_number}: invalid numeric feature"
                    ) from error

                if not np.all(np.isfinite(values)):
                    raise ValueError(
                        f"{path}:{line_number}: feature is NaN or infinite"
                    )
                feature_rows.append(values)
                labels.append(class_to_id[label])

    if not feature_rows:
        raise ValueError("No training rows were loaded")

    present_classes = set(labels)
    missing_classes = [
        name
        for class_id, name in enumerate(CLASS_NAMES)
        if class_id not in present_classes
    ]
    if missing_classes:
        raise ValueError(
            "Dataset must include all classes; missing: "
            + ", ".join(missing_classes)
        )

    return (
        np.asarray(feature_rows, dtype=np.float64),
        np.asarray(labels, dtype=np.int64),
    )


def stratified_split(
    labels: np.ndarray,
    validation_fraction: float = 0.2,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    if not 0.05 <= validation_fraction <= 0.5:
        raise ValueError("validation_fraction must be between 0.05 and 0.5")

    random = np.random.default_rng(seed)
    train_indices: list[int] = []
    validation_indices: list[int] = []

    for class_id in range(len(CLASS_NAMES)):
        class_indices = np.flatnonzero(labels == class_id)
        if len(class_indices) < 5:
            raise ValueError(
                f"Class {CLASS_NAMES[class_id]!r} needs at least 5 samples"
            )
        random.shuffle(class_indices)
        validation_count = max(
            1, int(round(len(class_indices) * validation_fraction))
        )
        validation_indices.extend(class_indices[:validation_count].tolist())
        train_indices.extend(class_indices[validation_count:].tolist())

    random.shuffle(train_indices)
    random.shuffle(validation_indices)
    return (
        np.asarray(train_indices, dtype=np.int64),
        np.asarray(validation_indices, dtype=np.int64),
    )


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=1, keepdims=True)
    exponentials = np.exp(shifted)
    return exponentials / exponentials.sum(axis=1, keepdims=True)


def _predict_normalized(
    normalized_features: np.ndarray,
    hidden_weights: np.ndarray,
    hidden_bias: np.ndarray,
    output_weights: np.ndarray,
    output_bias: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    hidden = np.maximum(
        0.0, normalized_features @ hidden_weights + hidden_bias
    )
    probabilities = _softmax(hidden @ output_weights + output_bias)
    return probabilities.argmax(axis=1), probabilities


def train_mlp(
    features: np.ndarray,
    labels: np.ndarray,
    train_indices: np.ndarray,
    *,
    hidden_count: int = 12,
    epochs: int = 1500,
    learning_rate: float = 0.01,
    l2: float = 1e-4,
    seed: int = 42,
    description: str = "room-trained",
) -> TinyModel:
    train_features = features[train_indices]
    train_labels = labels[train_indices]
    feature_mean = train_features.mean(axis=0)
    feature_scale = train_features.std(axis=0)
    feature_scale = np.where(feature_scale < 1e-6, 1.0, feature_scale)
    normalized = (train_features - feature_mean) / feature_scale

    sample_count, feature_count = normalized.shape
    class_count = len(CLASS_NAMES)
    targets = np.eye(class_count, dtype=np.float64)[train_labels]
    random = np.random.default_rng(seed)

    hidden_weights = random.normal(
        0.0,
        np.sqrt(2.0 / feature_count),
        size=(feature_count, hidden_count),
    )
    hidden_bias = np.zeros(hidden_count, dtype=np.float64)
    output_weights = random.normal(
        0.0,
        np.sqrt(2.0 / hidden_count),
        size=(hidden_count, class_count),
    )
    output_bias = np.zeros(class_count, dtype=np.float64)

    parameters = (
        hidden_weights,
        hidden_bias,
        output_weights,
        output_bias,
    )
    first_moments = [np.zeros_like(parameter) for parameter in parameters]
    second_moments = [np.zeros_like(parameter) for parameter in parameters]
    beta1 = 0.9
    beta2 = 0.999
    epsilon = 1e-8

    for epoch in range(1, epochs + 1):
        hidden_linear = normalized @ hidden_weights + hidden_bias
        hidden = np.maximum(0.0, hidden_linear)
        probabilities = _softmax(hidden @ output_weights + output_bias)

        logits_gradient = (probabilities - targets) / sample_count
        output_weights_gradient = (
            hidden.T @ logits_gradient + l2 * output_weights
        )
        output_bias_gradient = logits_gradient.sum(axis=0)
        hidden_gradient = logits_gradient @ output_weights.T
        hidden_gradient[hidden_linear <= 0.0] = 0.0
        hidden_weights_gradient = (
            normalized.T @ hidden_gradient + l2 * hidden_weights
        )
        hidden_bias_gradient = hidden_gradient.sum(axis=0)
        gradients = (
            hidden_weights_gradient,
            hidden_bias_gradient,
            output_weights_gradient,
            output_bias_gradient,
        )

        for index, (parameter, gradient) in enumerate(
            zip(parameters, gradients)
        ):
            first_moments[index] = (
                beta1 * first_moments[index] + (1.0 - beta1) * gradient
            )
            second_moments[index] = (
                beta2 * second_moments[index]
                + (1.0 - beta2) * gradient * gradient
            )
            first_corrected = first_moments[index] / (1.0 - beta1**epoch)
            second_corrected = second_moments[index] / (1.0 - beta2**epoch)
            parameter -= (
                learning_rate
                * first_corrected
                / (np.sqrt(second_corrected) + epsilon)
            )

    return TinyModel(
        feature_mean=feature_mean,
        feature_scale=feature_scale,
        hidden_weights=hidden_weights,
        hidden_bias=hidden_bias,
        output_weights=output_weights,
        output_bias=output_bias,
        description=description,
    )


def predict(
    model: TinyModel,
    features: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    normalized = (features - model.feature_mean) / model.feature_scale
    return _predict_normalized(
        normalized,
        model.hidden_weights,
        model.hidden_bias,
        model.output_weights,
        model.output_bias,
    )


def accuracy(labels: np.ndarray, predictions: np.ndarray) -> float:
    return float(np.mean(labels == predictions))


def confusion_matrix(
    labels: np.ndarray,
    predictions: np.ndarray,
) -> np.ndarray:
    matrix = np.zeros(
        (len(CLASS_NAMES), len(CLASS_NAMES)), dtype=np.int64
    )
    for expected, predicted in zip(labels, predictions):
        matrix[int(expected), int(predicted)] += 1
    return matrix


def _format_c_array(
    name: str,
    values: Iterable[float],
    size_expression: str,
) -> str:
    formatted = [f"{float(value):.9e}f" for value in values]
    lines = []
    for start in range(0, len(formatted), 4):
        lines.append("    " + ", ".join(formatted[start : start + 4]))
    return (
        f"static const float {name}[{size_expression}] = {{\n"
        + ",\n".join(lines)
        + "\n};\n"
    )


def render_c_header(model: TinyModel) -> str:
    description = (
        model.description.replace("\\", "\\\\").replace('"', '\\"')
    )
    feature_count, hidden_count = model.hidden_weights.shape
    output_hidden_count, class_count = model.output_weights.shape
    if output_hidden_count != hidden_count:
        raise ValueError("Model matrix dimensions are inconsistent")

    sections = [
        "#pragma once\n",
        "/* Generated by training/train_model.py. Do not edit manually. */\n",
        f"#define TINYML_MODEL_FEATURE_COUNT {feature_count}\n",
        f"#define TINYML_MODEL_HIDDEN_COUNT {hidden_count}\n",
        f"#define TINYML_MODEL_CLASS_COUNT {class_count}\n",
        (
            "static const char TINYML_MODEL_DESCRIPTION[] = "
            f'"{description}";\n\n'
        ),
        _format_c_array(
            "TINYML_FEATURE_MEAN",
            model.feature_mean,
            "TINYML_MODEL_FEATURE_COUNT",
        ),
        "\n",
        _format_c_array(
            "TINYML_FEATURE_SCALE",
            model.feature_scale,
            "TINYML_MODEL_FEATURE_COUNT",
        ),
        "\n",
        _format_c_array(
            "TINYML_HIDDEN_WEIGHTS",
            model.hidden_weights.ravel(),
            "TINYML_MODEL_FEATURE_COUNT * TINYML_MODEL_HIDDEN_COUNT",
        ),
        "\n",
        _format_c_array(
            "TINYML_HIDDEN_BIAS",
            model.hidden_bias,
            "TINYML_MODEL_HIDDEN_COUNT",
        ),
        "\n",
        _format_c_array(
            "TINYML_OUTPUT_WEIGHTS",
            model.output_weights.ravel(),
            "TINYML_MODEL_HIDDEN_COUNT * TINYML_MODEL_CLASS_COUNT",
        ),
        "\n",
        _format_c_array(
            "TINYML_OUTPUT_BIAS",
            model.output_bias,
            "TINYML_MODEL_CLASS_COUNT",
        ),
    ]
    return "".join(sections)


def print_confusion_matrix(matrix: np.ndarray) -> None:
    width = max(len(name) for name in CLASS_NAMES) + 2
    print("\nConfusion matrix (rows=true, columns=predicted)")
    print(" " * width + " ".join(f"{name:>9}" for name in CLASS_NAMES))
    for name, row in zip(CLASS_NAMES, matrix):
        print(f"{name:<{width}}" + " ".join(f"{value:>9d}" for value in row))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Train the Wi-Fi motion TinyML model and export C weights."
    )
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=1500)
    parser.add_argument("--hidden-count", type=int, default=12)
    parser.add_argument("--learning-rate", type=float, default=0.01)
    parser.add_argument("--validation-fraction", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--min-accuracy", type=float, default=0.0)
    parser.add_argument("--description", default="room-trained")
    args = parser.parse_args()

    features, labels = load_csv_files(args.inputs)
    train_indices, validation_indices = stratified_split(
        labels, args.validation_fraction, args.seed
    )
    model = train_mlp(
        features,
        labels,
        train_indices,
        hidden_count=args.hidden_count,
        epochs=args.epochs,
        learning_rate=args.learning_rate,
        seed=args.seed,
        description=args.description,
    )

    train_predictions, _ = predict(model, features[train_indices])
    validation_predictions, _ = predict(
        model, features[validation_indices]
    )
    train_accuracy = accuracy(labels[train_indices], train_predictions)
    validation_accuracy = accuracy(
        labels[validation_indices], validation_predictions
    )

    print(f"Rows: {len(labels)}")
    print(f"Train accuracy:      {train_accuracy:.3%}")
    print(f"Validation accuracy: {validation_accuracy:.3%}")
    print_confusion_matrix(
        confusion_matrix(labels[validation_indices], validation_predictions)
    )

    if validation_accuracy < args.min_accuracy:
        raise SystemExit(
            f"Validation accuracy {validation_accuracy:.3f} is below "
            f"required {args.min_accuracy:.3f}"
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render_c_header(model), encoding="utf-8")
    print(f"\nExported C model to {args.output}")


if __name__ == "__main__":
    main()
