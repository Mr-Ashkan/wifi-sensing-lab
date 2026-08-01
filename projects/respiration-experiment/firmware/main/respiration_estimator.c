#include "respiration_estimator.h"

#include <math.h>
#include <string.h>

#define PI_F 3.14159265358979323846f
#define MIN_ANALYSIS_SECONDS 30

static float s_work[RESP_ESTIMATOR_MAX_SAMPLES];

static float clamp01(float value)
{
    if (value < 0.0f) {
        return 0.0f;
    }
    if (value > 1.0f) {
        return 1.0f;
    }
    return value;
}

void respiration_estimator_init(respiration_estimator_t *estimator,
                                int window_seconds,
                                int min_bpm,
                                int max_bpm,
                                float min_confidence,
                                float min_coverage,
                                float motion_reject)
{
    memset(estimator, 0, sizeof(*estimator));
    estimator->window_seconds = window_seconds;
    estimator->min_bpm = min_bpm;
    estimator->max_bpm = max_bpm;
    estimator->min_confidence = min_confidence;
    estimator->min_coverage = min_coverage;
    estimator->motion_reject = motion_reject;
}

void respiration_estimator_add(respiration_estimator_t *estimator,
                               float csi_log_power,
                               bool valid)
{
    const size_t capacity = RESP_ESTIMATOR_MAX_SAMPLES;
    float value = csi_log_power;
    if (!valid) {
        value = estimator->count > 0 ? estimator->last_value : 0.0f;
    } else {
        estimator->last_value = value;
    }

    estimator->values[estimator->head] = value;
    estimator->valid[estimator->head] = valid ? 1U : 0U;
    estimator->head = (estimator->head + 1U) % capacity;
    if (estimator->count < capacity) {
        ++estimator->count;
    }
}

static size_t copy_window(const respiration_estimator_t *estimator,
                          size_t requested,
                          size_t *valid_count)
{
    const size_t count = estimator->count < requested
                             ? estimator->count
                             : requested;
    const size_t capacity = RESP_ESTIMATOR_MAX_SAMPLES;
    const size_t oldest = (estimator->head + capacity - count) % capacity;
    *valid_count = 0;

    for (size_t index = 0; index < count; ++index) {
        const size_t source = (oldest + index) % capacity;
        s_work[index] = estimator->values[source];
        *valid_count += estimator->valid[source] != 0U ? 1U : 0U;
    }
    return count;
}

static float spectral_power(const float *samples,
                            size_t count,
                            float frequency_hz)
{
    const float angle =
        2.0f * PI_F * frequency_hz / RESP_ESTIMATOR_SAMPLE_HZ;
    const float step_cos = cosf(angle);
    const float step_sin = sinf(angle);
    float oscillator_cos = 1.0f;
    float oscillator_sin = 0.0f;
    float real = 0.0f;
    float imaginary = 0.0f;

    for (size_t index = 0; index < count; ++index) {
        real += samples[index] * oscillator_cos;
        imaginary -= samples[index] * oscillator_sin;
        const float next_cos =
            oscillator_cos * step_cos - oscillator_sin * step_sin;
        oscillator_sin =
            oscillator_sin * step_cos + oscillator_cos * step_sin;
        oscillator_cos = next_cos;
    }
    return real * real + imaginary * imaginary;
}

respiration_result_t respiration_estimator_calculate(
    const respiration_estimator_t *estimator)
{
    respiration_result_t result = {
        .status = RESP_STATUS_WARMING_UP,
    };
    const size_t requested =
        (size_t)estimator->window_seconds * RESP_ESTIMATOR_SAMPLE_HZ;
    size_t valid_count = 0;
    const size_t count = copy_window(estimator, requested, &valid_count);
    result.samples = count;
    result.coverage = count > 0 ? (float)valid_count / (float)count : 0.0f;

    if (count < MIN_ANALYSIS_SECONDS * RESP_ESTIMATOR_SAMPLE_HZ) {
        return result;
    }
    if (result.coverage < estimator->min_coverage) {
        result.status = RESP_STATUS_LOW_COVERAGE;
        return result;
    }

    const float center = ((float)count - 1.0f) * 0.5f;
    float mean = 0.0f;
    for (size_t index = 0; index < count; ++index) {
        mean += s_work[index];
    }
    mean /= (float)count;

    float covariance = 0.0f;
    float time_variance = 0.0f;
    for (size_t index = 0; index < count; ++index) {
        const float x = (float)index - center;
        covariance += x * (s_work[index] - mean);
        time_variance += x * x;
    }
    const float slope = time_variance > 0.0f
                            ? covariance / time_variance
                            : 0.0f;

    float signal_energy = 0.0f;
    float derivative_energy = 0.0f;
    float previous = 0.0f;
    for (size_t index = 0; index < count; ++index) {
        const float detrended =
            s_work[index] - mean - slope * ((float)index - center);
        signal_energy += detrended * detrended;
        if (index > 0) {
            const float difference = detrended - previous;
            derivative_energy += difference * difference;
        }
        previous = detrended;
        const float window = count > 1
                                 ? 0.5f - 0.5f * cosf(
                                       2.0f * PI_F * (float)index /
                                       ((float)count - 1.0f))
                                 : 1.0f;
        s_work[index] = detrended * window;
    }

    const float signal_rms = sqrtf(signal_energy / (float)count);
    if (!isfinite(signal_rms) || signal_rms < 0.0001f) {
        result.status = RESP_STATUS_NO_SIGNAL;
        return result;
    }
    result.motion_score = sqrtf(
        derivative_energy / (float)(count - 1U)) / signal_rms;
    if (!isfinite(result.motion_score) ||
        result.motion_score >= estimator->motion_reject) {
        result.status = RESP_STATUS_MOTION;
        return result;
    }

    float best_power = 0.0f;
    float total_power = 0.0f;
    int best_bpm = 0;
    for (int bpm = estimator->min_bpm;
         bpm <= estimator->max_bpm;
         ++bpm) {
        const float power = spectral_power(
            s_work, count, (float)bpm / 60.0f);
        total_power += power;
        if (power > best_power) {
            best_power = power;
            best_bpm = bpm;
        }
    }

    if (total_power <= 0.0f || best_bpm == 0) {
        result.status = RESP_STATUS_NO_SIGNAL;
        return result;
    }

    const float peak_ratio = best_power / total_power;
    const float dominance = clamp01((peak_ratio - 0.08f) / 0.25f);
    const float motion_factor = clamp01(
        (estimator->motion_reject - result.motion_score) /
        fmaxf(estimator->motion_reject - 0.20f, 0.05f));
    const float coverage_factor = clamp01(
        result.coverage / fmaxf(estimator->min_coverage, 0.01f));

    result.bpm = (float)best_bpm;
    result.confidence = dominance * motion_factor * coverage_factor;
    result.status = result.confidence >= estimator->min_confidence
                        ? RESP_STATUS_VALID
                        : RESP_STATUS_LOW_CONFIDENCE;
    return result;
}

const char *respiration_status_name(respiration_status_t status)
{
    switch (status) {
    case RESP_STATUS_WARMING_UP:
        return "warming_up";
    case RESP_STATUS_LOW_COVERAGE:
        return "low_coverage";
    case RESP_STATUS_NO_SIGNAL:
        return "no_signal";
    case RESP_STATUS_MOTION:
        return "motion";
    case RESP_STATUS_LOW_CONFIDENCE:
        return "low_confidence";
    case RESP_STATUS_VALID:
        return "valid";
    default:
        return "unknown";
    }
}
