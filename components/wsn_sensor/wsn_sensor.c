#include "wsn_sensor.h"
#include <stdint.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_rom_sys.h"
#include "wsn_protocol.h"

static const char *TAG = "WSN_SENSOR";

#define DHT_MIN_PERIOD_MS         1100   // DHT11: toi thieu ~1 s giua hai lan doc
#define DHT_MAX_TRIES             3
#define SENSOR_LOST_AFTER_FAILS   3

_Static_assert((int)WSN_SENSOR_NO_RESPONSE == WSN_SENSOR_ERR_NO_RESPONSE, "ma loi lech protocol");
_Static_assert((int)WSN_SENSOR_BUS_LOW     == WSN_SENSOR_ERR_BUS_LOW,     "ma loi lech protocol");
_Static_assert((int)WSN_SENSOR_TIMING      == WSN_SENSOR_ERR_TIMING,      "ma loi lech protocol");
_Static_assert((int)WSN_SENSOR_CHECKSUM    == WSN_SENSOR_ERR_CHECKSUM,    "ma loi lech protocol");

static gpio_num_t s_pin = GPIO_NUM_4;
static bool s_detected = false;
static uint8_t s_fail = 0;

/* Tra ve thoi gian (us) duong day o lai muc 'level'; -1 neu qua timeout_us. */
static int wait_while_level(gpio_num_t pin, int level, int timeout_us)
{
    int64_t t0 = esp_timer_get_time();
    while (gpio_get_level(pin) == level) {
        if ((esp_timer_get_time() - t0) > timeout_us) {
            return -1;
        }
    }
    return (int)(esp_timer_get_time() - t0);
}

void wsn_sensor_init(int gpio)
{
    s_pin = (gpio_num_t)gpio;
    gpio_config_t io = {
        .pin_bit_mask = 1ULL << s_pin,
        .mode = GPIO_MODE_INPUT_OUTPUT_OD,   // open-drain: ghi 1 la nha duong day, doc duoc muc thuc
        .pull_up_en = GPIO_PULLUP_ENABLE,    // nen co them dien tro keo len 4,7-10 kOhm ngoai
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&io));
    gpio_set_level(s_pin, 1);
}

static wsn_sensor_status_t dht11_read_once(wsn_sensor_sample_t *out)
{
    uint8_t data[5] = {0};

    /* Muc nghi: co keo len thi DATA phai o muc 1 */
    gpio_set_level(s_pin, 1);
    esp_rom_delay_us(200);
    if (gpio_get_level(s_pin) == 0) {
        return WSN_SENSOR_BUS_LOW;
    }

    /* Tin hieu bat dau: keo thap >= 18 ms roi nha */
    gpio_set_level(s_pin, 0);
    esp_rom_delay_us(20000);
    gpio_set_level(s_pin, 1);

    /* DHT keo thap sau 20-40 us, roi 80 us thap, 80 us cao */
    if (wait_while_level(s_pin, 1, 100) < 0) return WSN_SENSOR_NO_RESPONSE;
    if (wait_while_level(s_pin, 0, 120) < 0) return WSN_SENSOR_TIMING;
    if (wait_while_level(s_pin, 1, 120) < 0) return WSN_SENSOR_TIMING;

    for (int i = 0; i < 40; i++) {
        if (wait_while_level(s_pin, 0, 100) < 0) return WSN_SENSOR_TIMING;   // ~50 us thap
        int high_us = wait_while_level(s_pin, 1, 120);                        // 26-28 us = bit 0, ~70 us = bit 1
        if (high_us < 0) return WSN_SENSOR_TIMING;
        data[i / 8] <<= 1;
        if (high_us > 48) {
            data[i / 8] |= 1;
        }
    }

    if ((uint8_t)(data[0] + data[1] + data[2] + data[3]) != data[4]) {
        return WSN_SENSOR_CHECKSUM;
    }
    out->hum_pct = data[0] + data[1] * 0.1f;
    out->temp_c = data[2] + data[3] * 0.1f;
    return WSN_SENSOR_OK;
}

static void log_error(wsn_sensor_status_t st)
{
    switch (st) {
    case WSN_SENSOR_NO_RESPONSE:
        ESP_LOGE(TAG, "DHT11 KHONG PHAN HOI: kiem tra nguon 3.3V/GND, day DATA dung chan GPIO %d, dut day, hoac cam bien hong", (int)s_pin);
        break;
    case WSN_SENSOR_BUS_LOW:
        ESP_LOGE(TAG, "DATA bi keo xuong 0 truoc khi doc: nghi chap DATA-GND hoac module hong");
        break;
    case WSN_SENSOR_TIMING:
        ESP_LOGE(TAG, "DHT11 co phan hoi nhung doc loi giua chung: day dai/nhieu hoac loi thoi gian");
        break;
    case WSN_SENSOR_CHECKSUM:
        ESP_LOGE(TAG, "Sai checksum: nhieu tren DATA hoac nguon yeu");
        break;
    default:
        break;
    }
}

static void update_state(wsn_sensor_status_t st)
{
    bool was = s_detected;
    if (st == WSN_SENSOR_OK) {
        s_fail = 0;
        s_detected = true;
    } else if (s_fail < 255) {
        s_fail++;
        if (s_fail >= SENSOR_LOST_AFTER_FAILS) {
            s_detected = false;
        }
    }
    if (s_detected != was) {
        ESP_LOGW(TAG, "[SENSOR] Trang thai DHT11: %s", s_detected ? "DA PHAT HIEN" : "MAT / KHONG PHAT HIEN");
    }
}

wsn_sensor_status_t wsn_sensor_read(wsn_sensor_sample_t *out)
{
    wsn_sensor_status_t st = WSN_SENSOR_NO_RESPONSE;
    for (int k = 0; k < DHT_MAX_TRIES; k++) {
        st = dht11_read_once(out);
        if (st == WSN_SENSOR_OK) {
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(DHT_MIN_PERIOD_MS));
    }
    update_state(st);
    if (st != WSN_SENSOR_OK) {
        log_error(st);
    }
    return st;
}

bool wsn_sensor_detected(void)
{
    return s_detected;
}

void wsn_sensor_probe(void)
{
    wsn_sensor_sample_t s = {0};
    ESP_LOGI(TAG, "DATA idle level = %d (mong doi 1 khi co keo len)", gpio_get_level(s_pin));
    wsn_sensor_status_t st = wsn_sensor_read(&s);
    if (st == WSN_SENSOR_OK) {
        ESP_LOGI(TAG, "[SENSOR] Phat hien DHT11 tai GPIO %d: T=%.1f C, RH=%.1f%%", (int)s_pin, s.temp_c, s.hum_pct);
    } else {
        ESP_LOGE(TAG, "[SENSOR] KHONG phat hien DHT11 tai GPIO %d (ma loi %d)", (int)s_pin, (int)st);
    }
}
