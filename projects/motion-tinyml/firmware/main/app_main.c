#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"

#include "driver/gpio.h"
#include "driver/uart.h"
#include "esp_err.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "esp_wifi_sensing.h"
#include "nvs_flash.h"

#include "feature_window.h"
#include "tinyml_inference.h"

#define WIFI_CONNECTED_BIT BIT0
#define COMMAND_BUFFER_SIZE 64

static const char *TAG = "motion_tinyml";
static EventGroupHandle_t s_wifi_event_group;
static esp_wifi_sensing_fsm_handle_t s_sensing_fsm;
static uint8_t s_router_bssid[6];
static volatile int s_capture_class = -1;

static void led_set(bool on)
{
#ifdef CONFIG_MOTION_ML_LED_ACTIVE_LOW
    const int on_level = 0;
#else
    const int on_level = 1;
#endif
    gpio_set_level(CONFIG_MOTION_ML_LED_GPIO, on ? on_level : !on_level);
}

static void led_init(void)
{
    const gpio_config_t config = {
        .pin_bit_mask = 1ULL << CONFIG_MOTION_ML_LED_GPIO,
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&config));
    led_set(false);
}

static int class_id_from_name(const char *name)
{
    for (int class_id = 0; class_id < TINYML_CLASS_COUNT; ++class_id) {
        if (strcmp(name, tinyml_class_name((tinyml_class_t)class_id)) == 0) {
            return class_id;
        }
    }
    return -1;
}

static void print_command_help(void)
{
    printf("MLHELP,label still|walking|sitting|intense|off,status,help\n");
    fflush(stdout);
}

static void handle_serial_command(char *command)
{
    if (strcmp(command, "help") == 0) {
        print_command_help();
        return;
    }

    if (strcmp(command, "status") == 0) {
        const int capture_class = s_capture_class;
        printf("MLSTATUS,capture=%s,model=%s\n",
               capture_class >= 0
                   ? tinyml_class_name((tinyml_class_t)capture_class)
                   : "off",
               tinyml_model_description());
        fflush(stdout);
        return;
    }

    if (strncmp(command, "label ", 6) == 0) {
        const char *name = command + 6;
        if (strcmp(name, "off") == 0) {
            s_capture_class = -1;
            printf("MLACK,label,off\n");
            fflush(stdout);
            return;
        }

        const int class_id = class_id_from_name(name);
        if (class_id >= 0) {
            s_capture_class = class_id;
            printf("MLACK,label,%s\n", name);
            fflush(stdout);
            return;
        }
    }

    printf("MLERROR,unknown_command,%s\n", command);
    print_command_help();
}

static void serial_command_task(void *argument)
{
    (void)argument;
    char command[COMMAND_BUFFER_SIZE] = {0};
    size_t length = 0;

    while (true) {
        uint8_t byte = 0;
        const int bytes_read = uart_read_bytes(
            UART_NUM_0, &byte, 1, pdMS_TO_TICKS(100));
        if (bytes_read <= 0) {
            continue;
        }

        if (byte == '\r') {
            continue;
        }

        if (byte == '\n') {
            if (length > 0) {
                command[length] = '\0';
                handle_serial_command(command);
                length = 0;
            }
            continue;
        }

        if ((byte == '\b' || byte == 0x7f) && length > 0) {
            length--;
            continue;
        }

        if (byte >= 32 && byte <= 126 &&
            length < sizeof(command) - 1) {
            command[length++] = (char)byte;
        }
    }
}

static void serial_commands_init(void)
{
    const esp_err_t error = uart_driver_install(
        UART_NUM_0, 2048, 0, 0, NULL, 0);
    if (error != ESP_OK && error != ESP_ERR_INVALID_STATE) {
        ESP_ERROR_CHECK(error);
    }

    const BaseType_t created = xTaskCreate(
        serial_command_task,
        "ml_serial",
        3072,
        NULL,
        4,
        NULL);
    if (created != pdPASS) {
        ESP_ERROR_CHECK(ESP_ERR_NO_MEM);
    }
}

static void wifi_event_handler(void *argument,
                               esp_event_base_t event_base,
                               int32_t event_id,
                               void *event_data)
{
    (void)argument;
    (void)event_data;

    if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_START) {
        ESP_ERROR_CHECK_WITHOUT_ABORT(esp_wifi_connect());
    } else if (event_base == WIFI_EVENT &&
               event_id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
        led_set(false);
        ESP_LOGW(TAG, "Wi-Fi disconnected; reconnecting");
        ESP_ERROR_CHECK_WITHOUT_ABORT(esp_wifi_connect());
    } else if (event_base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
    }
}

