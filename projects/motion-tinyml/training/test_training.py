from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

import numpy as np

from generate_demo_data import (
    CLASS_NAMES,
    FEATURE_NAMES,
    generate_dataset,
    write_csv,
)
from train_model import (
    accuracy,
    load_csv_files,
    predict,
    render_c_header,
    stratified_split,
    train_mlp,
)


class TrainingPipelineTest(unittest.TestCase):
    def test_round_trip_training_and_export(self) -> None:
        features, labels = generate_dataset(
            samples_per_class=100, seed=123
        )
        train_indices, validation_indices = stratified_split(
            labels, validation_fraction=0.2, seed=123
        )
        model = train_mlp(
            features,
            labels,
            train_indices,
            epochs=400,
            seed=123,
            description="unit-test",
        )
        predictions, probabilities = predict(
            model, features[validation_indices]
        )

        self.assertGreater(
            accuracy(labels[validation_indices], predictions), 0.95
        )
        np.testing.assert_allclose(
            probabilities.sum(axis=1), 1.0, atol=1e-8
        )

        header = render_c_header(model)
        self.assertIn("#define TINYML_MODEL_FEATURE_COUNT 10", header)
        self.assertIn("#define TINYML_MODEL_HIDDEN_COUNT 12", header)
        self.assertIn('"unit-test"', header)

    def test_csv_loader(self) -> None:
        features, labels = generate_dataset(
            samples_per_class=5, seed=7
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "data.csv"
            write_csv(path, features, labels)
            loaded_features, loaded_labels = load_csv_files([path])

        self.assertEqual(loaded_features.shape, (20, len(FEATURE_NAMES)))
        self.assertEqual(set(loaded_labels.tolist()), set(range(len(CLASS_NAMES))))

    def test_loader_rejects_missing_columns(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "bad.csv"
            with path.open("w", newline="", encoding="utf-8") as csv_file:
                writer = csv.writer(csv_file)
                writer.writerow(("label", "jitter_mean"))
                writer.writerow(("still", "0.1"))
            with self.assertRaisesRegex(ValueError, "missing columns"):
                load_csv_files([path])


if __name__ == "__main__":
    unittest.main()
