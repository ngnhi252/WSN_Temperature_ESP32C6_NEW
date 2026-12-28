#include "wsn_sensor.h"              // Header của chính module: khai báo enum trạng thái, struct mẫu đo và các hàm public
#include <stdint.h>                  // Kiểu số nguyên có độ rộng cố định: uint8_t, int64_t...
#include "freertos/FreeRTOS.h"       // Lõi FreeRTOS, cần cho pdMS_TO_TICKS và các kiểu cơ bản
#include "freertos/task.h"           // vTaskDelay(): cho task ngủ, nhường CPU cho task khác
#include "driver/gpio.h"             // Driver GPIO của ESP-IDF: gpio_config, gpio_set_level, gpio_get_level
#include "esp_log.h"                 // Macro in log: ESP_LOGI, ESP_LOGW, ESP_LOGE
#include "esp_timer.h"               // esp_timer_get_time(): thời gian từ lúc boot, đơn vị micro giây
#include "esp_rom_sys.h"             // esp_rom_delay_us(): chờ bận (busy-wait) chính xác theo micro giây
#include "wsn_protocol.h"            // Mã lỗi WSN_SENSOR_ERR_* dùng trong flags của packet

static const char *TAG = "WSN_SENSOR";   // Tag hiển thị ở đầu mỗi dòng log của module này

#define DHT_MIN_PERIOD_MS         1100   // Khoảng nghỉ giữa hai lần đọc DHT11 (datasheet yêu cầu khoảng 1 s), lấy dư 100 ms
#define DHT_MAX_TRIES             3      // Số lần thử đọc tối đa trong một lần gọi wsn_sensor_read()
#define SENSOR_LOST_AFTER_FAILS   3      // Sau bao nhiêu lần đọc lỗi liên tiếp thì coi là mất cảm biến

// Kiểm tra lúc biên dịch: mã lỗi của driver phải trùng với mã lỗi trong giao thức.
// Nếu ai đó sửa một bên mà quên bên kia, quá trình build sẽ báo lỗi ngay.
_Static_assert((int)WSN_SENSOR_NO_RESPONSE == WSN_SENSOR_ERR_NO_RESPONSE, "ma loi lech protocol");  // NO_RESPONSE = 1 ở cả hai nơi
_Static_assert((int)WSN_SENSOR_BUS_LOW     == WSN_SENSOR_ERR_BUS_LOW,     "ma loi lech protocol");  // BUS_LOW = 2 ở cả hai nơi
_Static_assert((int)WSN_SENSOR_TIMING      == WSN_SENSOR_ERR_TIMING,      "ma loi lech protocol");  // TIMING = 3 ở cả hai nơi
_Static_assert((int)WSN_SENSOR_CHECKSUM    == WSN_SENSOR_ERR_CHECKSUM,    "ma loi lech protocol");  // CHECKSUM = 4 ở cả hai nơi

static gpio_num_t s_pin = GPIO_NUM_4;    // Chân DATA đang dùng; mặc định GPIO 4, được ghi đè trong wsn_sensor_init()
static bool s_detected = false;          // Trạng thái hiện tại: true = đang phát hiện được cảm biến
static uint8_t s_fail = 0;               // Đếm số lần đọc lỗi liên tiếp (dừng tăng ở 255 để không tràn)

