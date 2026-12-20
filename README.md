# WSN Temperature

Firmware ESP-IDF cho mạng cảm biến nhiệt độ Zigbee. Mạng gồm một gateway Coordinator và các node đọc DHT11. Node Router vừa gửi số đo của mình vừa chuyển tiếp packet của node con. Chương trình Python trên máy tính đọc JSON từ cổng serial của gateway, lưu dữ liệu và tính PDR theo số thứ tự packet.

## 1. Tổng quan dự án

Hai firmware là hai project ESP-IDF riêng:

- `firmware/gateway_coordinator`: tạo hoặc khôi phục mạng Zigbee, nhận packet, theo dõi trạng thái node và in JSON qua UART.
- `firmware/node`: cùng một ứng dụng cho N, N1, N2, N1.1 và N2.1. ID, vai trò và địa chỉ cha lấy từ các file defaults.
- `components/`: giao thức packet, topology, driver DHT11, cảnh báo, relay và phần khởi tạo Zigbee dùng chung.
- `tools/build_node.ps1`: build; nếu truyền `-Port` thì flash và mở monitor cho node được chọn.
- `wsn_node.py`: logger phía máy tính; ghi CSV/SQLite và tạo báo cáo mỗi lần đo.

```text
.
├── components/
│   ├── wsn_alarm/          # Cảnh báo nhiệt độ có hysteresis
│   ├── wsn_protocol/       # Packet 12 byte, cluster, cờ trạng thái
│   ├── wsn_relay/          # Hàng đợi, chống trùng và chuyển tiếp packet
│   ├── wsn_sensor/         # Đọc DHT11 qua GPIO
│   ├── wsn_topology/       # ID, vai trò, cha-con và ngưỡng nhiệt
│   └── wsn_zb/             # Khởi tạo/gia nhập Zigbee, gửi/nhận packet
├── firmware/
│   ├── gateway_coordinator/
│   └── node/
├── tools/build_node.ps1
├── wsn_node.py
└── README.md
```

Các thư mục `build/`, `managed_components/`, `sdkconfig` và `dependencies.lock` do ESP-IDF tạo hoặc dùng khi build. Không sửa nội dung trong `build/` hay `managed_components/` để cấu hình ứng dụng.

## 2. Mạng và cấu hình hiện tại

Topology được khai báo trong `components/wsn_topology/wsn_topology.c`:

| Tên | ID | Vai trò | Cha | Lệnh chọn node |
|---|---:|---|---|---|
| Gateway (GW) | 0 | Coordinator | — | Project `gateway_coordinator` |
| N | 3 | Router, relay cho N1/N2 | GW | `-Node n` |
| N1 | 1 | Router, relay cho N1.1 | N | `-Node n1` |
| N2 | 2 | Router, relay cho N2.1 | N | `-Node n2` |
| N1.1 | 5 | End Device | N1 | `-Node n1_1` |
| N2.1 | 6 | End Device | N2 | `-Node n2_1` |

Ánh xạ cổng COM hiện tại trên máy phát triển:

| Board | Cổng |
|---|---|
| Gateway | COM5 |
| N | COM7 |
| N1 | COM8 |
| N1.1 | COM10 |
| N2, N2.1 | Chưa xác định; xem Device Manager |

Thay cổng trong lệnh nếu Windows gán COM khác. Địa chỉ cha trong `firmware/node/cfg/*.defaults` là short address Zigbee, **không phải COM**. Giá trị hiện có: N nối gateway bằng `0x0000`; N1/N2 đặt cha là `0x029c`; N1.1 đặt cha là `0xa91c`; N2.1 hiện để `0x0000`, chưa đúng cho node con của N2. Sau khi tạo mạng mới, kiểm tra log địa chỉ của từng cha và cập nhật địa chỉ tương ứng trước khi nạp node con.

## 3. Chuẩn bị công cụ và phần cứng

### ESP-IDF

Dùng **ESP-IDF v5.4.2 PowerShell** hoặc terminal đã nạp môi trường ESP-IDF để có `idf.py`. Các file defaults đặt target `esp32c6`; cả gateway và node được cấu hình cho ESP32-C6. Gateway dùng Zigbee Coordinator/Router (`CONFIG_ZB_ZCZR`) và radio Native 15.4. Node Router cũng dùng ZCZR; N1.1/N2.1 dùng End Device (`CONFIG_ZB_ZED`). Script tự chọn cấu hình vai trò đúng theo `-Node`.

