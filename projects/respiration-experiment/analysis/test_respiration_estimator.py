import math
import random
import unittest

from respiration_estimator import SAMPLE_HZ, estimate_respiration


def synthetic_signal(
    bpm: float,
    seconds: int = 60,
    noise: float = 0.015,
    seed: int = 7,
) -> list[float]:
    rng = random.Random(seed)
    frequency = bpm / 60.0
    return [
        4.0
        + 0.12 * math.sin(2.0 * math.pi * frequency * index / SAMPLE_HZ)
        + rng.gauss(0.0, noise)
        for index in range(seconds * SAMPLE_HZ)
    ]


class RespirationEstimatorTests(unittest.TestCase):
    def test_detects_clean_fifteen_bpm_signal(self):
        result = estimate_respiration(synthetic_signal(15.0))
        self.assertEqual(result.status, "valid")
        self.assertAlmostEqual(result.bpm, 15.0, delta=1.0)
        self.assertGreater(result.confidence, 0.60)

    def test_requires_thirty_seconds_of_warmup(self):
        result = estimate_respiration(synthetic_signal(12.0, seconds=20))
        self.assertEqual(result.status, "warming_up")
        self.assertEqual(result.samples, 200)

    def test_rejects_low_packet_coverage(self):
        samples = synthetic_signal(18.0)
        sparse = [value if index % 3 == 0 else None for index, value in enumerate(samples)]
        result = estimate_respiration(sparse)
        self.assertEqual(result.status, "low_coverage")
        self.assertLess(result.coverage, 0.40)

    def test_rejects_strong_random_motion(self):
        rng = random.Random(11)
        samples = [4.0 + rng.uniform(-1.0, 1.0) for _ in range(600)]
        result = estimate_respiration(samples)
        self.assertEqual(result.status, "motion")

    def test_constant_signal_is_not_reported_as_breathing(self):
        result = estimate_respiration([4.0] * 600)
        self.assertEqual(result.status, "no_signal")


if __name__ == "__main__":
    unittest.main()