// Chờ trong khi đường DATA còn ở mức 'level'.
// Trả về thời gian (µs) mà đường dây giữ mức đó, hoặc -1 nếu giữ quá timeout_us.
//
// Chờ để làm gì?
// DHT11 không gửi dữ liệu theo byte như UART mà mã hóa mọi thông tin bằng ĐỘ DÀI XUNG trên một dây DATA:
//   - Phản hồi "tôi có mặt": kéo thấp ~80 µs rồi kéo cao ~80 µs.
//   - Mỗi bit dữ liệu: thấp ~50 µs, sau đó cao 26-28 µs (bit 0) hoặc ~70 µs (bit 1).
// ESP32 không có phần cứng giải mã giao thức này, nên phải tự đo bằng phần mềm: đứng chờ cho tới khi dây đổi mức
// và tính xem mức cũ kéo dài bao lâu. Hàm này dùng cho hai việc:
//   1. Đồng bộ: chờ dây chuyển sang pha tiếp theo trước khi đọc tiếp. Ví dụ: chờ hết pha thấp 50 µs để tới pha cao
//      chứa giá trị bit. Nếu không chờ, ta sẽ đọc lệch pha và lấy nhầm bit.
//   2. Đo độ dài: giá trị trả về là độ dài xung. dht11_read_once() so giá trị này với ngưỡng 48 µs để biết bit là 0 hay 1.
// Còn timeout dùng để phát hiện lỗi: nếu DHT11 không trả lời (đứt dây, mất nguồn) hoặc xung dài bất thường (nhiễu),
// dây sẽ đứng yên ở một mức. Không có timeout thì vòng while sẽ chạy mãi và treo task. Khi quá thời gian,
// hàm trả về -1 để nơi gọi báo NO_RESPONSE hoặc TIMING.
// Lưu ý: hàm chờ bận (busy-wait, không ngủ) vì cần độ chính xác cỡ micro giây. Mỗi lần gọi chỉ chiếm CPU tối đa
// khoảng 100-120 µs, nên chấp nhận được.
static int wait_while_level(gpio_num_t pin, int level, int timeout_us)
{
    int64_t t0 = esp_timer_get_time();                    // Ghi lại thời điểm bắt đầu chờ (µs)
    while (gpio_get_level(pin) == level) {                // Lặp liên tục chừng nào chân vẫn ở mức cần chờ
        if ((esp_timer_get_time() - t0) > timeout_us) {   // Nếu đã chờ lâu hơn thời gian cho phép...
            return -1;                                    // ...thì báo quá thời gian (DHT11 không phản hồi đúng)
        }
    }
    return (int)(esp_timer_get_time() - t0);              // Chân đã đổi mức: trả về độ dài xung vừa đo (µs)
}

// Khởi tạo chân DATA cho DHT11.
//
// Hàm này để làm gì?
// Chuẩn bị chân GPIO nối với chân DATA của DHT11, để dht11_read_once() có thể vừa KÉO dây xuống (gửi lệnh start)
// vừa ĐỌC dây (nhận dữ liệu) trên cùng một chân. Được gọi MỘT lần trong firmware/node/main/main.c, trước khi
// khởi động Zigbee và trước mọi lần đọc: wsn_sensor_init(CONFIG_WSN_DHT_GPIO) (mặc định GPIO 4).
// Nếu không gọi, chân vẫn ở trạng thái mặc định lúc boot (thả nổi). Khi đó mọi lần đọc sẽ ra NO_RESPONSE hoặc BUS_LOW.
//
// Hàm làm 3 việc:
//   1. Lưu số chân vào s_pin. Các hàm khác trong module đều dùng biến này, nên đổi chân chỉ cần sửa CONFIG_WSN_DHT_GPIO.
//   2. Cấu hình chân bằng gpio_config(). Lý do chọn từng thông số ghi ở từng dòng bên dưới.
//   3. Thả dây về mức nghỉ (cao). DHT11 coi mức thấp là lệnh start, nên bus phải nghỉ ở mức cao trước lần đọc đầu tiên.
//
// Vì sao dùng open-drain?
// DHT11 dùng MỘT dây cho cả hai chiều: ESP32 gửi lệnh start, rồi DHT11 trả dữ liệu trên cùng dây đó.
//   - Open-drain: ghi 0 là kéo dây xuống GND; ghi 1 là "buông" dây (không đẩy lên). Lúc đó điện trở kéo lên đưa dây
//     lên mức 1, và DHT11 được tự do kéo dây xuống để gửi bit; ESP32 vẫn đọc được mức thật trên dây.
//   - Nếu dùng output thường (push-pull), ghi 1 là chủ động đẩy dây lên 3,3 V. Khi DHT11 kéo xuống, hai bên "giằng co",
//     có thể gây chập và không đọc được dữ liệu.
void wsn_sensor_init(int gpio)
{
    s_pin = (gpio_num_t)gpio;                    // Lưu số chân GPIO được truyền vào (từ CONFIG_WSN_DHT_GPIO)
    gpio_config_t io = {                         // Cấu trúc cấu hình GPIO
        .pin_bit_mask = 1ULL << s_pin,           // Mặt nạ bit chọn đúng chân s_pin (mỗi bit ứng với một chân)
        .mode = GPIO_MODE_INPUT_OUTPUT_OD,       // Vừa vào vừa ra, kiểu open-drain: ghi 1 là thả dây, ghi 0 là kéo xuống; vẫn đọc được mức thật trên dây
        .pull_up_en = GPIO_PULLUP_ENABLE,        // Bật kéo lên nội: khi không ai kéo xuống, dây phải về mức 1. Pull-up nội yếu (~45 kΩ) nên sườn lên chậm; nên gắn thêm điện trở ngoài 4,7-10 kΩ
        .pull_down_en = GPIO_PULLDOWN_DISABLE,   // Tắt kéo xuống: bus DHT11 nghỉ ở mức cao, bật kéo xuống thì dây không lên được mức 1
        .intr_type = GPIO_INTR_DISABLE,          // Không dùng ngắt: driver đo xung bằng cách hỏi vòng liên tục trong wait_while_level()
    };
    ESP_ERROR_CHECK(gpio_config(&io));           // Áp dụng cấu hình; nếu lỗi (ví dụ CONFIG_WSN_DHT_GPIO đặt sai số chân) thì dừng ngay kèm thông báo, thay vì chạy tiếp với chân không hoạt động
    gpio_set_level(s_pin, 1);                    // Thả dây về mức nghỉ (cao nhờ điện trở kéo lên), để DHT11 không hiểu nhầm là lệnh start
}