### Python logger

Cài Python 3 và `pyserial` một lần cho Python dùng để chạy logger:

```powershell
py -m pip install pyserial
```

Nếu logger báo không có module `serial`, chạy lệnh cài trên bằng đúng lệnh Python mà bạn dùng để chạy `wsn_node.py`.

### DHT11 và nguồn

- DATA DHT11 mặc định nối GPIO 4; đổi bằng `CONFIG_WSN_DHT_GPIO` trong `firmware/node/main/Kconfig.projbuild` nếu phần cứng khác.
- Nối VCC/GND đúng theo module và board. Driver bật pull-up nội bộ, nhưng mã nguồn khuyến nghị điện trở pull-up ngoài 4.7–10 kΩ cho DATA.
- DHT11 có độ phân giải 1 °C; code yêu cầu khoảng nghỉ tối thiểu 1.1 giây giữa các lần thử đọc.
- Dữ liệu `vbat` trong packet hiện bị cố định ở **3300 mV** (`VBAT_FIXED_MV` trong `firmware/node/main/main.c`), chưa phải điện áp pin đo thực tế.
- Nếu log có `Brownout detector was triggered`, board đang phát hiện brownout. Kiểm tra nguồn/cáp/board; không tắt brownout detector để bỏ qua lỗi.

## 4. Giao thức và hành vi firmware

Mạng Zigbee dùng channel 25, endpoint 1 và custom cluster `0xFC01`, được định nghĩa trong `components/wsn_protocol/include/wsn_protocol.h`. Packet ứng dụng dài 12 byte, gồm ID node nguồn, `seq`, uptime `ts`, nhiệt độ ×100, `vbat` và `flags`.

Các bit cờ gồm lỗi cảm biến, pin yếu, cảnh báo nhiệt và số relay đã chuyển tiếp. Các mã cảm biến gồm `NO_RESPONSE`, `BUS_LOW`, `TIMING`, `CHECKSUM`. Khi cảm biến lỗi, packet vẫn được gửi nhưng nhiệt độ là giá trị không hợp lệ; logger lưu nhiệt độ trống khi `sensor_ok=0`.

`wsn_alarm` bật cảnh báo khi nhiệt độ ra ngoài ngưỡng của node và chỉ tắt lại khi nhiệt độ trở vào vùng có hysteresis 1 °C. Ngưỡng hiện được khai báo trong `components/wsn_topology/wsn_topology.c`; N1/N1.1 dùng 2–8 °C, N dùng 18–30 °C, N2/N2.1 dùng 18–25 °C. Đây là các ngưỡng cấu hình mẫu, hãy sửa theo vị trí đo thực tế nếu cần.

Router khởi tạo hàng đợi relay dài 8 packet, kiểm tra packet có thuộc cây con, loại packet trùng theo node/seq trong cửa sổ 60 giây, rồi chuyển tiếp lên cha. Nếu hàng đợi đầy, packet bị drop và log `DROP`. Bộ đếm relay tối đa là 3.

Node mặc định gửi mỗi 5 giây (`CONFIG_WSN_PERIOD_S`). Bộ đếm `seq` bắt đầu từ 0 khi khởi động lại và tăng theo từng lần gửi. Node kiểm tra trạng thái gia nhập trước khi gửi. Zigbee steering thất bại sẽ được thử lại sau 2 giây; tín hiệu rời mạng sẽ kích hoạt thử lại sau 1 giây. Trường hợp mất sóng/cha nhưng stack chưa báo rời mạng không có vòng lặp ứng dụng riêng để buộc gia nhập lại.

Gateway in một dòng JSON cho mỗi packet telemetry và status node. Nó coi node là offline sau 20 giây không nhận packet (công thức hiện tại: `3 × 5 giây + 5 giây`) và chờ 60 giây khi mới khởi động trước khi báo node chưa gửi dữ liệu. Nếu đổi chu kỳ node, phải cập nhật `NODE_PERIOD_S` trong `firmware/gateway_coordinator/main/main.c` để ngưỡng offline phù hợp.

