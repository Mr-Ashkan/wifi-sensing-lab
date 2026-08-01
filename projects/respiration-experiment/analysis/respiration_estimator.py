"""Reference implementation of the firmware's non-medical estimator."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable, Sequence


SAMPLE_HZ = 10
MIN_ANALYSIS_SECONDS = 30


@dataclass(frozen=True)
class Estimate:
    status: str
    bpm: float = 0.0
    confidence: float = 0.0
    coverage: float = 0.0
    motion: float = 0.0
    samples: int = 0


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _spectral_power(samples: Sequence[float], frequency_hz: float) -> float:
    angle = 2.0 * math.pi * frequency_hz / SAMPLE_HZ
    step_cos = math.cos(angle)
    step_sin = math.sin(angle)
    oscillator_cos = 1.0
    oscillator_sin = 0.0
    real = 0.0
    imaginary = 0.0
    for sample in samples:
        real += sample * oscillator_cos
        imaginary -= sample * oscillator_sin
        oscillator_cos, oscillator_sin = (
            oscillator_cos * step_cos - oscillator_sin * step_sin,
            oscillator_sin * step_cos + oscillator_cos * step_sin,
        )
    return real * real + imaginary * imaginary


def estimate_respiration(
    samples: Iterable[float | None],
    *,
    min_bpm: int = 6,
    max_bpm: int = 30,
    min_confidence: float = 0.40,
    min_coverage: float = 0.80,
    motion_reject: float = 0.80,
) -> Estimate:
    """Estimate a dominant low-frequency rhythm from 10 Hz CSI log power.

    ``None`` denotes a missing 100 ms bucket. Missing values are held from the
    last valid bucket for spectral continuity but still reduce coverage.
    """

    raw = list(samples)
    count = len(raw)
    if count == 0:
        return Estimate(status="warming_up")

    valid_count = sum(value is not None for value in raw)
    coverage = valid_count / count
    last = 0.0
    values: list[float] = []
    for value in raw:
        if value is not None:
            last = float(value)
        values.append(last)

    base = Estimate(status="warming_up", coverage=coverage, samples=count)
    if count < MIN_ANALYSIS_SECONDS * SAMPLE_HZ:
        return base
    if coverage < min_coverage:
        return Estimate(
            status="low_coverage", coverage=coverage, samples=count
        )

    center = (count - 1) * 0.5
    mean = sum(values) / count
    covariance = sum(
        (index - center) * (value - mean)
        for index, value in enumerate(values)
    )
    time_variance = sum((index - center) ** 2 for index in range(count))
    slope = covariance / time_variance if time_variance else 0.0
    detrended = [
        value - mean - slope * (index - center)
        for index, value in enumerate(values)
    ]
    signal_rms = math.sqrt(sum(value * value for value in detrended) / count)
    if not math.isfinite(signal_rms) or signal_rms < 0.0001:
        return Estimate(status="no_signal", coverage=coverage, samples=count)

    derivative_rms = math.sqrt(
        sum(
            (detrended[index] - detrended[index - 1]) ** 2
            for index in range(1, count)
        )
        / (count - 1)
    )
    motion = derivative_rms / signal_rms
    if not math.isfinite(motion) or motion >= motion_reject:
        return Estimate(
            status="motion", coverage=coverage, motion=motion, samples=count
        )

    windowed = [
        value
        * (0.5 - 0.5 * math.cos(2.0 * math.pi * index / (count - 1)))
        for index, value in enumerate(detrended)
    ]
    powers = {
        bpm: _spectral_power(windowed, bpm / 60.0)
        for bpm in range(min_bpm, max_bpm + 1)
    }
    total_power = sum(powers.values())
    if total_power <= 0.0:
        return Estimate(
            status="no_signal", coverage=coverage, motion=motion, samples=count
        )

    best_bpm = max(powers, key=powers.get)
    peak_ratio = powers[best_bpm] / total_power
    dominance = _clamp01((peak_ratio - 0.08) / 0.25)
    motion_factor = _clamp01(
        (motion_reject - motion) / max(motion_reject - 0.20, 0.05)
    )
    coverage_factor = _clamp01(coverage / max(min_coverage, 0.01))
    confidence = dominance * motion_factor * coverage_factor
    return Estimate(
        status="valid" if confidence >= min_confidence else "low_confidence",
        bpm=float(best_bpm),
        confidence=confidence,
        coverage=coverage,
        motion=motion,
        samples=count,
    )
