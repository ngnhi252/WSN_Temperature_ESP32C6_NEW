/* Firmware chung cho N, N1, N2, N1.1, N2.1. Khac nhau chi o file cfg/<nut>.defaults. */
#include <stdint.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "sdkconfig.h"
#include "wsn_protocol.h"
#include "wsn_topology.h"
#include "wsn_alarm.h"
#include "wsn_sensor.h"
#include "wsn_zb.h"
#include "wsn_relay.h"

static const char *TAG = "WSN_NODE";

#define ALARM_HYST_C    1.0f    /* DHT11 phan giai 1 C */
#define VBAT_NOT_MEASURED 0     /* Chua do pin: gui vbat = 0 */

void app_main(void)
{
    const wsn_node_info_t *me = wsn_topo_get(CONFIG_WSN_NODE_ID);
    if (me == NULL || me->role == WSN_ROLE_COORDINATOR) {
        ESP_LOGE(TAG, "WSN_NODE_ID=%d khong phai nut cam bien", CONFIG_WSN_NODE_ID);
        return;
    }

    /* Cha la GW thi dia chi luon la 0x0000, con lai lay tu cau hinh */
    uint16_t parent = WSN_COORDINATOR_SHORT_ADDR;
    if (me->parent_id != WSN_ID_GW) {
        parent = CONFIG_WSN_PARENT_ADDR;
        if (parent == WSN_COORDINATOR_SHORT_ADDR) {
            ESP_LOGE(TAG, "%s: chua dien dia chi cua %s vao CONFIG_WSN_PARENT_ADDR",
                     me->name, wsn_topo_name(me->parent_id));
            return;
        }
    }
    ESP_LOGI(TAG, "Nut %s (id=%u), cha %s = 0x%04x, chu ky %u s",
             me->name, me->id, wsn_topo_name(me->parent_id), parent, me->period_s);

    wsn_zb_config_t zb = { .role = me->role, .on_rx = NULL };
    if (wsn_topo_has_children(me->id)) {
        wsn_relay_start(me->id, parent);    /* phai co hang doi truoc khi Zigbee chay */
        zb.on_rx = wsn_relay_on_rx;
    }
    wsn_sensor_init(CONFIG_WSN_DHT_GPIO);
    wsn_zb_start(&zb);

    vTaskDelay(pdMS_TO_TICKS(6000));        /* cho DHT11 on dinh va Zigbee vao mang */
    wsn_sensor_probe();

    wsn_alarm_t alarm;
    wsn_alarm_init(&alarm, me->temp_low_c, me->temp_high_c, ALARM_HYST_C);
    uint16_t seq = 0;

    TickType_t last_wake = xTaskGetTickCount();
    while (1) {
        /* vTaskDelayUntil: chu ky khong bi troi them thoi gian doc cam bien */
        vTaskDelayUntil(&last_wake, pdMS_TO_TICKS((uint32_t)me->period_s * 1000));
        if (!wsn_zb_is_joined()) {
            continue;
        }

        wsn_sensor_sample_t s = {0};
        wsn_sensor_status_t st = wsn_sensor_read(&s);
        if (st == WSN_SENSOR_OK) {
            wsn_alarm_update(&alarm, s.temp_c);   /* loi cam bien thi giu trang thai cu */
        }

        wsn_pkt_t pkt;
        wsn_pkt_make(&pkt, me->id, seq++, (uint32_t)(esp_timer_get_time() / 1000),
                     VBAT_NOT_MEASURED, (uint8_t)st, s.temp_c, alarm.active);
        uint8_t tsn = wsn_zb_send(parent, &pkt);
        ESP_LOGI(TAG, "SEND %s -> %s | seq=%u, temp=%.1f, flags=0x%02X, tsn=%u",
                 me->name, wsn_topo_name(me->parent_id), pkt.seq, s.temp_c, pkt.flags, tsn);
    }
}
