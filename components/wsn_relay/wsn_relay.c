#include "wsn_relay.h"
#include <inttypes.h>
#include "esp_log.h"
#include "esp_timer.h"
#include "wsn_topology.h"

static const char *TAG = "WSN_RELAY";

#define DEDUP_DEPTH       16       // So seq nho cho moi nut nguon
#define DEDUP_WINDOW_MS   60000    // Chi coi la trung neu cung seq da thay trong 60 s gan day (cho phep nut reset seq ve 0)
#define SHORT_UNKNOWN     0xFFFF

typedef struct {
    uint16_t seq[DEDUP_DEPTH];
    int64_t  t_us[DEDUP_DEPTH];    // 0 = o trong
    uint8_t  head;
} dedup_t;

static bool     s_started;
static uint8_t  s_self_id;
static uint16_t s_parent_short;
static dedup_t  s_dedup[WSN_TOPO_MAX_NODES];         // theo chi so trong bang topology
static uint16_t s_child_short[WSN_TOPO_MAX_NODES];   // dia chi short cua nut con, hoc tu goi DATA di len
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

static void relay_data(const wsn_pkt_t *pkt, uint16_t src_short, int8_t rssi, uint8_t lqi)
{
    int idx = wsn_topo_index(pkt->node_id);
    if (idx < 0 || idx >= WSN_TOPO_MAX_NODES || !wsn_topo_is_descendant(s_self_id, pkt->node_id)) {
        s_rej++;
        ESP_LOGW(TAG, "REJECT | node_id=%u khong thuoc cay con cua %s (src_short=0x%04hx)",
                 pkt->node_id, wsn_topo_name(s_self_id), src_short);
        return;
    }

    /* Frame nay do nut con dan toi nguon gui len: ghi nho dia chi de chuyen APP_ACK xuong */
    int ci = wsn_topo_index(wsn_topo_next_hop_down(s_self_id, pkt->node_id));
    if (ci >= 0 && s_child_short[ci] != src_short) {
        s_child_short[ci] = src_short;
        ESP_LOGI(TAG, "ROUTE | %s = 0x%04hx", wsn_topo_at(ci)->name, src_short);
    }

    s_rx++;
    ESP_LOGI(TAG, "RX %s | seq=%u, src_short=0x%04hx, rssi=%d, lqi=%u, temp_x100=%d, flags=0x%02X",
             wsn_topo_name(pkt->node_id), pkt->seq, src_short, rssi, lqi, pkt->temp_c_x100, pkt->flags);

    if (is_duplicate(idx, pkt->seq)) {
        s_dup++;
        ESP_LOGW(TAG, "DUP %s | seq=%u da chuyen tiep, bo qua", wsn_topo_name(pkt->node_id), pkt->seq);
        return;
    }

    wsn_pkt_t out = *pkt;
    wsn_pkt_inc_relay(&out);                       // bo dem relay trong flags (bit 6-7)
    if (!wsn_zb_post(s_parent_short, WSN_CMD_DATA, &out, sizeof(out))) {
        s_drop++;
        ESP_LOGE(TAG, "DROP %s | seq=%u, hang doi gui day", wsn_topo_name(out.node_id), out.seq);
        return;
    }
    s_fwd++;
    ESP_LOGI(TAG, "FORWARD 0x%04hx | node=%s, seq=%u, relay_cnt=%u (rx=%" PRIu32 " fwd=%" PRIu32
             " dup=%" PRIu32 " rej=%" PRIu32 " drop=%" PRIu32 ")",
             s_parent_short, wsn_topo_name(out.node_id), out.seq,
             (unsigned)WSN_GET_RELAY_CNT(out.flags), s_rx, s_fwd, s_dup, s_rej, s_drop);
}

static void relay_ack(const wsn_ack_t *ack)
{
    int ci = wsn_topo_index(wsn_topo_next_hop_down(s_self_id, ack->node_id));
    uint16_t dst = (ci >= 0) ? s_child_short[ci] : SHORT_UNKNOWN;
    if (dst == SHORT_UNKNOWN) {
        ESP_LOGW(TAG, "ACK_DROP %s | seq=%u, khong biet duong xuong", wsn_topo_name(ack->node_id), ack->seq);
        return;
    }
    if (!wsn_zb_post(dst, WSN_CMD_ACK, ack, sizeof(*ack))) {
        ESP_LOGE(TAG, "ACK_DROP %s | seq=%u, hang doi gui day", wsn_topo_name(ack->node_id), ack->seq);
        return;
    }
    ESP_LOGI(TAG, "ACK_FWD 0x%04hx | node=%s, seq=%u", dst, wsn_topo_name(ack->node_id), ack->seq);
}

void wsn_relay_on_rx(const wsn_zb_rx_t *rx)
{
    if (!s_started) {
        return;
    }
    if (rx->cmd == WSN_CMD_DATA) {
        relay_data(&rx->pkt, rx->src_short, rx->rssi, rx->lqi);
    } else if (rx->cmd == WSN_CMD_ACK) {
        relay_ack(&rx->ack);
    }
}

void wsn_relay_start(uint8_t self_id, uint16_t parent_short)
{
    s_self_id = self_id;
    s_parent_short = parent_short;
    for (int i = 0; i < WSN_TOPO_MAX_NODES; i++) {
        s_child_short[i] = SHORT_UNKNOWN;
    }
    s_started = true;
}
