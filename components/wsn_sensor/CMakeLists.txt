idf_component_register(SRCS "wsn_sensor.c"
                       INCLUDE_DIRS "include"
                       REQUIRES driver esp_timer esp_rom freertos log wsn_protocol)
