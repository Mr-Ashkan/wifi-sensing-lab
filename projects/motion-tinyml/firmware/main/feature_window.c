#include "feature_window.h"

#include <float.h>
#include <math.h>
#include <string.h>

void feature_window_reset(feature_window_t *window)
{
    const size_t target_samples = window->target_samples;
    memset(window, 0, sizeof(*window));
    window->target_samples = target_samples;
    window->jitter_min = FLT_MAX;
    window->jitter_max = -FLT_MAX;
    window->wander_min = FLT_MAX;
    window->wander_max = -FLT_MAX;
}

void feature_window_init(feature_window_t *window, size_t target_samples)
{
    memset(window, 0, sizeof(*window));
    window->target_samples = target_samples;
    feature_window_reset(window);
}

bool feature_window_add(feature_window_t *window,
                        float jitter,
                        float wander,
                        bool motion_active,
                        float out_features[MOTION_FEATURE_COUNT])
{
    if (window == NULL || out_features == NULL ||
        window->target_samples < 2) {
        return false;
    }

    window->sample_count++;
    window->jitter_sum += jitter;
    window->jitter_square_sum += jitter * jitter;
    window->wander_sum += wander;
    window->wander_square_sum += wander * wander;
    window->jitter_min = fminf(window->jitter_min, jitter);
    window->jitter_max = fmaxf(window->jitter_max, jitter);
    window->wander_min = fminf(window->wander_min, wander);
    window->wander_max = fmaxf(window->wander_max, wander);

    if (motion_active) {
        window->active_count++;
    }

    if (window->has_previous) {
        window->jitter_delta_sum +=
            fabsf(jitter - window->previous_jitter);
        if (motion_active != window->previous_active) {
            window->state_transition_count++;
        }
    }

    window->previous_jitter = jitter;
    window->previous_active = motion_active;
    window->has_previous = true;

    if (window->sample_count < window->target_samples) {
        return false;
    }

    const float count = (float)window->sample_count;
    const float intervals = (float)(window->sample_count - 1);
    const float jitter_mean = window->jitter_sum / count;
    const float wander_mean = window->wander_sum / count;
    const float jitter_variance = fmaxf(
        0.0f,
        window->jitter_square_sum / count - jitter_mean * jitter_mean);
    const float wander_variance = fmaxf(
        0.0f,
        window->wander_square_sum / count - wander_mean * wander_mean);

    out_features[0] = jitter_mean;
    out_features[1] = sqrtf(jitter_variance);
    out_features[2] = window->jitter_max;
    out_features[3] = window->jitter_max - window->jitter_min;
    out_features[4] = window->jitter_delta_sum / intervals;
    out_features[5] = wander_mean;
    out_features[6] = sqrtf(wander_variance);
    out_features[7] = window->wander_max - window->wander_min;
    out_features[8] = (float)window->active_count / count;
    out_features[9] =
        (float)window->state_transition_count / intervals;

    feature_window_reset(window);
    return true;
}
