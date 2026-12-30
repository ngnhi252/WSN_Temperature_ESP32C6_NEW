/* Gateway (Zigbee Coordinator): nhan goi tu cac nut, loc trung, theo doi mat nut, xuat JSON qua UART. */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_log.h"
#include "esp_err.h"
#include "nvs_flash.h"
#include "wsn_protocol.h"
#include "wsn_topology.h"
#include "wsn_cfg.h"
#include "wsn_zb.h"

static const char *TAG = "GW_COORD";

/* 3T + 5 s, T = chu ky nut dang chay */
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
static uint32_t s_last_ts[WSN_TOPO_MAX_NODES];
static TickType_t s_start_ticks;

/* Cau hinh chon tren dashboard. Sau khi doi, nut chi nhan duoc o ACK ke tiep nen moi nut giu them
 * chu ky cu cho toi khi khoang cach TS giua hai goi lien tiep dung bang chu ky moi. */
static wsn_cfg_t s_cfg;                              /* bao ve bang s_state_mux */
static uint8_t s_old_period[WSN_TOPO_MAX_NODES];     /* chu ky nut co the con dang chay */
static bool s_cfg_ok[WSN_TOPO_MAX_NODES];            /* nut da chay chu ky moi */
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

/* Bao cho dashboard cau hinh dang chon va cac nut chua chay chu ky moi */
static void emit_config(void)
{
    char pending[64] = "";
    size_t len = 0;
    portENTER_CRITICAL(&s_state_mux);
    wsn_cfg_t c = s_cfg;
    bool ok[WSN_TOPO_MAX_NODES];
    memcpy(ok, s_cfg_ok, sizeof(ok));
    portEXIT_CRITICAL(&s_state_mux);
    for (size_t i = 0; i < wsn_topo_count(); i++) {
        const wsn_node_info_t *n = wsn_topo_at(i);
        if (n->role != WSN_ROLE_COORDINATOR && !ok[i]) {
            len += (size_t)snprintf(pending + len, sizeof(pending) - len, "%s%u", len ? "," : "", n->id);
        }
    }
    xSemaphoreTake(s_out_mutex, portMAX_DELAY);
    printf("{\"type\":\"config\",\"period_s\":%u,\"sleep\":%s,\"pending\":[%s]}\n",
           c.period_s, c.sleep ? "true" : "false", pending);
    fflush(stdout);
    xSemaphoreGive(s_out_mutex);
}

static void set_config(const wsn_cfg_t *c)
{
    portENTER_CRITICAL(&s_state_mux);
    bool changed = !wsn_cfg_equal(c, &s_cfg);
    if (changed) {
        for (int i = 0; i < WSN_TOPO_MAX_NODES; i++) {
            if (s_cfg_ok[i] || s_old_period[i] < s_cfg.period_s) {
                s_old_period[i] = s_cfg.period_s;
            }
            s_cfg_ok[i] = false;
        }
        s_cfg = *c;
    }
    portEXIT_CRITICAL(&s_state_mux);
    if (changed) {
        wsn_cfg_save(c);
    }
}

/* Lenh tu dashboard qua UART, moi lenh mot dong:
 *   CFG <chu_ky_s> <0|1>   dat chu ky va che do ngu
 *   CFG?                   hoi cau hinh hien tai
 * Tra loi bang dong JSON "config"; lenh sai thi "config_error". */
static void handle_command(const char *line)
{
    unsigned period, sleep;
    char extra;
    if (strcmp(line, "CFG?") == 0) {
        emit_config();
    } else if (sscanf(line, "CFG %u %u %c", &period, &sleep, &extra) == 2 && period <= 255 && sleep <= 1) {
        wsn_cfg_t c = { .period_s = (uint8_t)period, .sleep = (uint8_t)sleep };
        if (wsn_cfg_valid(&c)) {
            set_config(&c);
            emit_config();
            return;
        }
        xSemaphoreTake(s_out_mutex, portMAX_DELAY);
        printf("{\"type\":\"config_error\"}\n");
        fflush(stdout);
        xSemaphoreGive(s_out_mutex);
    }
}

