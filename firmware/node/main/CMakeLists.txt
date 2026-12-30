idf_component_register(SRCS "main.c"
                       INCLUDE_DIRS "."
                       REQUIRES esp_timer esp_hw_support freertos log wsn_protocol wsn_cfg wsn_topology wsn_alarm wsn_sensor wsn_zb wsn_relay)
