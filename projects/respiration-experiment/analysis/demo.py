import json
import math
import random

from respiration_estimator import SAMPLE_HZ, estimate_respiration


def main() -> None:
    rng = random.Random(42)
    bpm = 15.0
    samples = [
        4.0
        + 0.12 * math.sin(2.0 * math.pi * (bpm / 60.0) * i / SAMPLE_HZ)
        + rng.gauss(0.0, 0.015)
        for i in range(60 * SAMPLE_HZ)
    ]
    print(json.dumps(estimate_respiration(samples).__dict__, indent=2))


if __name__ == "__main__":
    main()