static void wifi_connect(void)
{
    if (strlen(CONFIG_MOTION_ML_WIFI_SSID) == 0) {
        ESP_LOGE(TAG,
                 "Wi-Fi SSID is empty. Configure "
                 "'WiFi Sensing Motion TinyML' in menuconfig.");
        ESP_ERROR_CHECK(ESP_ERR_INVALID_ARG);
    }

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    if (esp_netif_create_default_wifi_sta() == NULL) {
        ESP_ERROR_CHECK(ESP_ERR_NO_MEM);
    }

    const wifi_init_config_t init_config = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init_config));

    s_wifi_event_group = xEventGroupCreate();
    if (s_wifi_event_group == NULL) {
        ESP_ERROR_CHECK(ESP_ERR_NO_MEM);
    }

    ESP_ERROR_CHECK(esp_event_handler_register(
        WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_event_handler, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(
        IP_EVENT, IP_EVENT_STA_GOT_IP, wifi_event_handler, NULL));

    wifi_config_t wifi_config = {0};
    strlcpy((char *)wifi_config.sta.ssid,
            CONFIG_MOTION_ML_WIFI_SSID,
            sizeof(wifi_config.sta.ssid));
    strlcpy((char *)wifi_config.sta.password,
            CONFIG_MOTION_ML_WIFI_PASSWORD,
            sizeof(wifi_config.sta.password));
    wifi_config.sta.pmf_cfg.capable = true;
    wifi_config.sta.pmf_cfg.required = false;

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wifi_config));
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_LOGI(TAG, "Connecting to \"%s\"", CONFIG_MOTION_ML_WIFI_SSID);
    xEventGroupWaitBits(s_wifi_event_group,
                        WIFI_CONNECTED_BIT,
                        pdFALSE,
                        pdTRUE,
                        portMAX_DELAY);
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
}

static void sensing_start(void)
{
    wifi_ap_record_t ap_info = {0};
    ESP_ERROR_CHECK(esp_wifi_sta_get_ap_info(&ap_info));
    memcpy(s_router_bssid, ap_info.bssid, sizeof(s_router_bssid));

    esp_wifi_sensing_fsm_config_t config =
        DEFAULT_ESP_WIFI_SENSING_FSM_CONFIG();
    config.max_channel_num = 1;
    config.default_channel_config.sensitivity =
        CONFIG_MOTION_ML_MOTION_SENSITIVITY_PERCENT / 100.0f;
    config.default_channel_config.presence_sensitivity =
        CONFIG_MOTION_ML_PRESENCE_SENSITIVITY_PERCENT / 100.0f;

    ESP_ERROR_CHECK(
        esp_wifi_sensing_fsm_create(&config, &s_sensing_fsm));
    ESP_ERROR_CHECK(
        esp_wifi_sensing_fsm_add_channel(s_sensing_fsm, s_router_bssid));
    ESP_ERROR_CHECK(esp_wifi_sensing_fsm_control(
        s_sensing_fsm, ESP_WIFI_SENSING_FSM_CTRL_START, NULL));
    ESP_ERROR_CHECK(
        esp_wifi_sensing_fsm_ping_router_start(s_sensing_fsm));

    ESP_LOGI(TAG,
             "CSI peer " MACSTR " channel=%u RSSI=%d dBm",
             MAC2STR(s_router_bssid),
             ap_info.primary,
             ap_info.rssi);
}

