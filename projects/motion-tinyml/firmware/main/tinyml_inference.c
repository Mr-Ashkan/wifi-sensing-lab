#include "tinyml_inference.h"

#include <float.h>
#include <math.h>

#include "model_data.h"

_Static_assert(TINYML_MODEL_FEATURE_COUNT == MOTION_FEATURE_COUNT,
               "Model and firmware feature counts differ");
_Static_assert(TINYML_MODEL_CLASS_COUNT == TINYML_CLASS_COUNT,
               "Model and firmware class counts differ");

const char *tinyml_class_name(tinyml_class_t class_id)
{
    switch (class_id) {
    case TINYML_CLASS_STILL:
        return "still";
    case TINYML_CLASS_WALKING:
        return "walking";
    case TINYML_CLASS_SITTING:
        return "sitting";
    case TINYML_CLASS_INTENSE:
        return "intense";
    default:
        return "unknown";
    }
}

const char *tinyml_model_description(void)
{
    return TINYML_MODEL_DESCRIPTION;
}

tinyml_prediction_t tinyml_predict(
    const float features[MOTION_FEATURE_COUNT])
{
    float normalized[TINYML_MODEL_FEATURE_COUNT];
    float hidden[TINYML_MODEL_HIDDEN_COUNT];
    float logits[TINYML_MODEL_CLASS_COUNT];
    tinyml_prediction_t prediction = {
        .class_id = TINYML_CLASS_STILL,
        .confidence = 0.0f,
        .probabilities = {0},
    };

    for (size_t i = 0; i < TINYML_MODEL_FEATURE_COUNT; ++i) {
        normalized[i] =
            (features[i] - TINYML_FEATURE_MEAN[i]) /
            TINYML_FEATURE_SCALE[i];
    }

    for (size_t hidden_index = 0;
         hidden_index < TINYML_MODEL_HIDDEN_COUNT;
         ++hidden_index) {
        float value = TINYML_HIDDEN_BIAS[hidden_index];
        for (size_t feature_index = 0;
             feature_index < TINYML_MODEL_FEATURE_COUNT;
             ++feature_index) {
            value +=
                normalized[feature_index] *
                TINYML_HIDDEN_WEIGHTS[
                    feature_index * TINYML_MODEL_HIDDEN_COUNT +
                    hidden_index];
        }
        hidden[hidden_index] = fmaxf(0.0f, value);
    }

    float maximum_logit = -FLT_MAX;
    for (size_t class_index = 0;
         class_index < TINYML_MODEL_CLASS_COUNT;
         ++class_index) {
        float value = TINYML_OUTPUT_BIAS[class_index];
        for (size_t hidden_index = 0;
             hidden_index < TINYML_MODEL_HIDDEN_COUNT;
             ++hidden_index) {
            value +=
                hidden[hidden_index] *
                TINYML_OUTPUT_WEIGHTS[
                    hidden_index * TINYML_MODEL_CLASS_COUNT +
                    class_index];
        }
        logits[class_index] = value;
        maximum_logit = fmaxf(maximum_logit, value);
    }

    float probability_sum = 0.0f;
    for (size_t class_index = 0;
         class_index < TINYML_MODEL_CLASS_COUNT;
         ++class_index) {
        prediction.probabilities[class_index] =
            expf(logits[class_index] - maximum_logit);
        probability_sum += prediction.probabilities[class_index];
    }

    for (size_t class_index = 0;
         class_index < TINYML_MODEL_CLASS_COUNT;
         ++class_index) {
        prediction.probabilities[class_index] /= probability_sum;
        if (prediction.probabilities[class_index] >
            prediction.confidence) {
            prediction.confidence =
                prediction.probabilities[class_index];
            prediction.class_id = (tinyml_class_t)class_index;
        }
    }

    return prediction;
}
