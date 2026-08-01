#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"

#include "esp_err.h"
#include "esp_event.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "esp_wifi_sensing.h"
#include "nvs_flash.h"

#define WIFI_CONNECTED_BIT BIT0
#define JSON_BUFFER_SIZE 768

static const char *TAG = "room_node";
static EventGroupHandle_t s_wifi_event_group;
static esp_wifi_sensing_fsm_handle_t s_sensing_fsm;
static uint8_t s_router_bssid[6];
static float s_jitter_threshold = 0.0f;
static uint32_t s_sequence;
static char s_boot_id[17];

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
        ESP_LOGW(TAG, "Wi-Fi disconnected; reconnecting");
        ESP_ERROR_CHECK_WITHOUT_ABORT(esp_wifi_connect());
    } else if (event_base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
    }
}

static void wifi_connect(void)
{
    if (strlen(CONFIG_ROOM_NODE_WIFI_SSID) == 0) {
        ESP_LOGE(TAG, "Configure the 2.4 GHz Wi-Fi SSID in menuconfig");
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
            CONFIG_ROOM_NODE_WIFI_SSID,
            sizeof(wifi_config.sta.ssid));
    strlcpy((char *)wifi_config.sta.password,
            CONFIG_ROOM_NODE_WIFI_PASSWORD,
            sizeof(wifi_config.sta.password));
    wifi_config.sta.pmf_cfg.capable = true;
    wifi_config.sta.pmf_cfg.required = false;

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wifi_config));
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_LOGI(TAG, "Connecting to \"%s\"", CONFIG_ROOM_NODE_WIFI_SSID);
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
        CONFIG_ROOM_NODE_MOTION_SENSITIVITY_PERCENT / 100.0f;
    config.default_channel_config.presence_sensitivity =
        CONFIG_ROOM_NODE_PRESENCE_SENSITIVITY_PERCENT / 100.0f;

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
             "Leave \"%s\". Calibration starts in %d seconds.",
             CONFIG_ROOM_NODE_NAME,
             CONFIG_ROOM_NODE_CALIBRATION_COUNTDOWN_SEC);
    vTaskDelay(pdMS_TO_TICKS(
        CONFIG_ROOM_NODE_CALIBRATION_COUNTDOWN_SEC * 1000));

    esp_err_t error =
        esp_wifi_sensing_fsm_train_start(s_sensing_fsm, s_router_bssid);
    if (error != ESP_OK) {
        ESP_LOGW(TAG, "Calibration start failed: %s",
                 esp_err_to_name(error));
        return;
    }

    ESP_LOGW(TAG,
             "Keep the room empty for %d seconds",
             CONFIG_ROOM_NODE_CALIBRATION_DURATION_SEC);
    vTaskDelay(pdMS_TO_TICKS(
        CONFIG_ROOM_NODE_CALIBRATION_DURATION_SEC * 1000));

    float wander_threshold = 0.0f;
    error = esp_wifi_sensing_fsm_train_stop(s_sensing_fsm,
                                             s_router_bssid,
                                             &wander_threshold,
                                             &s_jitter_threshold);
    if (error == ESP_OK) {
        ESP_LOGI(TAG,
                 "Calibration complete: wander=%.4f jitter=%.4f",
                 wander_threshold,
                 s_jitter_threshold);
    } else {
        s_jitter_threshold = 0.0f;
        ESP_LOGW(TAG, "Calibration stop failed: %s",
                 esp_err_to_name(error));
    }
}

static bool append_json_escaped(char *destination,
                                size_t destination_size,
                                const char *source)
{
    size_t output = 0;
    for (size_t input = 0; source[input] != '\0'; ++input) {
        const unsigned char value = (unsigned char)source[input];
        const char *escape = NULL;
        if (value == '"' || value == '\\') {
            escape = value == '"' ? "\\\"" : "\\\\";
        } else if (value == '\n') {
            escape = "\\n";
        } else if (value == '\r') {
            escape = "\\r";
        } else if (value < 0x20) {
            return false;
        }

        if (escape != NULL) {
            if (output + 2 >= destination_size) {
                return false;
            }
            destination[output++] = escape[0];
            destination[output++] = escape[1];
        } else {
            if (output + 1 >= destination_size) {
                return false;
            }
            destination[output++] = (char)value;
        }
    }
    destination[output] = '\0';
    return true;
}

