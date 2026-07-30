idf_component_register(
    SRCS "app_main.c"
    INCLUDE_DIRS "."
    REQUIRES
        driver
        esp_event
        esp_http_client
        esp_netif
        esp_timer
        esp_wifi
        esp_wifi_sensing
        nvs_flash
)
