#ifndef WSN_PROTOCOL_H
#define WSN_PROTOCOL_H

#include <stdint.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Thong so mang Zigbee theo bao cao (Muc 3.1 - 3.3) */
#define WSN_ZIGBEE_CHANNEL          25          // Kenh 25 (2475 MHz)
#define WSN_CUSTOM_CLUSTER_ID       0xFC01      // Cluster tuy bien truyen du lieu WSN
#define WSN_ENDPOINT_ID             1           // Endpoint 1
#define WSN_COORDINATOR_SHORT_ADDR  0x0000      // Dia chi mac dinh cua Gateway

/* Loai ban tin = custom_cmd_id cua lenh ZCL trong cluster 0xFC01 */
#define WSN_CMD_DATA                0x00        // wsn_pkt_t (12 byte): nut -> GW, di len qua relay
#define WSN_CMD_ACK                 0x01        // wsn_ack_t (5 byte): GW -> nut nguon, di xuong qua relay

/* FLAGS (byte 11) */
#define WSN_FLAG_SENSOR_ERR         (1 << 0)    // Bit 0: loi cam bien (khong doc duoc, TEMP = 0 khong phai so do)
#define WSN_FLAG_LOW_BAT            (1 << 1)    // Bit 1: pin yeu
#define WSN_FLAG_ALARM              (1 << 2)    // Bit 2: nhiet do vuot nguong cua nut
#define WSN_SENSOR_ERR_SHIFT        3           // Bit 3-5: ma loi cam bien, chi co nghia khi SENSOR_ERR = 1
#define WSN_SENSOR_ERR_MASK         (0x07 << WSN_SENSOR_ERR_SHIFT)
#define WSN_SENSOR_ERR_NONE         0
#define WSN_SENSOR_ERR_NO_RESPONSE  1           // Khong phan hoi (mat nguon, sai chan, dut day DATA, hong)
#define WSN_SENSOR_ERR_BUS_LOW      2           // DATA bi giu muc thap (chap GND, module hong)
#define WSN_SENSOR_ERR_TIMING       3           // Co phan hoi nhung mat dong bo giua chung
#define WSN_SENSOR_ERR_CHECKSUM     4           // Sai checksum (nhieu, nguon yeu)
#define WSN_GET_SENSOR_ERR(flags)   (((flags) & WSN_SENSOR_ERR_MASK) >> WSN_SENSOR_ERR_SHIFT)

/* Bit 6-7: so lan packet da duoc relay chuyen tiep (0..3). Nguon gui = 0, moi relay tang 1.
 * So hop tu nguon toi GW = relay_cnt + 1. Vi du N1.1 -> N1 -> N -> GW: GW thay relay_cnt = 2, tuc 3 hop. */
#define WSN_RELAY_CNT_SHIFT         6
#define WSN_RELAY_CNT_MASK          (0x03 << WSN_RELAY_CNT_SHIFT)
#define WSN_RELAY_CNT_MAX           3
#define WSN_GET_RELAY_CNT(flags)    (((flags) & WSN_RELAY_CNT_MASK) >> WSN_RELAY_CNT_SHIFT)

/* Khung ban tin ung dung chuan 12 Bytes (khong padding) */
typedef struct __attribute__((packed)) {
    uint8_t  node_id;      // Byte 0: ID nut NGUON (xem wsn_topology.h)
    uint16_t seq;          // Byte 1..2: So thu tu goi tin (0..65535)
    uint32_t ts;           // Byte 3..6: Thoi gian hoat dong uptime (ms)
    int16_t  temp_c_x100;  // Byte 7..8: Nhiet do * 100; = 0 va khong phai so do khi SENSOR_ERR = 1
    uint16_t vbat_mv;      // Byte 9..10: Dien ap pin (mV); 0 = chua do
    uint8_t  flags;        // Byte 11: Thanh ghi co trang thai
} wsn_pkt_t;

_Static_assert(sizeof(wsn_pkt_t) == 12, "Kich thuoc wsn_pkt_t bat buoc phai bang 12 bytes!");

/* APP_ACK: GW tra ve cho moi goi DATA nhan duoc (ke ca goi trung), kem cau hinh dang chon tren dashboard.
 * Nut dang ngu cung nhan duoc cau hinh moi vi no luon thuc cho ACK cua goi vua gui. */
typedef struct __attribute__((packed)) {
    uint8_t  node_id;      // nut nguon cua goi DATA duoc xac nhan
    uint16_t seq;          // seq cua goi DATA duoc xac nhan
    uint8_t  period_s;     // chu ky gui (s), xem wsn_cfg.h
    uint8_t  sleep;        // 1 = End Device deep sleep giua hai lan gui
} wsn_ack_t;

_Static_assert(sizeof(wsn_ack_t) == 5, "Kich thuoc wsn_ack_t phai bang 5 bytes!");

/* Dong goi mot goi do nhiet do. sensor_err = ma loi cam bien (0 = doc duoc).
 * Khi co loi: TEMP = 0, bat SENSOR_ERR + ma loi, giu lai co ALARM neu dang bao dong. */
void wsn_pkt_make(wsn_pkt_t *p, uint8_t node_id, uint16_t seq, uint32_t ts_ms, uint16_t vbat_mv,
                  uint8_t sensor_err, float temp_c, bool alarm_active);

/* Relay goi: tang bo dem relay trong flags (bao hoa o 3) */
static inline void wsn_pkt_inc_relay(wsn_pkt_t *p)
{
    uint8_t c = (uint8_t)WSN_GET_RELAY_CNT(p->flags);
    if (c < WSN_RELAY_CNT_MAX) {
        p->flags = (uint8_t)((p->flags & ~WSN_RELAY_CNT_MASK) | ((c + 1) << WSN_RELAY_CNT_SHIFT));
    }
}

#ifdef __cplusplus
}
#endif

#endif // WSN_PROTOCOL_H