static void command_task(void *arg)
{
    (void)arg;
    char line[32];
    size_t len = 0;
    emit_config();
    while (1) {
        int ch = fgetc(stdin);              /* console UART khong chan: chua co gi thi tra ve EOF */
        if (ch == EOF) {
            clearerr(stdin);
            vTaskDelay(pdMS_TO_TICKS(20));
        } else if (ch == '\r' || ch == '\n') {
            line[len] = '\0';
            if (len > 0 && len < sizeof(line) - 1) {
                handle_command(line);
            }
            len = 0;
        } else if (len < sizeof(line) - 1) {
            line[len++] = (char)ch;         /* dong qua dai se bi bo */
        }
    }
}

/* Nut da chay chu ky moi chua: hai goi co seq lien tiep phai cach nhau dung mot chu ky (theo TS cua nut) */
static bool check_cfg_applied(int i, const wsn_pkt_t *pkt)
{
    bool now_ok = false;
    portENTER_CRITICAL(&s_state_mux);
    if (!s_cfg_ok[i] && s_last_seq[i] >= 0 && pkt->seq == (uint16_t)(s_last_seq[i] + 1)) {
        int32_t diff = (int32_t)(pkt->ts - s_last_ts[i]) - (int32_t)s_cfg.period_s * 1000;
        int32_t tol = s_cfg.sleep ? 4000 : 800;     /* ngu: thoi gian vao lai mang moi lan moi khac */
        now_ok = (diff >= -tol && diff <= tol);
        s_cfg_ok[i] = now_ok;
    }
    portEXIT_CRITICAL(&s_state_mux);
    return now_ok;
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
    portENTER_CRITICAL(&s_state_mux);
    wsn_cfg_t cfg = s_cfg;
    portEXIT_CRITICAL(&s_state_mux);
    wsn_ack_t ack = { .node_id = pkt->node_id, .seq = pkt->seq, .period_s = cfg.period_s, .sleep = cfg.sleep };
    if (!wsn_zb_post(src_short, WSN_CMD_ACK, &ack, sizeof(ack))) {
        ESP_LOGW(TAG, "ACK_DROP | %s seq=%u, hang doi gui day", n->name, pkt->seq);
    }

    bool is_dup = (s_last_seq[i] == (int32_t)pkt->seq);
    bool cfg_applied = check_cfg_applied(i, pkt);
    s_last_seq[i] = pkt->seq;
    s_last_ts[i] = pkt->ts;

    portENTER_CRITICAL(&s_state_mux);
    bool became_online = (s_state[i] != NODE_STATE_ONLINE);
    s_state[i] = NODE_STATE_ONLINE;
    s_last_seen[i] = xTaskGetTickCount();
    portEXIT_CRITICAL(&s_state_mux);
    if (became_online) {
        emit_node_status(n, true, "packet_received", 0);
    }
    if (cfg_applied) {
        emit_config();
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
            uint32_t period_s = s_cfg.period_s;
            if (!s_cfg_ok[i] && s_old_period[i] > period_s) {
                period_s = s_old_period[i];     /* nut co the con chay chu ky cu, dai hon */
            }
            uint32_t timeout_ms = NODE_OFFLINE_TIMEOUT_MS(period_s);
            uint32_t grace_ms = (timeout_ms > NODE_STARTUP_GRACE_MS) ? timeout_ms : NODE_STARTUP_GRACE_MS;
            /* (int32_t) age > 0: bo qua truong hop goi vua den sau khi lay 'now' */
            if (s_state[i] == NODE_STATE_ONLINE && (int32_t)age >= (int32_t)pdMS_TO_TICKS(timeout_ms)) {
                reason = "data_timeout";
                age_ms = (long)pdTICKS_TO_MS(age);
            } else if (s_state[i] == NODE_STATE_UNKNOWN &&
                       now - s_start_ticks >= pdMS_TO_TICKS(grace_ms)) {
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
    /* NVS phai co truoc khi nhan goi dau tien, vi ACK mang theo cau hinh. wsn_zb_start() goi lai cung khong sao. */
    ESP_ERROR_CHECK(nvs_flash_init());
    s_cfg = wsn_cfg_load();
    memset(s_old_period, s_cfg.period_s, sizeof(s_old_period));
    ESP_LOGI(TAG, "Cau hinh: chu ky %u s, deep sleep: %s", s_cfg.period_s, s_cfg.sleep ? "BAT" : "tat");
    wsn_zb_start(&zb);
    xTaskCreate(node_watchdog_task, "Node_watchdog", 4096, NULL, 3, NULL);
    xTaskCreate(command_task, "Command", 4096, NULL, 3, NULL);
}