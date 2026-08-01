idf_component_register(
    SRCS
        "app_main.c"
        "respiration_estimator.c"
    INCLUDE_DIRS "."
    REQUIRES
        esp_event
        esp_netif
        esp_timer
        esp_wifi
        lwip
        nvs_flash
)
