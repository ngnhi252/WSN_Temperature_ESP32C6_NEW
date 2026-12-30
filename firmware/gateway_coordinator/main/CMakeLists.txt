idf_component_register(
    SRCS "main.c"
    INCLUDE_DIRS "."
    REQUIRES nvs_flash espressif__esp-zigbee-lib wsn_protocol wsn_cfg wsn_topology wsn_zb
)