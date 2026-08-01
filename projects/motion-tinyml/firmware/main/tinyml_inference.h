#pragma once

#include "feature_window.h"

typedef enum {
    TINYML_CLASS_STILL = 0,
    TINYML_CLASS_WALKING,
    TINYML_CLASS_SITTING,
    TINYML_CLASS_INTENSE,
    TINYML_CLASS_COUNT,
} tinyml_class_t;

typedef struct {
    tinyml_class_t class_id;
    float confidence;
    float probabilities[TINYML_CLASS_COUNT];
} tinyml_prediction_t;

tinyml_prediction_t tinyml_predict(
    const float features[MOTION_FEATURE_COUNT]);
const char *tinyml_class_name(tinyml_class_t class_id);
const char *tinyml_model_description(void);
