#ifndef WSN_SENSOR_H                     // Include guard: nếu chưa định nghĩa WSN_SENSOR_H thì mới xử lý phần bên dưới
#define WSN_SENSOR_H                     // Đánh dấu đã include, tránh khai báo trùng khi header được include nhiều lần

#include <stdbool.h>                     // Cung cấp kiểu bool, true, false

#ifdef __cplusplus                       // Nếu header được include từ file C++...
extern "C" {                             // ...thì giữ tên hàm theo kiểu C (không name-mangling) để link được với code C
#endif

// Mã trạng thái khi đọc DHT11.
// Giá trị số trùng với WSN_SENSOR_ERR_* trong wsn_protocol.h để có thể ghi thẳng vào bit 3-5 của flags.
typedef enum {
    WSN_SENSOR_OK              = 0,      // Đọc thành công, dữ liệu hợp lệ
    WSN_SENSOR_NO_RESPONSE     = 1,      // Sau tín hiệu start, DHT11 không kéo DATA xuống (mất nguồn, sai chân, đứt dây, hỏng)
    WSN_SENSOR_BUS_LOW         = 2,      // DATA đã ở mức thấp từ trước khi đọc (chập DATA-GND hoặc module hỏng)
    WSN_SENSOR_TIMING          = 3,      // DHT11 có phản hồi nhưng độ dài xung sai, mất đồng bộ giữa chừng
    WSN_SENSOR_CHECKSUM        = 4,      // Đọc đủ 40 bit nhưng byte checksum không khớp (nhiễu, nguồn yếu)
} wsn_sensor_status_t;                   // Tên kiểu enum trạng thái cảm biến

// Một mẫu đo của cảm biến
typedef struct {
    float temp_c;                        // Nhiệt độ (°C). DHT11: độ phân giải 1 °C, sai số ±2 °C
    float hum_pct;                       // Độ ẩm tương đối (%). Đọc ra nhưng hiện không được gửi đi trong packet
} wsn_sensor_sample_t;                   // Tên kiểu struct mẫu đo

void wsn_sensor_init(int gpio);                                   // Cấu hình chân DATA ở chế độ open-drain có kéo lên; gọi một lần khi khởi động
wsn_sensor_status_t wsn_sensor_read(wsn_sensor_sample_t *out);    // Đọc DHT11, thử tối đa 3 lần; ghi kết quả vào *out và cập nhật trạng thái phát hiện
bool wsn_sensor_detected(void);                                   // Trả về true nếu đang thấy cảm biến; false sau 3 lần đọc lỗi liên tiếp
void wsn_sensor_probe(void);                                      // Thử đọc cảm biến lúc khởi động và in kết quả ra log

#ifdef __cplusplus                       // Đóng khối extern "C" nếu biên dịch bằng C++
}
#endif

#endif // WSN_SENSOR_H                   // Kết thúc include guard
