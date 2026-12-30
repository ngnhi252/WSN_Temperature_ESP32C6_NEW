#include "wsn_cfg.h"
#include "esp_err.h"
#include "esp_log.h"
#include "nvs.h"

static const char *TAG = "WSN_CFG";

#define NVS_NAMESPACE   "wsn_cfg"
#define NVS_KEY         "run"       // period_s << 8 | sleep

bool wsn_cfg_valid(const wsn_cfg_t *c)
{
    return c->period_s >= WSN_CFG_PERIOD_MIN_S && c->period_s <= WSN_CFG_PERIOD_MAX_S &&
           (c->sleep == 0 || (c->sleep == 1 && c->period_s >= WSN_CFG_SLEEP_MIN_S));
}

bool wsn_cfg_equal(const wsn_cfg_t *a, const wsn_cfg_t *b)
{
    return a->period_s == b->period_s && a->sleep == b->sleep;
}

wsn_cfg_t wsn_cfg_load(void)
{
    wsn_cfg_t def = { .period_s = WSN_CFG_DEFAULT_PERIOD_S, .sleep = 0 };
    nvs_handle_t h;
    uint16_t v = 0;
    if (nvs_open(NVS_NAMESPACE, NVS_READONLY, &h) != ESP_OK) {
        return def;     // chua luu lan nao
    }
    esp_err_t err = nvs_get_u16(h, NVS_KEY, &v);
    nvs_close(h);
    wsn_cfg_t c = { .period_s = (uint8_t)(v >> 8), .sleep = (uint8_t)(v & 0xFF) };
    return (err == ESP_OK && wsn_cfg_valid(&c)) ? c : def;
}

void wsn_cfg_save(const wsn_cfg_t *c)
{
    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_NAMESPACE, NVS_READWRITE, &h);
    if (err == ESP_OK) {
        err = nvs_set_u16(h, NVS_KEY, (uint16_t)((c->period_s << 8) | c->sleep));
        if (err == ESP_OK) {
            err = nvs_commit(h);
        }
        nvs_close(h);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Khong luu duoc cau hinh: %s", esp_err_to_name(err));
    }
}
