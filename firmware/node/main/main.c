/* Firmware chung cho N, N1, N2, N1.1, N2.1. Khac nhau chi o file cfg/<nut>.defaults. */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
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
#define ACK_WAIT_MS     2000    /* Cho APP_ACK toi da 2 s, qua thi RTT = -1 */

/* APP_ACK cua chinh nut nay: seq va thoi diem nhan (esp_timer, us) */
typedef struct {
    uint16_t seq;
    int64_t  t_us;
} ack_evt_t;

static const wsn_node_info_t *s_me;
static bool s_is_relay;
static QueueHandle_t s_ack_queue;

/* Chay trong ngu canh stack Zigbee: ACK cua minh thi dua vao hang doi, con lai cho relay */
static void on_rx(const wsn_zb_rx_t *rx)
{
    if (rx->cmd == WSN_CMD_ACK && rx->ack.node_id == s_me->id) {
        ack_evt_t e = { .seq = rx->ack.seq, .t_us = esp_timer_get_time() };
        xQueueSend(s_ack_queue, &e, 0);
        return;
    }
    if (s_is_relay) {
        wsn_relay_on_rx(rx);
    }
}

/* Cho APP_ACK cua goi seq (gui luc t0_us) toi da ACK_WAIT_MS, in RTT_CSV,<ten>,<seq>,<rtt_ms> (-1 = qua han) */
static void wait_ack_print_rtt(uint16_t seq, int64_t t0_us)
{
    long rtt_ms = -1;
    ack_evt_t e;
    int64_t left_us;
    while ((left_us = t0_us + (int64_t)ACK_WAIT_MS * 1000 - esp_timer_get_time()) > 0 &&
           xQueueReceive(s_ack_queue, &e, pdMS_TO_TICKS(left_us / 1000) + 1) == pdTRUE) {
        if (e.seq == seq) {             /* ACK cua goi cu den muon thi bo qua */
            rtt_ms = (long)((e.t_us - t0_us) / 1000);
            break;
        }
    }
    printf("RTT_CSV,%s,%u,%ld\n", s_me->name, seq, rtt_ms);
}

void app_main(void)
{
    const wsn_node_info_t *me = wsn_topo_get(CONFIG_WSN_NODE_ID);
    s_me = me;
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

    s_ack_queue = xQueueCreate(4, sizeof(ack_evt_t));
    if (s_ack_queue == NULL) {
        ESP_LOGE(TAG, "Khong tao duoc hang doi ACK");
        abort();
    }
    s_is_relay = wsn_topo_has_children(me->id);
    if (s_is_relay) {
        wsn_relay_start(me->id, parent);    /* phai khoi tao truoc khi Zigbee chay */
    }
    wsn_zb_config_t zb = { .role = me->role, .on_rx = on_rx };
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
        xQueueReset(s_ack_queue);               /* bo ACK cu con sot */
        int64_t t0_us = esp_timer_get_time();
        uint8_t tsn = wsn_zb_send(parent, WSN_CMD_DATA, &pkt, sizeof(pkt));
        ESP_LOGI(TAG, "SEND %s -> %s | seq=%u, temp=%.1f, flags=0x%02X, tsn=%u",
                 me->name, wsn_topo_name(me->parent_id), pkt.seq, s.temp_c, pkt.flags, tsn);
        wait_ack_print_rtt(pkt.seq, t0_us);
    }
}
