#ifndef WSN_ZB_H
#define WSN_ZB_H

#include <stdbool.h>
#include <stdint.h>
#include "wsn_protocol.h"
#include "wsn_topology.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Mot ban tin WSN vua nhan, da kiem tra kich thuoc theo cmd */
typedef struct {
    uint8_t  cmd;          // WSN_CMD_DATA hoac WSN_CMD_ACK
    uint16_t src_short;    // dia chi chang truoc (nut vua gui frame nay toi minh)
    int8_t   rssi;         // RSSI (dBm) cua frame o chang vua nhan
    uint8_t  lqi;          // LQI cua frame o chang vua nhan (0 neu khong lay duoc)
    union {
        wsn_pkt_t pkt;     // khi cmd = WSN_CMD_DATA
        wsn_ack_t ack;     // khi cmd = WSN_CMD_ACK
    };
} wsn_zb_rx_t;

/* Goi khi nhan duoc mot ban tin WSN (chay trong ngu canh stack Zigbee: chi lam viec nhanh,
 * khong goi wsn_zb_send() trong callback nay, dung wsn_zb_post()). Co the la NULL. */
typedef void (*wsn_zb_rx_cb_t)(const wsn_zb_rx_t *rx);

typedef struct {
    wsn_role_t     role;     // phai khop voi build: CONFIG_ZB_ZED cho End Device, CONFIG_ZB_ZCZR cho Router/Coordinator
    wsn_zb_rx_cb_t on_rx;
} wsn_zb_config_t;

/* Khoi tao NVS, platform Zigbee va tao task Zigbee. Goi mot lan trong app_main. */
void wsn_zb_start(const wsn_zb_config_t *cfg);

/* true khi da vao mang va dia chi/PAN hop le */
bool wsn_zb_is_joined(void);
uint16_t wsn_zb_short_addr(void);

/* Gui ngay mot ban tin (cmd = WSN_CMD_*, len <= sizeof(wsn_pkt_t)) toi dia chi short dst.
 * Tra ve TSN (khong phai ma trang thai gui). Khong goi trong callback cua stack. */
uint8_t wsn_zb_send(uint16_t dst_short, uint8_t cmd, const void *data, uint8_t len);

/* Dua ban tin vao hang doi gui chung; task rieng gui sau. Goi duoc trong callback cua stack.
 * Tra ve false neu hang doi day. Luc gui ma nut chua vao mang thi ban tin bi bo. */
bool wsn_zb_post(uint16_t dst_short, uint8_t cmd, const void *data, uint8_t len);

#ifdef __cplusplus
}
#endif

#endif // WSN_ZB_H