## 5. Build và nạp gateway

Trong ESP-IDF PowerShell:

```powershell
cd "D:\HUST\2026.1\Wireless Sensor\wsn_temperature_new\firmware\gateway_coordinator"
idf.py -p COM5 build flash monitor
```

Lệnh thực hiện build, nạp lên gateway COM5 và mở serial monitor. Khi log có `Da tao mang thanh cong` hoặc `Khoi dong lai, da co mang`, gateway đã sẵn sàng. Partition table tùy chỉnh phải có `zb_storage` và `zb_fct`; log boot cần liệt kê cả hai. Nếu thấy `Failed to find zb_storage partition`, kiểm tra project đang dùng đúng `sdkconfig.defaults` và `partitions.csv`.

Để thoát monitor nhấn **Ctrl+]**. Việc thoát monitor không tắt firmware trên board. Cần đóng monitor trước khi mở logger Python trên COM5 vì Windows chỉ cho một chương trình giữ cổng serial tại một thời điểm.

## 6. Build, nạp và xem log node

Mở ESP-IDF PowerShell tại thư mục gốc repository:

```powershell
cd "D:\HUST\2026.1\Wireless Sensor\wsn_temperature_new"
```

Ví dụ build, nạp N trên COM7 và mở monitor:

```powershell
.\tools\build_node.ps1 -Node n -Port COM7
```

Các lệnh theo ánh xạ cổng hiện tại:

```powershell
.\tools\build_node.ps1 -Node n -Port COM7
.\tools\build_node.ps1 -Node n1 -Port COM8
.\tools\build_node.ps1 -Node n1_1 -Port COM10
```

Với N2/N2.1, thay COMx bằng cổng thực tế. Bỏ `-Port` nếu chỉ muốn build:

```powershell
.\tools\build_node.ps1 -Node n1
```

Script xóa `firmware/node/build/<node>/sdkconfig` trước mỗi lần build để các defaults được áp dụng lại. Vì vậy không dựa vào `menuconfig` trong build riêng để giữ cấu hình. Hãy chỉnh `firmware/node/sdkconfig.defaults`, `firmware/node/cfg/<node>.defaults`, `cfg/role_router.defaults` hoặc `cfg/role_ed.defaults`, tùy cấu hình. Target đang đặt ở `firmware/node/sdkconfig.defaults`; đổi target thì sửa cấu hình tại đó rồi build lại. Mỗi lần script build, cấu hình node ID/cha/vai trò lấy từ defaults và role tương ứng.

Các log quan trọng:

- `Da gia nhap mang` hoặc `Khoi dong lai, da co mang`: node đã tham gia hoặc khôi phục mạng.
- `Chua thay mang, quet lai sau 2 s...`: đang thử tìm mạng; kiểm tra gateway/cha, channel và địa chỉ cha.
- `SEND ...`: node đã tạo và gửi packet.
- `FORWARD ...`: router chuyển tiếp packet từ node con.
- `SENSOR_ERROR` hoặc `[SENSOR]`: lỗi đọc cảm biến; xem mã `NO_RESPONSE`, `BUS_LOW`, `TIMING`, `CHECKSUM`.
- `Brownout detector was triggered`: brownout/reset do nguồn hoặc board; không phải lỗi đọc DHT11.

## 7. Thứ tự khởi động toàn mạng

1. Nạp và bật gateway trước; để firmware chạy và chờ log gateway tạo/khôi phục mạng.
2. Nạp/bật N; chờ `Da gia nhap mang` rồi `SEND N -> GW`.
3. Nạp/bật N1 và/hoặc N2. Đảm bảo `WSN_PARENT_ADDR` của chúng khớp short address N đang in log.
4. Nạp/bật N1.1 sau N1, hoặc N2.1 sau N2. Địa chỉ cha trong defaults phải khớp short address router cha. N2.1 hiện chưa được cấu hình địa chỉ cha hợp lệ.
5. Kiểm tra trên gateway có JSON `telemetry` cho các node. Gateway nhận packet của node con thông qua chuỗi router; không cần nối serial các node vào máy tính để logger ghi dữ liệu.

