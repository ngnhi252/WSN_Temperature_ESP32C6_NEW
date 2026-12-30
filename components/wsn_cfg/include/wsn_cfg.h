#ifndef WSN_CFG_H
#define WSN_CFG_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Cau hinh chay, chon tren dashboard. Gateway giu ban goc va gui kem trong moi APP_ACK; nut luu lai khi khac. */
typedef struct {
    uint8_t period_s;   // chu ky gui (s)
    uint8_t sleep;      // 1 = End Device deep sleep giua hai lan gui. Router, gateway khong bao gio ngu
} wsn_cfg_t;

#define WSN_CFG_DEFAULT_PERIOD_S  5     // khi chua tung nhan cau hinh
#define WSN_CFG_PERIOD_MIN_S      3
#define WSN_CFG_PERIOD_MAX_S      120
#define WSN_CFG_SLEEP_MIN_S       30    // chu ky ngan hon thi khong cho ngu: rieng viec vao lai mang da mat 1-2,5 s

bool wsn_cfg_valid(const wsn_cfg_t *c);
bool wsn_cfg_equal(const wsn_cfg_t *a, const wsn_cfg_t *b);

/* Doc/ghi NVS (con giu khi mat dien). Goi sau nvs_flash_init(), khong goi trong callback cua stack. */
wsn_cfg_t wsn_cfg_load(void);
void wsn_cfg_save(const wsn_cfg_t *c);

#ifdef __cplusplus
}
#endif

#endif // WSN_CFG_H
