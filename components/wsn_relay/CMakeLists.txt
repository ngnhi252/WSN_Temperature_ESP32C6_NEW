idf_component_register(SRCS "wsn_relay.c"
                       INCLUDE_DIRS "include"
                       REQUIRES freertos log esp_timer wsn_protocol wsn_topology wsn_zb)
