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
/* Deep sleep chi co o End Device (N1.1, N2.1) va tu bat theo chu ky, khong can sua cfg */
#if defined(CONFIG_ZB_ZED) && (WSN_PERIOD_S >= WSN_SLEEP_MIN_PERIOD_S)
#define USE_DEEP_SLEEP  1
#include <string.h>
#include "esp_sleep.h"
#include "esp_attr.h"
#else
#define USE_DEEP_SLEEP  0
#endif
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
        ESP_LOGI(TAG, "ACK %s | seq=%u", s_me->name, e.seq);   /* moc thoi gian de so voi SEND khi RTT = -1 */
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

/* Doc cam bien, cap nhat canh bao, gui mot goi DATA, cho APP_ACK va in RTT_CSV */
static void measure_send(uint16_t parent, uint16_t seq, uint32_t ts_ms, wsn_alarm_t *alarm)
{
    wsn_sensor_sample_t s = {0};
    wsn_sensor_status_t st = wsn_sensor_read(&s);
    if (st == WSN_SENSOR_OK) {
        wsn_alarm_update(alarm, s.temp_c);   /* loi cam bien thi giu trang thai cu */
    }

    wsn_pkt_t pkt;
    wsn_pkt_make(&pkt, s_me->id, seq, ts_ms, VBAT_NOT_MEASURED, (uint8_t)st, s.temp_c, alarm->active);
    xQueueReset(s_ack_queue);               /* bo ACK cu con sot */
    int64_t t0_us = esp_timer_get_time();
    uint8_t tsn = wsn_zb_send(parent, WSN_CMD_DATA, &pkt, sizeof(pkt));
    ESP_LOGI(TAG, "SEND %s -> %s | seq=%u, temp=%.1f, flags=0x%02X, tsn=%u",
             s_me->name, wsn_topo_name(s_me->parent_id), pkt.seq, s.temp_c, pkt.flags, tsn);
    wait_ack_print_rtt(pkt.seq, t0_us);
}

/* Giay toi lan do ke tiep: binh thuong = chu ky; vua vuot nguong lan dau thi do lai som de xac nhan ALARM */
static uint32_t next_period_s(const wsn_alarm_t *alarm)
{
    if (wsn_alarm_pending(alarm) && s_me->period_s > WSN_ALARM_RECHECK_S) {
        return WSN_ALARM_RECHECK_S;
    }
    return s_me->period_s;
}

#if USE_DEEP_SLEEP
#define RTC_MAGIC       0x57534E31u     /* "WSN1": s_rtc da duoc khoi tao */
#define JOIN_WAIT_S     15              /* thuc day ma qua 15 s chua vao mang thi ngu tiep */

/* Giu qua deep sleep trong RTC memory */
typedef struct {
    uint32_t    magic;
    uint16_t    seq;            /* seq cua goi ke tiep */
    uint64_t    ts_offset_ms;   /* thoi gian thuc + ngu cua cac chu ky truoc (ms) */
    wsn_alarm_t alarm;          /* trang thai ALARM va so lan vuot nguong lien tiep */
} rtc_state_t;

static RTC_DATA_ATTR rtc_state_t s_rtc;

/* End Device: thuc -> vao lai mang -> do -> gui -> cho ACK (toi da 2 s) -> ngu het chu ky. Khong tro ve. */
static void deep_sleep_cycle(uint16_t parent)
{
    bool woke = (esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_TIMER) && (s_rtc.magic == RTC_MAGIC);
    if (!woke) {                            /* khoi dong nguoi: lam lai tu dau */
        memset(&s_rtc, 0, sizeof(s_rtc));
        s_rtc.magic = RTC_MAGIC;
        wsn_alarm_init(&s_rtc.alarm, s_me->temp_low_c, s_me->temp_high_c, ALARM_HYST_C);
        vTaskDelay(pdMS_TO_TICKS(2000));    /* DHT11 can ~1-2 s sau khi cap nguon */
    }

    int64_t deadline_us = esp_timer_get_time() + (int64_t)JOIN_WAIT_S * 1000000;
    while (!wsn_zb_is_joined() && esp_timer_get_time() < deadline_us) {
        vTaskDelay(pdMS_TO_TICKS(100));
    }
    if (wsn_zb_is_joined()) {
        measure_send(parent, s_rtc.seq++, (uint32_t)(s_rtc.ts_offset_ms + esp_timer_get_time() / 1000), &s_rtc.alarm);
    } else {
        ESP_LOGW(TAG, "Khong vao duoc mang sau %d s, ngu va thu lai chu ky sau", JOIN_WAIT_S);
    }

    int64_t awake_ms = esp_timer_get_time() / 1000;
    int64_t sleep_ms = (int64_t)next_period_s(&s_rtc.alarm) * 1000 - awake_ms;
    if (sleep_ms < 1000) {
        sleep_ms = 1000;
    }
    s_rtc.ts_offset_ms += (uint64_t)(awake_ms + sleep_ms);
    ESP_LOGI(TAG, "Deep sleep %lld ms (thuc %lld ms), seq ke tiep=%u", sleep_ms, awake_ms, s_rtc.seq);
    esp_deep_sleep((uint64_t)sleep_ms * 1000);
}
#endif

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
    ESP_LOGI(TAG, "Deep sleep: %s", USE_DEEP_SLEEP ? "BAT" : "tat");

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

#if USE_DEEP_SLEEP
    deep_sleep_cycle(parent);
#endif

    vTaskDelay(pdMS_TO_TICKS(6000));        /* cho DHT11 on dinh va Zigbee vao mang */
    wsn_sensor_probe();

    wsn_alarm_t alarm;
    wsn_alarm_init(&alarm, me->temp_low_c, me->temp_high_c, ALARM_HYST_C);
    uint16_t seq = 0;

    TickType_t last_wake = xTaskGetTickCount();
    while (1) {
        /* vTaskDelayUntil: chu ky khong bi troi them thoi gian doc cam bien */
        vTaskDelayUntil(&last_wake, pdMS_TO_TICKS(next_period_s(&alarm) * 1000));
        if (!wsn_zb_is_joined()) {
            continue;
        }
        measure_send(parent, seq++, (uint32_t)(esp_timer_get_time() / 1000), &alarm);
    }
}