// Đọc DHT11 một lần theo giao thức 1 dây (single-wire): start → phản hồi → 40 bit dữ liệu → checksum
static wsn_sensor_status_t dht11_read_once(wsn_sensor_sample_t *out)
{
    uint8_t data[5] = {0};                       // 5 byte nhận về: [0] độ ẩm nguyên, [1] độ ẩm lẻ, [2] nhiệt nguyên, [3] nhiệt lẻ, [4] checksum

    // Bước 1: kiểm tra bus ở trạng thái nghỉ. Có kéo lên thì DATA phải ở mức 1.
    gpio_set_level(s_pin, 1);                    // Đảm bảo MCU đang thả dây
    esp_rom_delay_us(200);                       // Chờ 200 µs để điện trở kéo lên kịp nâng dây lên mức 1 (tụ ký sinh của dây cần thời gian nạp); đọc ngay sẽ có thể thấy 0 giả
    if (gpio_get_level(s_pin) == 0) {            // Nếu dây vẫn ở mức 0 thì có thứ gì đó đang giữ nó xuống
        return WSN_SENSOR_BUS_LOW;               // Báo lỗi BUS_LOW (chập GND hoặc module hỏng)
    }

    // Bước 2: gửi tín hiệu start. Kéo thấp ít nhất 18 ms rồi thả ra.
    gpio_set_level(s_pin, 0);                    // MCU kéo DATA xuống 0
    esp_rom_delay_us(20000);                     // Giữ mức thấp 20 ms (dư so với mức tối thiểu 18 ms). DHT11 phải thấy mức thấp đủ lâu mới hiểu là lệnh "bắt đầu đo"; ngắn hơn thì nó bỏ qua
    gpio_set_level(s_pin, 1);                    // Thả dây, nhường bus cho DHT11 trả lời

    // Bước 3: chờ phản hồi. Sau 20-40 µs DHT11 kéo thấp 80 µs, rồi kéo cao 80 µs.
    // Mục đích: (1) xác nhận DHT11 có mặt và đã nhận lệnh start; (2) vượt qua hết phần phản hồi này,
    // để khi vào vòng for, dây đang ở đúng đầu bit dữ liệu đầu tiên. Ở đây chỉ cần biết dây CÓ đổi mức
    // đúng hạn hay không (< 0 là lỗi); độ dài xung không được dùng.
    if (wait_while_level(s_pin, 1, 100) < 0) return WSN_SENSOR_NO_RESPONSE;   // Dây vẫn cao quá 100 µs, tức DHT11 không trả lời
    if (wait_while_level(s_pin, 0, 120) < 0) return WSN_SENSOR_TIMING;        // Xung thấp 80 µs của phản hồi kéo dài quá 120 µs
    if (wait_while_level(s_pin, 1, 120) < 0) return WSN_SENSOR_TIMING;        // Xung cao 80 µs của phản hồi kéo dài quá 120 µs

    // Bước 4: đọc 40 bit. Mỗi bit gồm khoảng 50 µs thấp, sau đó là một xung cao.
    // Xung cao 26-28 µs là bit 0, khoảng 70 µs là bit 1.
    // Lần chờ thứ nhất (mức 0) để đồng bộ: bỏ qua đoạn thấp "mở đầu bit", đến đúng lúc xung cao bắt đầu.
    // Lần chờ thứ hai (mức 1) để đo: độ dài xung cao chính là giá trị của bit.
    for (int i = 0; i < 40; i++) {                                            // Lặp qua 40 bit (5 byte × 8 bit)
        if (wait_while_level(s_pin, 0, 100) < 0) return WSN_SENSOR_TIMING;   // Chờ hết đoạn thấp ~50 µs mở đầu mỗi bit
        int high_us = wait_while_level(s_pin, 1, 120);                        // Đo độ dài xung cao để phân biệt bit 0 và bit 1
        if (high_us < 0) return WSN_SENSOR_TIMING;                            // Xung cao dài quá 120 µs là bất thường
        data[i / 8] <<= 1;                                                    // Dịch byte hiện tại sang trái 1 bit để chừa chỗ cho bit mới (i/8 = byte thứ mấy)
        if (high_us > 48) {                                                   // Ngưỡng 48 µs nằm giữa 28 µs và 70 µs
            data[i / 8] |= 1;                                                 // Xung dài nên đây là bit 1: bật bit thấp nhất
        }                                                                     // Xung ngắn thì giữ là bit 0 (đã có sẵn sau khi dịch)
    }

    // Bước 5: kiểm tra checksum. Byte 4 phải bằng tổng 4 byte đầu, lấy 8 bit thấp.
    if ((uint8_t)(data[0] + data[1] + data[2] + data[3]) != data[4]) {       // Ép về uint8_t để bỏ phần tràn khi cộng
        return WSN_SENSOR_CHECKSUM;                                           // Không khớp: dữ liệu bị nhiễu, bỏ mẫu này
    }
    out->hum_pct = data[0] + data[1] * 0.1f;     // Độ ẩm = phần nguyên + phần lẻ × 0,1 (DHT11 thường trả phần lẻ = 0)
    out->temp_c = data[2] + data[3] * 0.1f;      // Nhiệt độ = phần nguyên + phần lẻ × 0,1 (không xử lý bit dấu nên chỉ đúng với nhiệt độ ≥ 0)
    return WSN_SENSOR_OK;                        // Đọc thành công
}

