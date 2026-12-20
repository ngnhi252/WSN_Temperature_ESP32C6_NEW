#ifndef WSN_SENSOR_H
#define WSN_SENSOR_H

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Gia tri trung voi WSN_SENSOR_ERR_* trong wsn_protocol.h (dung lam ma loi trong flags) */
typedef enum {
    WSN_SENSOR_OK              = 0,
    WSN_SENSOR_NO_RESPONSE     = 1,   // Khong thay DHT keo DATA xuong sau tin hieu start
    WSN_SENSOR_BUS_LOW         = 2,   // DATA bi giu muc thap truoc khi doc
    WSN_SENSOR_TIMING          = 3,   // Co phan hoi nhung mat dong bo giua chung
    WSN_SENSOR_CHECKSUM        = 4,   // Du 40 bit nhung sai checksum
} wsn_sensor_status_t;

typedef struct {
    float temp_c;     // DHT11: do phan giai 1 C, sai so +-2 C
    float hum_pct;
} wsn_sensor_sample_t;

void wsn_sensor_init(int gpio);                                   // cau hinh chan open-drain co keo len
wsn_sensor_status_t wsn_sensor_read(wsn_sensor_sample_t *out);    // thu toi da 3 lan, cap nhat trang thai phat hien
bool wsn_sensor_detected(void);                                   // false sau 3 lan doc loi lien tiep
void wsn_sensor_probe(void);                                      // thu cam bien luc khoi dong, ghi log ket qua

#ifdef __cplusplus
}
#endif

#endif // WSN_SENSOR_H
