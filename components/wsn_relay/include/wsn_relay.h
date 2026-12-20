#ifndef WSN_RELAY_H
#define WSN_RELAY_H

#include <stdint.h>
#include "wsn_protocol.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Chi goi cho nut co con (Router). parent_short = dia chi Zigbee cua nut cha (0x0000 neu cha la GW).
 * Tao hang doi va task chuyen tiep; goi truoc wsn_zb_start(). */
void wsn_relay_start(uint8_t self_id, uint16_t parent_short);

/* Dang ky lam wsn_zb_config_t.on_rx. Kiem tra nguon thuoc cay con, loai trung (node_id, seq), dua vao hang doi. */
void wsn_relay_on_rx(const wsn_pkt_t *pkt, uint16_t src_short);

#ifdef __cplusplus
}
#endif

#endif // WSN_RELAY_H
