/* Gateway (Zigbee Coordinator): nhan goi tu cac nut, loc trung, theo doi mat nut, xuat JSON qua UART. */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_log.h"
#include "wsn_protocol.h"
#include "wsn_topology.h"
#include "wsn_zb.h"

static const char *TAG = "GW_COORD";

/* 3T + 5 s, T = period_s cua tung nut trong bang topology */
#define NODE_OFFLINE_TIMEOUT_MS(period_s)   ((3u * (uint32_t)(period_s) + 5u) * 1000u)
#define NODE_STARTUP_GRACE_MS     60000
#define NODE_MONITOR_PERIOD_MS    500     /* T6: phat hien trong 14-14,5 s khi T = 3 s */

typedef enum {
    NODE_STATE_UNKNOWN = 0,
    NODE_STATE_ONLINE,
    NODE_STATE_OFFLINE,
} node_state_t;

/* Cac mang deu danh chi so theo vi tri trong bang topology, khong theo node_id */
static node_state_t s_state[WSN_TOPO_MAX_NODES];
static TickType_t s_last_seen[WSN_TOPO_MAX_NODES];
static int32_t s_last_seq[WSN_TOPO_MAX_NODES];
static TickType_t s_start_ticks;
static portMUX_TYPE s_state_mux = portMUX_INITIALIZER_UNLOCKED;
static SemaphoreHandle_t s_out_mutex;

static const char *sensor_error_name(uint8_t code)
{
    switch (code) {
    case WSN_SENSOR_ERR_NO_RESPONSE: return "NO_RESPONSE";
    case WSN_SENSOR_ERR_BUS_LOW:     return "BUS_LOW";
    case WSN_SENSOR_ERR_TIMING:      return "TIMING";
    case WSN_SENSOR_ERR_CHECKSUM:    return "CHECKSUM";
    default:                         return "UNKNOWN";
    }
}

static void emit_node_status(const wsn_node_info_t *n, bool online, const char *reason, long age_ms)
{
    char age[16] = "null";
    if (age_ms >= 0) {
        snprintf(age, sizeof(age), "%ld", age_ms);
    }
    if (online) {
        ESP_LOGI(TAG, "NODE_ONLINE | %s", n->name);
    } else if (wsn_topo_has_children(n->id)) {
        ESP_LOGE(TAG, "NODE_OFFLINE | %s | nghi mat relay, cac nut con co the bi anh huong", n->name);
    } else {
        ESP_LOGE(TAG, "NODE_OFFLINE | %s | %s", n->name, reason);
    }

    xSemaphoreTake(s_out_mutex, portMAX_DELAY);
    printf("{\"type\":\"node_status\",\"node_id\":%u,\"name\":\"%s\",\"parent_id\":%u,"
           "\"status\":\"%s\",\"reason\":\"%s\",\"last_seen_age_ms\":%s}\n",
           n->id, n->name, n->parent_id, online ? "online" : "offline", reason, age);
    fflush(stdout);
    xSemaphoreGive(s_out_mutex);
}

