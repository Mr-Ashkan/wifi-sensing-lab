#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/queue.h"
#include "freertos/task.h"

#include "esp_err.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "lwip/inet.h"
#include "lwip/ip_addr.h"
#include "ping/ping_sock.h"
#include "nvs.h"
#include "nvs_flash.h"

#include "respiration_estimator.h"

#define WIFI_CONNECTED_BIT BIT0
#define CSI_QUEUE_LENGTH 128
#define WIFI_SSID_MAX_LENGTH 32
#define WIFI_PASSWORD_MAX_LENGTH 64

typedef struct {
    uint32_t mean_power;
} csi_power_sample_t;

static const char *TAG = "respiration";
static EventGroupHandle_t s_wifi_event_group;
static QueueHandle_t s_csi_queue;
static esp_ping_handle_t s_ping_handle;
static uint8_t s_router_bssid[6];
static char s_wifi_ssid[WIFI_SSID_MAX_LENGTH + 1];
static char s_wifi_password[WIFI_PASSWORD_MAX_LENGTH + 1];
static volatile uint32_t s_packets_received;
static volatile uint32_t s_packets_dropped;
static respiration_estimator_t s_estimator;

static void trim_line(char *line)
{
    const size_t length = strlen(line);
    size_t end = length;
    while (end > 0 && (line[end - 1] == '\n' || line[end - 1] == '\r')) {
        --end;
    }
    line[end] = '\0';
}

static bool read_serial_line(const char *prompt, char *output, size_t size)
{
    printf("%s", prompt);
    fflush(stdout);
    if (fgets(output, (int)size, stdin) == NULL) {
        return false;
    }
    trim_line(output);
    return true;
}

static esp_err_t save_credentials(const char *ssid, const char *password)
{
    nvs_handle_t handle;
    esp_err_t error = nvs_open("wifi_cfg", NVS_READWRITE, &handle);
    if (error != ESP_OK) {
        return error;
    }
    error = nvs_set_str(handle, "ssid", ssid);
    if (error == ESP_OK) {
        error = nvs_set_str(handle, "password", password);
    }
    if (error == ESP_OK) {
        error = nvs_commit(handle);
    }
    nvs_close(handle);
    return error;
}

static bool load_saved_credentials(void)
{
    nvs_handle_t handle;
    if (nvs_open("wifi_cfg", NVS_READONLY, &handle) != ESP_OK) {
        return false;
    }

    size_t ssid_size = sizeof(s_wifi_ssid);
    size_t password_size = sizeof(s_wifi_password);
    const esp_err_t ssid_error =
        nvs_get_str(handle, "ssid", s_wifi_ssid, &ssid_size);
    const esp_err_t password_error =
        nvs_get_str(handle, "password", s_wifi_password, &password_size);
    nvs_close(handle);
    return ssid_error == ESP_OK && password_error == ESP_OK &&
           s_wifi_ssid[0] != '\0';
}

static void load_or_request_credentials(void)
{
    if (load_saved_credentials()) {
        ESP_LOGI(TAG, "Using Wi-Fi credentials stored in NVS");
        return;
    }

    if (strlen(CONFIG_RESP_WIFI_SSID) > 0) {
        strlcpy(s_wifi_ssid, CONFIG_RESP_WIFI_SSID, sizeof(s_wifi_ssid));
        strlcpy(s_wifi_password,
                CONFIG_RESP_WIFI_PASSWORD,
                sizeof(s_wifi_password));
        ESP_LOGI(TAG, "Using build-time Wi-Fi credentials");
        return;
    }

    ESP_LOGW(TAG, "No Wi-Fi credentials are stored");
    printf("WIFI_SETUP_REQUIRED\n");
    printf("Enter credentials in this serial terminal. The password is not "
           "printed by the firmware.\n");
    while (!read_serial_line("SSID> ", s_wifi_ssid, sizeof(s_wifi_ssid)) ||
           s_wifi_ssid[0] == '\0') {
        printf("SSID cannot be empty.\n");
    }
    if (!read_serial_line("PASSWORD> ",
                          s_wifi_password,
                          sizeof(s_wifi_password))) {
        ESP_ERROR_CHECK(ESP_FAIL);
    }
    ESP_ERROR_CHECK(save_credentials(s_wifi_ssid, s_wifi_password));
    printf("WIFI_SETUP_SAVED\n");
}

static void clear_saved_credentials(void)
{
    nvs_handle_t handle;
    if (nvs_open("wifi_cfg", NVS_READWRITE, &handle) == ESP_OK) {
        ESP_ERROR_CHECK_WITHOUT_ABORT(nvs_erase_all(handle));
        ESP_ERROR_CHECK_WITHOUT_ABORT(nvs_commit(handle));
        nvs_close(handle);
    }
}