Địa chỉ Zigbee được lưu trên node. Nếu xóa mạng hoặc factory reset coordinator, kiểm tra lại địa chỉ short của cha và cập nhật defaults rồi nạp lại các node con. Đừng nhầm địa chỉ short Zigbee với COM port.

## 8. Ghi log và tạo báo cáo bằng `wsn_node.py`

Logger phải mở **COM5 của gateway**. Firmware tiếp tục chạy trên board; logger Python và gateway hoạt động song song, nhưng ESP-IDF monitor và Python logger không thể cùng mở COM5. Đóng monitor gateway bằng **Ctrl+]**, không cần tắt nguồn gateway.

Tại thư mục gốc repo, chạy:

```powershell
py wsn_node.py --port COM5
```

Chương trình hỏi mã bài test, kịch bản và khoảng cách. Nhấn Enter để nhận mặc định hoặc nhập giá trị, ví dụ:

```text
Ma bai test [T2]: T3
Ten kich ban [gan]: xuyen_tuong
Khoang cach (m): 5
```

Các tùy chọn logger:

| Tùy chọn | Ý nghĩa | Mặc định / ví dụ |
|---|---|---|
| `--port` | COM gateway (bắt buộc) | `--port COM5` |
| `--baud` | Baud serial | `115200` |
| `--out` | Thư mục gốc lưu kết quả | `wsn_logs` |
| `--nodes` | ID node cần đưa vào báo cáo, phân cách bằng dấu phẩy | `--nodes 3,1,5` |
| `--expected` | Số packet kỳ vọng mỗi node; `0` dùng khoảng seq quan sát được | `100` |

Ví dụ đo N, N1, N1.1 trong bài T3, kịch bản gần, cách 1 m, kỳ vọng 100 packet/node:

```powershell
py wsn_node.py --port COM5 --nodes 3,1,5 --expected 100
```

Nếu bỏ `--nodes`, logger tự thêm node khi nhận telemetry và đưa node đó vào tổng kết. `--expected` mặc định là 0. Logger **không tự dừng** khi đủ số packet; nhấn **Ctrl+C** để kết thúc lần đo, đóng file và ghi báo cáo. Khi gateway tắt/mất COM, logger thử kết nối lại mỗi 2 giây; nhấn Ctrl+C để dừng.

Để đo PDR của 100 packet ngay từ đầu một chu kỳ, chạy logger trước, rồi khởi động lại các node cần đo để `seq` bắt đầu từ 0. Nếu logger bắt đầu giữa chừng, packet đã phát trước đó không được thu. Nếu node tự reset trong lúc đo, báo cáo sẽ ghi chú reset và cần cân nhắc chạy lại phép đo.

### File đầu ra

Mỗi lần chạy tạo một thư mục riêng, ví dụ `wsn_logs/T3_xuyen_tuong_5m_20261216_150000/`:

- `config.json`: cấu hình/nhãn lần đo.
- `all_nodes.csv`: telemetry của tất cả node nhận được.
- `node_<id>_<name>.csv`: telemetry riêng từng node.
- `wsn_data.db`: SQLite với bảng `telemetry` và `node_status`.
- `summary.csv`: tổng kết PDR, mất liên tiếp, offline và kết quả theo mục tiêu.
- `wsn_logs/tong_hop.csv`: các dòng tổng kết nối tiếp từ các lần đo.

CSV được flush khi ghi telemetry. Đóng CSV/summary đang mở trong Excel nếu gặp `PermissionError`; kiểm tra không còn logger cũ đang chạy. Dùng Ctrl+C để cho chương trình đóng file và ghi summary sạch.

### Cách hiểu PDR và giới hạn số liệu

Logger ước lượng số packet phát từ dải `seq` quan sát được: `tx = seq cuối - seq đầu + 1`, số nhận là số seq duy nhất nhận được; `PDR = rx / tx × 100%`. Nó xử lý seq quay vòng và chia đoạn khi phát hiện node reset. Đây là ước lượng từ sequence, không phải bộ đếm ACK phát thực tế. `--expected 100` giới hạn cửa sổ thống kê còn 100 seq khi đủ mẫu và node không reset; nếu chưa đủ sẽ ghi `CHUA DU MAU`.

