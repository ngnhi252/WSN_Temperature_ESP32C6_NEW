idf_component_register(SRCS "wsn_zb.c"
                       INCLUDE_DIRS "include"
                       REQUIRES nvs_flash freertos log ieee802154 wsn_protocol wsn_topology)

idf_component_get_property(zigbee_lib espressif__esp-zigbee-lib COMPONENT_LIB)
target_link_libraries(${COMPONENT_LIB} PUBLIC ${zigbee_lib})