// In ra log mô tả dễ hiểu và gợi ý cách kiểm tra cho từng mã lỗi
static void log_error(wsn_sensor_status_t st)
{
    switch (st) {                                // Chọn thông báo theo mã lỗi
    case WSN_SENSOR_NO_RESPONSE:                 // Lỗi không phản hồi
        ESP_LOGE(TAG, "DHT11 KHONG PHAN HOI: kiem tra nguon 3.3V/GND, day DATA dung chan GPIO %d, dut day, hoac cam bien hong", (int)s_pin);  // Gợi ý kiểm tra nguồn, dây và chân GPIO
        break;                                   // Thoát switch
    case WSN_SENSOR_BUS_LOW:                     // Lỗi bus bị giữ thấp
        ESP_LOGE(TAG, "DATA bi keo xuong 0 truoc khi doc: nghi chap DATA-GND hoac module hong");  // Gợi ý nghi chập mạch
        break;                                   // Thoát switch
    case WSN_SENSOR_TIMING:                      // Lỗi thời gian xung
        ESP_LOGE(TAG, "DHT11 co phan hoi nhung doc loi giua chung: day dai/nhieu hoac loi thoi gian");  // Gợi ý dây dài hoặc nhiễu
        break;                                   // Thoát switch
    case WSN_SENSOR_CHECKSUM:                    // Lỗi checksum
        ESP_LOGE(TAG, "Sai checksum: nhieu tren DATA hoac nguon yeu");  // Gợi ý nhiễu hoặc nguồn yếu
        break;                                   // Thoát switch
    default:                                     // WSN_SENSOR_OK hoặc giá trị lạ
        break;                                   // Không in gì
    }
}