Mục tiêu PDR hiện hard-code trong `wsn_node.py`: 95% cho 1 hop, 90% cho 2 và 3 hop. Trường RTT/RSSI/LQI đang có trong schema nhưng firmware gateway hiện không gửi các trường này; chúng để trống, nên kết quả `DAT/KHONG DAT` hiện chủ yếu dựa vào PDR. `T6` được in với nhãn `XEM THOI GIAN PHAT HIEN`; logger lưu trạng thái offline và thời gian phát hiện mà gateway cung cấp, nhưng không tự tạo tình huống lỗi.

## 9. Đổi chu kỳ gửi hoặc cấu hình topology

Chu kỳ hiện tại là 5 giây trong `firmware/node/main/Kconfig.projbuild` (`CONFIG_WSN_PERIOD_S`). Khi tăng/giảm, thêm hoặc sửa `CONFIG_WSN_PERIOD_S=<giây>` trong defaults của các node cần đổi, rồi build và nạp lại chúng. Đồng thời sửa `NODE_PERIOD_S` trong `firmware/gateway_coordinator/main/main.c`; nếu không, ngưỡng offline của gateway sẽ không khớp. Logger không có tùy chọn chu kỳ; `--expected` là số packet cần thống kê, không phải thời gian gửi.

Khi thay cây mạng, sửa `components/wsn_topology/wsn_topology.c` và các ID/role trong `wsn_topology.h`; đồng bộ `NODES`/`TOPO_HOP` trong `wsn_node.py`, node defaults, và địa chỉ cha. Đảm bảo router có firmware cấu hình ZCZR, End Device có ZED, và relay parent có short address đúng.

## 10. Khắc phục sự cố thường gặp

| Hiện tượng | Kiểm tra |
|---|---|
| `Could not open COMx` khi flash/logger | Cắm board bằng cáp USB dữ liệu; kiểm tra COM trong Device Manager; đóng monitor/logger khác đang giữ cổng. |
| Node báo `Chua thay mang` | Gateway/cha phải bật trước; xác nhận channel 25, role firmware và `WSN_PARENT_ADDR` đúng short address cha. |
| Node con không xuất hiện ở gateway | Kiểm tra node cha đang chạy, đã gia nhập mạng, relay có log `FORWARD`, và địa chỉ cha đúng. |
| `NODE_OFFLINE` | Gateway không nhận packet trong timeout; kiểm tra nguồn, vùng phủ sóng, node cha/relay và log `SEND`. Trạng thái này không tự chứng minh board mất nguồn. |
| `ERR(NO_RESPONSE)` / `TIMING` / `CHECKSUM` | Kiểm tra 3.3 V, GND, GPIO DATA 4, pull-up ngoài, dây ngắn và cảm biến. Packet vẫn có thể được gửi nhưng nhiệt độ không hợp lệ. |
| `Brownout detector was triggered` | Thử nguồn/cáp tốt, đo 3V3 ngay trên board khi radio hoạt động, tháo dây ngoại vi để cô lập; nếu vẫn còn thì thử board khác. |
| `PermissionError` khi mở CSV | Đóng file trong Excel, dừng logger cũ hoặc đặt `--out` sang thư mục khác. |
| Logger thiếu `serial` | Chạy `py -m pip install pyserial` cho đúng Python interpreter. |

## 11. Các file nên sửa theo mục đích

| Muốn thay đổi | File |
|---|---|
| ID node, quan hệ cha-con, role, ngưỡng nhiệt | `components/wsn_topology/wsn_topology.h` và `wsn_topology.c` |
| Kênh Zigbee, cluster, packet/flags | `components/wsn_protocol/include/wsn_protocol.h` |
| GPIO DATA và chu kỳ node | `firmware/node/main/Kconfig.projbuild` |
| ID/địa chỉ cha từng node | `firmware/node/cfg/*.defaults` |
| Cấu hình role Router/End Device | `firmware/node/cfg/role_router.defaults`, `role_ed.defaults` |
| Thời gian timeout offline gateway | `firmware/gateway_coordinator/main/main.c` |
| Ngưỡng PDR, hop và xử lý báo cáo | `wsn_node.py` |
| Cách build/flash node | `tools/build_node.ps1` |