/* Duoc wsn_zb goi moi khi co mot ban tin WSN den (ngu canh stack Zigbee). GW chi nhan DATA. */
static void on_rx(const wsn_zb_rx_t *rx)
{
    if (rx->cmd != WSN_CMD_DATA) {
        return;
    }
    const wsn_pkt_t *pkt = &rx->pkt;
    uint16_t src_short = rx->src_short;
    int i = wsn_topo_index(pkt->node_id);
    const wsn_node_info_t *n = wsn_topo_get(pkt->node_id);
    if (i < 0 || n->role == WSN_ROLE_COORDINATOR) {
        ESP_LOGW(TAG, "Bo qua packet co node_id khong hop le: %u", pkt->node_id);
        return;
    }

    /* APP_ACK cho moi goi DATA, ke ca goi trung (ACK truoc co the da mat), gui ve chang vua chuyen goi toi GW */
    wsn_ack_t ack = { .node_id = pkt->node_id, .seq = pkt->seq };
    if (!wsn_zb_post(src_short, WSN_CMD_ACK, &ack, sizeof(ack))) {
        ESP_LOGW(TAG, "ACK_DROP | %s seq=%u, hang doi gui day", n->name, pkt->seq);
    }

    bool is_dup = (s_last_seq[i] == (int32_t)pkt->seq);
    s_last_seq[i] = pkt->seq;

    portENTER_CRITICAL(&s_state_mux);
    bool became_online = (s_state[i] != NODE_STATE_ONLINE);
    s_state[i] = NODE_STATE_ONLINE;
    s_last_seen[i] = xTaskGetTickCount();
    portEXIT_CRITICAL(&s_state_mux);
    if (became_online) {
        emit_node_status(n, true, "packet_received", 0);
    }

    bool err = (pkt->flags & WSN_FLAG_SENSOR_ERR) != 0;
    uint8_t code = err ? WSN_GET_SENSOR_ERR(pkt->flags) : WSN_SENSOR_ERR_NONE;
    unsigned relay_cnt = WSN_GET_RELAY_CNT(pkt->flags);

    char temp[16] = "null";
    char err_name[20] = "null";
    if (err) {
        snprintf(err_name, sizeof(err_name), "\"%s\"", sensor_error_name(code));
        ESP_LOGE(TAG, "SENSOR_ERROR | %s | code=%u, seq=%u", n->name, code, pkt->seq);
    } else {
        snprintf(temp, sizeof(temp), "%.2f", pkt->temp_c_x100 / 100.0f);
    }

    xSemaphoreTake(s_out_mutex, portMAX_DELAY);
    printf("{\"type\":\"telemetry\",\"node_id\":%u,\"name\":\"%s\",\"seq\":%u,\"ts\":%lu,\"temp\":%s,"
           "\"sensor_ok\":%s,\"sensor_error_code\":%u,\"sensor_error\":%s,\"vbat\":%u,\"flags\":%u,"
           "\"src_addr\":\"0x%04X\",\"relay_cnt\":%u,\"hop\":%u,\"rssi\":%d,\"lqi\":%u,\"dup\":%d}\n",
           pkt->node_id, n->name, pkt->seq, (unsigned long)pkt->ts, temp,
           err ? "false" : "true", code, err_name, pkt->vbat_mv, pkt->flags,
           src_short, relay_cnt, relay_cnt + 1, rx->rssi, rx->lqi, is_dup ? 1 : 0);
    fflush(stdout);
    xSemaphoreGive(s_out_mutex);
}

static void node_watchdog_task(void *arg)
{
    (void)arg;
    while (1) {
        TickType_t now = xTaskGetTickCount();
        for (size_t i = 0; i < wsn_topo_count(); i++) {
            const wsn_node_info_t *n = wsn_topo_at(i);
            if (n->role == WSN_ROLE_COORDINATOR) {
                continue;
            }
            const char *reason = NULL;
            long age_ms = -1;

            portENTER_CRITICAL(&s_state_mux);
            TickType_t age = now - s_last_seen[i];
            /* (int32_t) age > 0: bo qua truong hop goi vua den sau khi lay 'now' */
            if (s_state[i] == NODE_STATE_ONLINE && (int32_t)age >= (int32_t)pdMS_TO_TICKS(NODE_OFFLINE_TIMEOUT_MS(n->period_s))) {
                reason = "data_timeout";
                age_ms = (long)pdTICKS_TO_MS(age);
            } else if (s_state[i] == NODE_STATE_UNKNOWN &&
                       now - s_start_ticks >= pdMS_TO_TICKS(NODE_STARTUP_GRACE_MS)) {
                reason = "startup_no_data";
            }
            if (reason != NULL) {
                s_state[i] = NODE_STATE_OFFLINE;
            }
            portEXIT_CRITICAL(&s_state_mux);

            if (reason != NULL) {
                emit_node_status(n, false, reason, age_ms);
            }
        }
        vTaskDelay(pdMS_TO_TICKS(NODE_MONITOR_PERIOD_MS));
    }
}

void app_main(void)
{
    s_out_mutex = xSemaphoreCreateMutex();
    if (s_out_mutex == NULL) {
        ESP_LOGE(TAG, "Khong tao duoc mutex cho output JSON");
        abort();
    }
    for (int i = 0; i < WSN_TOPO_MAX_NODES; i++) {
        s_last_seq[i] = -1;
    }
    s_start_ticks = xTaskGetTickCount();

    wsn_zb_config_t zb = { .role = WSN_ROLE_COORDINATOR, .on_rx = on_rx };
    wsn_zb_start(&zb);
    xTaskCreate(node_watchdog_task, "Node_watchdog", 4096, NULL, 3, NULL);
}