// Cập nhật trạng thái "đã phát hiện / mất cảm biến" sau mỗi lần đọc
static void update_state(wsn_sensor_status_t st)
{
    bool was = s_detected;                       // Lưu trạng thái cũ để biết có thay đổi hay không
    if (st == WSN_SENSOR_OK) {                   // Lần đọc này thành công
        s_fail = 0;                              // Xóa bộ đếm lỗi liên tiếp
        s_detected = true;                       // Đánh dấu đang thấy cảm biến
    } else if (s_fail < 255) {                   // Lần đọc này lỗi và bộ đếm chưa chạm giới hạn uint8_t
        s_fail++;                                // Tăng số lần lỗi liên tiếp
        if (s_fail >= SENSOR_LOST_AFTER_FAILS) { // Lỗi liên tiếp đủ 3 lần...
            s_detected = false;                  // ...thì coi là mất cảm biến
        }
    }
    if (s_detected != was) {                     // Chỉ in log khi trạng thái thật sự thay đổi, tránh spam log
        ESP_LOGW(TAG, "[SENSOR] Trang thai DHT11: %s", s_detected ? "DA PHAT HIEN" : "MAT / KHONG PHAT HIEN");  // Báo trạng thái mới
    }
}

// Hàm đọc public: thử tối đa DHT_MAX_TRIES lần, cập nhật trạng thái, ghi log nếu lỗi
wsn_sensor_status_t wsn_sensor_read(wsn_sensor_sample_t *out)
{
    wsn_sensor_status_t st = WSN_SENSOR_NO_RESPONSE;   // Giá trị khởi tạo phòng trường hợp vòng lặp không chạy
    for (int k = 0; k < DHT_MAX_TRIES; k++) {           // Thử đọc tối đa 3 lần
        st = dht11_read_once(out);                      // Đọc một lần
        if (st == WSN_SENSOR_OK) {                      // Đọc được thì...
            break;                                      // ...dừng thử ngay
        }
        vTaskDelay(pdMS_TO_TICKS(DHT_MIN_PERIOD_MS));   // Lỗi: nghỉ 1,1 s trước khi thử lại, vì DHT11 cần khoảng 1 s giữa hai lần đo; đọc dồn sẽ chỉ lỗi tiếp. Dùng vTaskDelay (ngủ) thay vì chờ bận để task khác như Zigbee vẫn chạy (lưu ý: vẫn nghỉ cả sau lần thử cuối)
    }
    update_state(st);                                   // Cập nhật bộ đếm lỗi và trạng thái phát hiện
    if (st != WSN_SENSOR_OK) {                          // Nếu cả 3 lần đều lỗi...
        log_error(st);                                  // ...in mô tả lỗi của lần thử cuối cùng
    }
    return st;                                          // Trả mã trạng thái cho nơi gọi (main.c sẽ ghi vào flags)
}

// Cho biết hiện có đang phát hiện được cảm biến hay không
bool wsn_sensor_detected(void)
{
    return s_detected;                           // Trả về biến trạng thái nội bộ
}

// Thử cảm biến một lần lúc khởi động để kiểm tra phần cứng
void wsn_sensor_probe(void)
{
    wsn_sensor_sample_t s = {0};                                                         // Biến tạm chứa mẫu đo, khởi tạo bằng 0
    ESP_LOGI(TAG, "DATA idle level = %d (mong doi 1 khi co keo len)", gpio_get_level(s_pin));  // In mức nghỉ của DATA; phải là 1 nếu có điện trở kéo lên
    wsn_sensor_status_t st = wsn_sensor_read(&s);                                        // Đọc thử (có thử lại tối đa 3 lần)
    if (st == WSN_SENSOR_OK) {                                                           // Đọc được thì...
        ESP_LOGI(TAG, "[SENSOR] Phat hien DHT11 tai GPIO %d: T=%.1f C, RH=%.1f%%", (int)s_pin, s.temp_c, s.hum_pct);  // ...in chân, nhiệt độ và độ ẩm
    } else {                                                                             // Không đọc được thì...
        ESP_LOGE(TAG, "[SENSOR] KHONG phat hien DHT11 tai GPIO %d (ma loi %d)", (int)s_pin, (int)st);  // ...in chân và mã lỗi
    }
}
