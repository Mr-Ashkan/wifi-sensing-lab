#pragma once

#include <stdbool.h>
#include <stddef.h>

#define MOTION_FEATURE_COUNT 10

typedef struct {
    size_t target_samples;
    size_t sample_count;
    float jitter_sum;
    float jitter_square_sum;
    float jitter_min;
    float jitter_max;
    float jitter_delta_sum;
    float previous_jitter;
    float wander_sum;
    float wander_square_sum;
    float wander_min;
    float wander_max;
    size_t active_count;
    size_t state_transition_count;
    bool previous_active;
    bool has_previous;
} feature_window_t;

void feature_window_init(feature_window_t *window, size_t target_samples);
void feature_window_reset(feature_window_t *window);

/*
 * Adds one CSI diagnostic sample. Returns true and fills out_features when a
 * complete window is ready. The accumulator resets itself after each window.
 */
bool feature_window_add(feature_window_t *window,
                        float jitter,
                        float wander,
                        bool motion_active,
                        float out_features[MOTION_FEATURE_COUNT]);