static esp_err_t send_telemetry(bool occupied,
                                const char *motion,
                                float confidence,
                                int rssi)
{
    char escaped_name[192];
    if (!append_json_escaped(escaped_name,
                             sizeof(escaped_name),
                             CONFIG_ROOM_NODE_NAME)) {
        ESP_LOGE(TAG, "Room name cannot be encoded");
        return ESP_ERR_INVALID_ARG;
    }

    char payload[JSON_BUFFER_SIZE];
    const int length = snprintf(
        payload,
        sizeof(payload),
        "{\"node_id\":\"%s\",\"room_name\":\"%s\","
        "\"boot_id\":\"%s\",\"sequence\":%lu,"
        "\"occupied\":%s,\"motion\":\"%s\","
        "\"confidence\":%.3f,\"rssi\":%d,"
        "\"uptime_ms\":%lld,\"firmware\":\"multi-room-1.0.0\"}",
        CONFIG_ROOM_NODE_ID,
        escaped_name,
        s_boot_id,
        (unsigned long)s_sequence,
        occupied ? "true" : "false",
        motion,
        (double)confidence,
        rssi,
        (long long)(esp_timer_get_time() / 1000));
    if (length < 0 || (size_t)length >= sizeof(payload)) {
        return ESP_ERR_INVALID_SIZE;
    }

    const esp_http_client_config_t config = {
        .url = CONFIG_ROOM_NODE_SERVER_URL,
        .timeout_ms = 4000,
        .user_agent = "wifi-sensing-room-node/1.0",
    };
    esp_http_client_handle_t client = esp_http_client_init(&config);
    if (client == NULL) {
        return ESP_ERR_NO_MEM;
    }

    esp_http_client_set_method(client, HTTP_METHOD_POST);
    esp_http_client_set_header(client, "Content-Type", "application/json");
    esp_http_client_set_header(client, "X-API-Key",
                               CONFIG_ROOM_NODE_API_KEY);
    esp_http_client_set_post_field(client, payload, length);

    esp_err_t error = esp_http_client_perform(client);
    if (error == ESP_OK) {
        const int status = esp_http_client_get_status_code(client);
        if (status < 200 || status >= 300) {
            ESP_LOGW(TAG, "Server rejected telemetry with HTTP %d", status);
            error = ESP_FAIL;
        }
    } else {
        ESP_LOGW(TAG, "Telemetry failed: %s", esp_err_to_name(error));
    }

    esp_http_client_cleanup(client);
    return error;
}

static void monitor_and_report(void)
{
    int64_t last_active_ms = 0;
    TickType_t last_wake = xTaskGetTickCount();

    while (true) {
        const int64_t now_ms = esp_timer_get_time() / 1000;
        esp_wifi_sensing_fsm_channel_diag_t diagnostics = {0};
        esp_wifi_sensing_fsm_state_t state =
            ESP_WIFI_SENSING_FSM_STATE_INACTIVE;

        const esp_err_t state_error = esp_wifi_sensing_fsm_get_state(
            s_sensing_fsm, s_router_bssid, &state);
        const esp_err_t diagnostics_error =
            esp_wifi_sensing_fsm_get_channel_diag(
                s_sensing_fsm, s_router_bssid, &diagnostics);
        const bool valid = state_error == ESP_OK &&
                           diagnostics_error == ESP_OK &&
                           isfinite(diagnostics.jitter_value);
        const bool active =
            valid && state == ESP_WIFI_SENSING_FSM_STATE_ACTIVE;
        if (active) {
            last_active_ms = now_ms;
        }

        const bool occupied =
            last_active_ms > 0 &&
            now_ms - last_active_ms <=
                (int64_t)CONFIG_ROOM_NODE_OCCUPANCY_HOLD_SEC * 1000;

        const float ratio =
            valid && s_jitter_threshold > 0.0001f
                ? fabsf(diagnostics.jitter_value) / s_jitter_threshold
                : (active ? 1.0f : 0.0f);
        const char *motion =
            active ? (ratio >= 2.5f ? "intense" : "active") : "still";
        float confidence = active ? 0.55f + fminf(ratio, 4.0f) * 0.1f
                                  : 0.75f;
        confidence = fminf(confidence, 0.99f);

        wifi_ap_record_t ap_info = {0};
        const int rssi = esp_wifi_sta_get_ap_info(&ap_info) == ESP_OK
                             ? ap_info.rssi
                             : -127;

        if ((xEventGroupGetBits(s_wifi_event_group) &
             WIFI_CONNECTED_BIT) != 0) {
            const esp_err_t error =
                send_telemetry(occupied, motion, confidence, rssi);
            ESP_LOGI(TAG,
                     "seq=%lu occupied=%s motion=%s confidence=%.2f "
                     "rssi=%d sent=%s",
                     (unsigned long)s_sequence,
                     occupied ? "yes" : "no",
                     motion,
                     (double)confidence,
                     rssi,
                     error == ESP_OK ? "yes" : "no");
            if (error == ESP_OK) {
                ++s_sequence;
            }
        }

        vTaskDelayUntil(
            &last_wake,
            pdMS_TO_TICKS(CONFIG_ROOM_NODE_REPORT_INTERVAL_MS));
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

    if (strlen(CONFIG_ROOM_NODE_API_KEY) == 0 ||
        strlen(CONFIG_ROOM_NODE_ID) == 0) {
        ESP_LOGE(TAG, "Configure node ID and API key in menuconfig");
        ESP_ERROR_CHECK(ESP_ERR_INVALID_ARG);
    }

    uint8_t mac[6];
    ESP_ERROR_CHECK(esp_read_mac(mac, ESP_MAC_WIFI_STA));
    snprintf(s_boot_id,
             sizeof(s_boot_id),
             "%02x%02x%02x%02x%08lx",
             mac[2], mac[3], mac[4], mac[5],
             (unsigned long)esp_random());

    ESP_LOGI(TAG, "Starting node=%s room=\"%s\" boot=%s",
             CONFIG_ROOM_NODE_ID, CONFIG_ROOM_NODE_NAME, s_boot_id);
    wifi_connect();
    sensing_start();
    calibrate_empty_room();
    monitor_and_report();
}