static void calibrate_empty_room(void)
{
    ESP_LOGW(TAG,
             "Leave the room. Calibration starts in %d seconds.",
             CONFIG_MOTION_ML_CALIBRATION_COUNTDOWN_SEC);

    for (int remaining = CONFIG_MOTION_ML_CALIBRATION_COUNTDOWN_SEC;
         remaining > 0;
         --remaining) {
        led_set((remaining % 2) != 0);
        ESP_LOGI(TAG, "Leave room: %d s", remaining);
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
    led_set(false);

    esp_err_t error =
        esp_wifi_sensing_fsm_train_start(s_sensing_fsm, s_router_bssid);
    if (error != ESP_OK) {
        ESP_LOGW(TAG,
                 "Calibration start failed: %s",
                 esp_err_to_name(error));
        return;
    }

    ESP_LOGW(TAG,
             "Keep the room empty and still for %d seconds",
             CONFIG_MOTION_ML_CALIBRATION_DURATION_SEC);
    for (int remaining = CONFIG_MOTION_ML_CALIBRATION_DURATION_SEC;
         remaining > 0;
         --remaining) {
        led_set((remaining % 2) != 0);
        if (remaining % 5 == 0 || remaining <= 3) {
            ESP_LOGI(TAG, "Calibration: %d s", remaining);
        }
        vTaskDelay(pdMS_TO_TICKS(1000));
    }

    float wander_threshold = 0.0f;
    float jitter_threshold = 0.0f;
    error = esp_wifi_sensing_fsm_train_stop(s_sensing_fsm,
                                             s_router_bssid,
                                             &wander_threshold,
                                             &jitter_threshold);
    led_set(false);
    if (error == ESP_OK) {
        ESP_LOGI(TAG,
                 "Calibration complete: wander=%.4f jitter=%.4f",
                 wander_threshold,
                 jitter_threshold);
    } else {
        ESP_LOGW(TAG,
                 "Calibration stop failed: %s",
                 esp_err_to_name(error));
    }
}

static void print_training_row(
    tinyml_class_t capture_class,
    const float features[MOTION_FEATURE_COUNT])
{
    printf("MLDATA,%s", tinyml_class_name(capture_class));
    for (size_t index = 0; index < MOTION_FEATURE_COUNT; ++index) {
        printf(",%.7f", features[index]);
    }
    printf("\n");
    fflush(stdout);
}

static void monitor_motion(void)
{
    feature_window_t window;
    feature_window_init(&window, CONFIG_MOTION_ML_WINDOW_SAMPLES);

    ESP_LOGI(TAG,
             "TinyML monitoring started; model=%s",
             tinyml_model_description());
    print_command_help();

    while (true) {
        if ((xEventGroupGetBits(s_wifi_event_group) &
             WIFI_CONNECTED_BIT) == 0) {
            feature_window_reset(&window);
            vTaskDelay(pdMS_TO_TICKS(CONFIG_MOTION_ML_SAMPLE_PERIOD_MS));
            continue;
        }

        esp_wifi_sensing_fsm_channel_diag_t diagnostics = {0};
        esp_wifi_sensing_fsm_state_t state =
            ESP_WIFI_SENSING_FSM_STATE_INACTIVE;
        const esp_err_t state_error = esp_wifi_sensing_fsm_get_state(
            s_sensing_fsm, s_router_bssid, &state);
        const esp_err_t diagnostics_error =
            esp_wifi_sensing_fsm_get_channel_diag(
                s_sensing_fsm, s_router_bssid, &diagnostics);

        if (state_error != ESP_OK || diagnostics_error != ESP_OK ||
            !isfinite(diagnostics.jitter_value) ||
            !isfinite(diagnostics.wander_value)) {
            vTaskDelay(pdMS_TO_TICKS(CONFIG_MOTION_ML_SAMPLE_PERIOD_MS));
            continue;
        }

        float features[MOTION_FEATURE_COUNT] = {0};
        const bool motion_active =
            state == ESP_WIFI_SENSING_FSM_STATE_ACTIVE;
        if (!feature_window_add(&window,
                                diagnostics.jitter_value,
                                diagnostics.wander_value,
                                motion_active,
                                features)) {
            vTaskDelay(pdMS_TO_TICKS(CONFIG_MOTION_ML_SAMPLE_PERIOD_MS));
            continue;
        }

        const tinyml_prediction_t prediction = tinyml_predict(features);
        const bool accepted =
            prediction.confidence * 100.0f >=
            CONFIG_MOTION_ML_CONFIDENCE_PERCENT;
        const char *prediction_name =
            accepted ? tinyml_class_name(prediction.class_id) : "unknown";

        led_set(accepted && prediction.class_id != TINYML_CLASS_STILL);
        printf("MLPRED,%s,%.3f\n",
               prediction_name,
               prediction.confidence);
        fflush(stdout);

        const int capture_class = s_capture_class;
        if (capture_class >= 0 &&
            capture_class < TINYML_CLASS_COUNT) {
            print_training_row(
                (tinyml_class_t)capture_class, features);
        }

        vTaskDelay(pdMS_TO_TICKS(CONFIG_MOTION_ML_SAMPLE_PERIOD_MS));
    }
}

void app_main(void)
{
    esp_err_t error = nvs_flash_init();
    if (error == ESP_ERR_NVS_NO_FREE_PAGES ||
        error == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ESP_ERROR_CHECK(nvs_flash_init());
    } else {
        ESP_ERROR_CHECK(error);
    }

    led_init();
    serial_commands_init();
    wifi_connect();
    sensing_start();
    calibrate_empty_room();
    monitor_motion();
}
