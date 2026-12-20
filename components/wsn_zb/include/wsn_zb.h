#ifndef WSN_ZB_H
#define WSN_ZB_H

#include <stdbool.h>
#include <stdint.h>
#include "wsn_protocol.h"
#include "wsn_topology.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Goi khi nhan duoc mot goi wsn_pkt_t (chay trong ngu canh stack Zigbee: chi lam viec nhanh,
 * khong goi wsn_zb_send() truc tiep trong callback nay). Co the la NULL doi voi End Device. */
typedef void (*wsn_zb_rx_cb_t)(const wsn_pkt_t *pkt, uint16_t src_short);

typedef struct {
    wsn_role_t     role;     // phai khop voi build: CONFIG_ZB_ZED cho End Device, CONFIG_ZB_ZCZR cho Router/Coordinator
    wsn_zb_rx_cb_t on_rx;
} wsn_zb_config_t;

/* Khoi tao NVS, platform Zigbee va tao task Zigbee. Goi mot lan trong app_main. */
void wsn_zb_start(const wsn_zb_config_t *cfg);

/* true khi da vao mang va dia chi/PAN hop le */
bool wsn_zb_is_joined(void);
uint16_t wsn_zb_short_addr(void);

/* Gui mot goi toi dia chi short dst. Tra ve TSN (khong phai ma trang thai gui). Khong goi trong callback cua stack. */
uint8_t wsn_zb_send(uint16_t dst_short, const wsn_pkt_t *pkt);

#ifdef __cplusplus
}
#endif

#endif // WSN_ZB_H