static void serial_command_task(void *argument)
{
    (void)argument;
    char command[32];
    while (true) {
        if (fgets(command, sizeof(command), stdin) == NULL) {
            vTaskDelay(pdMS_TO_TICKS(250));
            continue;
        }
        trim_line(command);
        if (strcmp(command, "wifi-clear") == 0) {
            printf("WIFI_CONFIG_CLEARED\n");
            clear_saved_credentials();
            fflush(stdout);
            vTaskDelay(pdMS_TO_TICKS(200));
            esp_restart();
        } else if (strcmp(command, "status") == 0) {
            printf("RESP_STATUS,packets=%lu,dropped=%lu,ssid=%s\n",
                   (unsigned long)s_packets_received,
                   (unsigned long)s_packets_dropped,
                   s_wifi_ssid);
        } else if (strcmp(command, "help") == 0) {
            printf("Commands: status | wifi-clear | help\n");
        } else if (command[0] != '\0') {
            printf("Unknown command. Type help.\n");
        }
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
        ESP_LOGW(TAG, "Wi-Fi disconnected; reconnecting");
        ESP_ERROR_CHECK_WITHOUT_ABORT(esp_wifi_connect());
    } else if (event_base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
    }
}

static void wifi_connect(void)
{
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

    wifi_config_t config = {0};
    strlcpy((char *)config.sta.ssid,
            s_wifi_ssid,
            sizeof(config.sta.ssid));
    strlcpy((char *)config.sta.password,
            s_wifi_password,
            sizeof(config.sta.password));
    config.sta.threshold.authmode =
        s_wifi_password[0] == '\0' ? WIFI_AUTH_OPEN : WIFI_AUTH_WPA2_PSK;
    config.sta.pmf_cfg.capable = true;
    config.sta.pmf_cfg.required = false;

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &config));
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_LOGI(TAG, "Connecting to 2.4 GHz Wi-Fi \"%s\"", s_wifi_ssid);
    xEventGroupWaitBits(s_wifi_event_group,
                        WIFI_CONNECTED_BIT,
                        pdFALSE,
                        pdTRUE,
                        portMAX_DELAY);
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
}

static void csi_receive_callback(void *context, wifi_csi_info_t *info)
{
    (void)context;
    if (info == NULL || info->buf == NULL || info->len < 8 ||
        info->rx_ctrl.rx_state != 0 ||
        memcmp(info->mac, s_router_bssid, sizeof(s_router_bssid)) != 0) {
        return;
    }

    size_t offset = info->first_word_invalid ? 4U : 0U;
    uint64_t total_power = 0;
    uint32_t pairs = 0;
    for (size_t index = offset; index + 1U < info->len; index += 2U) {
        const int32_t imaginary = info->buf[index];
        const int32_t real = info->buf[index + 1U];
        total_power += (uint32_t)(real * real + imaginary * imaginary);
        ++pairs;
    }
    if (pairs == 0) {
        return;
    }

    const csi_power_sample_t sample = {
        .mean_power = (uint32_t)(total_power / pairs),
    };
    ++s_packets_received;
    if (xQueueSend(s_csi_queue, &sample, 0) != pdTRUE) {
        ++s_packets_dropped;
    }
}

static void start_csi(void)
{
    wifi_ap_record_t access_point = {0};
    ESP_ERROR_CHECK(esp_wifi_sta_get_ap_info(&access_point));
    memcpy(s_router_bssid, access_point.bssid, sizeof(s_router_bssid));

    const wifi_csi_config_t config = {
        .lltf_en = true,
        .htltf_en = false,
        .stbc_htltf2_en = false,
        .ltf_merge_en = true,
        .channel_filter_en = true,
        .manu_scale = false,
        .shift = 0,
        .dump_ack_en = false,
    };
    ESP_ERROR_CHECK(esp_wifi_set_csi_config(&config));
    ESP_ERROR_CHECK(esp_wifi_set_csi_rx_cb(csi_receive_callback, NULL));
    ESP_ERROR_CHECK(esp_wifi_set_csi(true));
    ESP_LOGI(TAG,
             "CSI enabled for router " MACSTR " channel=%u RSSI=%d dBm",
             MAC2STR(s_router_bssid),
             access_point.primary,
             access_point.rssi);
}

