#include "wsn_relay.h"
#include <inttypes.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "wsn_topology.h"
#include "wsn_zb.h"

static const char *TAG = "WSN_RELAY";

#define RELAY_QUEUE_LEN   8        // Day thi bo goi moi va ghi log
#define DEDUP_DEPTH       16       // So seq nho cho moi nut nguon
#define DEDUP_WINDOW_MS   60000    // Chi coi la trung neu cung seq da thay trong 60 s gan day (cho phep nut reset seq ve 0)

typedef struct {
    wsn_pkt_t pkt;
    uint16_t  src_short;
} relay_item_t;

typedef struct {
    uint16_t seq[DEDUP_DEPTH];
    int64_t  t_us[DEDUP_DEPTH];    // 0 = o trong
    uint8_t  head;
} dedup_t;

static QueueHandle_t s_queue;
static uint8_t  s_self_id;
static uint16_t s_parent_short;
static dedup_t  s_dedup[WSN_TOPO_MAX_NODES];     // theo chi so trong bang topology
static uint32_t s_rx, s_fwd, s_dup, s_rej, s_drop;

/* Chi goi trong callback cua stack (mot task duy nhat) nen khong can mutex. */
static bool is_duplicate(int topo_index, uint16_t seq)
{
    dedup_t *d = &s_dedup[topo_index];
    int64_t now = esp_timer_get_time();
    for (int i = 0; i < DEDUP_DEPTH; i++) {
        if (d->t_us[i] != 0 && d->seq[i] == seq && (now - d->t_us[i]) < (int64_t)DEDUP_WINDOW_MS * 1000) {
            return true;
        }
    }
    d->seq[d->head] = seq;
    d->t_us[d->head] = now;
    d->head = (uint8_t)((d->head + 1) % DEDUP_DEPTH);
    return false;
}

void wsn_relay_on_rx(const wsn_pkt_t *pkt, uint16_t src_short)
{
    if (s_queue == NULL) {
        return;
    }

    int idx = wsn_topo_index(pkt->node_id);
    if (idx < 0 || idx >= WSN_TOPO_MAX_NODES || !wsn_topo_is_descendant(s_self_id, pkt->node_id)) {
        s_rej++;
        ESP_LOGW(TAG, "REJECT | node_id=%u khong thuoc cay con cua %s (src_short=0x%04hx)",
                 pkt->node_id, wsn_topo_name(s_self_id), src_short);
        return;
    }

    s_rx++;
    ESP_LOGI(TAG, "RX %s | seq=%u, src_short=0x%04hx, temp_x100=%d, flags=0x%02X",
             wsn_topo_name(pkt->node_id), pkt->seq, src_short, pkt->temp_c_x100, pkt->flags);

    if (is_duplicate(idx, pkt->seq)) {
        s_dup++;
        ESP_LOGW(TAG, "DUP %s | seq=%u da chuyen tiep, bo qua", wsn_topo_name(pkt->node_id), pkt->seq);
        return;
    }

    relay_item_t item = { .pkt = *pkt, .src_short = src_short };
    if (xQueueSend(s_queue, &item, 0) != pdTRUE) {
        s_drop++;
        ESP_LOGE(TAG, "DROP %s | seq=%u, hang doi chuyen tiep day", wsn_topo_name(pkt->node_id), pkt->seq);
    }
}

static void forward_task(void *pvParameters)
{
    (void)pvParameters;
    relay_item_t item;
    while (1) {
        if (xQueueReceive(s_queue, &item, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        if (!wsn_zb_is_joined()) {
            s_drop++;
            ESP_LOGW(TAG, "DROP %s | seq=%u, %s chua o trong mang",
                     wsn_topo_name(item.pkt.node_id), item.pkt.seq, wsn_topo_name(s_self_id));
            continue;
        }

        wsn_pkt_t out = item.pkt;
        wsn_pkt_inc_relay(&out);                       // bo dem relay trong flags (bit 6-7)
        uint8_t tsn = wsn_zb_send(s_parent_short, &out);
        s_fwd++;
        ESP_LOGI(TAG, "FORWARD 0x%04hx | node=%s, seq=%u, relay_cnt=%u, tsn=%u (rx=%" PRIu32 " fwd=%" PRIu32
                 " dup=%" PRIu32 " rej=%" PRIu32 " drop=%" PRIu32 ")",
                 s_parent_short, wsn_topo_name(out.node_id), out.seq,
                 (unsigned)WSN_GET_RELAY_CNT(out.flags), tsn, s_rx, s_fwd, s_dup, s_rej, s_drop);
    }
}

void wsn_relay_start(uint8_t self_id, uint16_t parent_short)
{
    s_self_id = self_id;
    s_parent_short = parent_short;
    s_queue = xQueueCreate(RELAY_QUEUE_LEN, sizeof(relay_item_t));
    if (s_queue == NULL) {
        ESP_LOGE(TAG, "Khong tao duoc hang doi relay");
        abort();
    }
    xTaskCreate(forward_task, "wsn_relay", 4096, NULL, 4, NULL);
}
