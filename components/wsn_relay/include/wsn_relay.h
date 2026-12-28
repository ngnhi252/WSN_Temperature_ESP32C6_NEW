#ifndef WSN_RELAY_H
#define WSN_RELAY_H

#include <stdint.h>
#include "wsn_protocol.h"
#include "wsn_zb.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Chi goi cho nut co con (Router). parent_short = dia chi Zigbee cua nut cha (0x0000 neu cha la GW).
 * Goi truoc wsn_zb_start(). */
void wsn_relay_start(uint8_t self_id, uint16_t parent_short);

/* Goi tu wsn_zb_config_t.on_rx (ngu canh stack Zigbee).
 * DATA: kiem tra nguon thuoc cay con, hoc dia chi nut con, loai trung (node_id, seq), dua len nut cha.
 * APP_ACK: chuyen xuong nut con dan toi nut nguon (wsn_topo_next_hop_down). Gui qua wsn_zb_post(). */
void wsn_relay_on_rx(const wsn_zb_rx_t *rx);

#ifdef __cplusplus
}
#endif

#endif // WSN_RELAY_H