static void start_router_ping(void)
{
    esp_netif_t *netif = esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
    esp_netif_ip_info_t ip_info = {0};
    ESP_ERROR_CHECK(esp_netif_get_ip_info(netif, &ip_info));

    esp_ping_config_t config = ESP_PING_DEFAULT_CONFIG();
    config.count = 0;
    config.interval_ms = CONFIG_RESP_PING_INTERVAL_MS;
    config.timeout_ms = 1000;
    config.data_size = 1;
    config.task_stack_size = 3072;
    config.target_addr.type = ESP_IPADDR_TYPE_V4;
    config.target_addr.u_addr.ip4.addr = ip4_addr_get_u32(&ip_info.gw);

    const esp_ping_callbacks_t callbacks = {0};
    ESP_ERROR_CHECK(esp_ping_new_session(&config, &callbacks, &s_ping_handle));
    ESP_ERROR_CHECK(esp_ping_start(s_ping_handle));
    ESP_LOGI(TAG,
             "Pinging router " IPSTR " every %d ms",
             IP2STR(&ip_info.gw),
             CONFIG_RESP_PING_INTERVAL_MS);
}

static void sampling_task(void *argument)
{
    (void)argument;
    const TickType_t sample_ticks = pdMS_TO_TICKS(
        1000 / RESP_ESTIMATOR_SAMPLE_HZ);
    TickType_t last_wake = xTaskGetTickCount();
    int output_counter = 0;

    while (true) {
        csi_power_sample_t sample;
        uint64_t power_sum = 0;
        uint32_t packet_count = 0;
        while (xQueueReceive(s_csi_queue, &sample, 0) == pdTRUE) {
            power_sum += sample.mean_power;
            ++packet_count;
        }

        const bool valid = packet_count > 0;
        const float log_power = valid
                                    ? logf((float)power_sum /
                                               (float)packet_count +
                                           1.0f)
                                    : 0.0f;
        respiration_estimator_add(&s_estimator, log_power, valid);

        ++output_counter;
        if (output_counter >=
            CONFIG_RESP_OUTPUT_INTERVAL_SECONDS *
                RESP_ESTIMATOR_SAMPLE_HZ) {
            output_counter = 0;
            const respiration_result_t result =
                respiration_estimator_calculate(&s_estimator);
            printf("RESP,{\"status\":\"%s\",\"bpm\":%.1f,"
                   "\"confidence\":%.3f,\"coverage\":%.3f,"
                   "\"motion\":%.3f,\"samples\":%u,"
                   "\"packets\":%lu,\"dropped\":%lu}\n",
                   respiration_status_name(result.status),
                   (double)result.bpm,
                   (double)result.confidence,
                   (double)result.coverage,
                   (double)result.motion_score,
                   (unsigned)result.samples,
                   (unsigned long)s_packets_received,
                   (unsigned long)s_packets_dropped);
            fflush(stdout);
        }

        vTaskDelayUntil(&last_wake, sample_ticks);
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

    if (CONFIG_RESP_MIN_BPM >= CONFIG_RESP_MAX_BPM) {
        ESP_LOGE(TAG, "RESP_MIN_BPM must be lower than RESP_MAX_BPM");
        ESP_ERROR_CHECK(ESP_ERR_INVALID_ARG);
    }

    printf("\nWi-Fi CSI respiration experiment\n");
    printf("NON-MEDICAL: never use this output for diagnosis, alarms, or "
           "treatment decisions.\n");
    load_or_request_credentials();
    wifi_connect();

    s_csi_queue = xQueueCreate(CSI_QUEUE_LENGTH,
                               sizeof(csi_power_sample_t));
    if (s_csi_queue == NULL) {
        ESP_ERROR_CHECK(ESP_ERR_NO_MEM);
    }

    respiration_estimator_init(
        &s_estimator,
        CONFIG_RESP_WINDOW_SECONDS,
        CONFIG_RESP_MIN_BPM,
        CONFIG_RESP_MAX_BPM,
        CONFIG_RESP_MIN_CONFIDENCE_PERCENT / 100.0f,
        CONFIG_RESP_MIN_COVERAGE_PERCENT / 100.0f,
        CONFIG_RESP_MOTION_REJECT_PERCENT / 100.0f);

    start_csi();
    start_router_ping();
    if (xTaskCreate(sampling_task,
                    "respiration_sampling",
                    8192,
                    NULL,
                    5,
                    NULL) != pdPASS) {
        ESP_ERROR_CHECK(ESP_ERR_NO_MEM);
    }
    if (xTaskCreate(serial_command_task,
                    "respiration_console",
                    3072,
                    NULL,
                    3,
                    NULL) != pdPASS) {
        ESP_ERROR_CHECK(ESP_ERR_NO_MEM);
    }

    ESP_LOGI(TAG,
             "Monitoring started: window=%ds range=%d-%d bpm output=%ds",
             CONFIG_RESP_WINDOW_SECONDS,
             CONFIG_RESP_MIN_BPM,
             CONFIG_RESP_MAX_BPM,
             CONFIG_RESP_OUTPUT_INTERVAL_SECONDS);
}
