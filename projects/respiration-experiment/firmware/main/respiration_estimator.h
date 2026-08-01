#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* app_main also uses the standard MACSTR/MAC2STR logging helpers. */
#include "esp_mac.h"

#define RESP_ESTIMATOR_SAMPLE_HZ 10
#define RESP_ESTIMATOR_MAX_WINDOW_SECONDS 120
#define RESP_ESTIMATOR_MAX_SAMPLES \
    (RESP_ESTIMATOR_SAMPLE_HZ * RESP_ESTIMATOR_MAX_WINDOW_SECONDS)

typedef enum {
    RESP_STATUS_WARMING_UP = 0,
    RESP_STATUS_LOW_COVERAGE,
    RESP_STATUS_NO_SIGNAL,
    RESP_STATUS_MOTION,
    RESP_STATUS_LOW_CONFIDENCE,
    RESP_STATUS_VALID,
} respiration_status_t;

typedef struct {
    int window_seconds;
    int min_bpm;
    int max_bpm;
    float min_confidence;
    float min_coverage;
    float motion_reject;
    float values[RESP_ESTIMATOR_MAX_SAMPLES];
    uint8_t valid[RESP_ESTIMATOR_MAX_SAMPLES];
    size_t head;
    size_t count;
    float last_value;
} respiration_estimator_t;

typedef struct {
    respiration_status_t status;
    float bpm;
    float confidence;
    float coverage;
    float motion_score;
    size_t samples;
} respiration_result_t;

void respiration_estimator_init(respiration_estimator_t *estimator,
                                int window_seconds,
                                int min_bpm,
                                int max_bpm,
                                float min_confidence,
                                float min_coverage,
                                float motion_reject);

void respiration_estimator_add(respiration_estimator_t *estimator,
                               float csi_log_power,
                               bool valid);

respiration_result_t respiration_estimator_calculate(
    const respiration_estimator_t *estimator);

const char *respiration_status_name(respiration_status_t status);
