# WSN Temperature

Firmware ESP-IDF (ESP32-C6) cho mạng cảm biến nhiệt độ Zigbee:

- Một **gateway** đóng vai Coordinator.
- Năm **node** đọc DHT11. Node Router vừa gửi số đo của chính nó, vừa chuyển tiếp (relay) packet của các node con lên node cha.
- Gateway in mỗi packet nhận được thành một dòng JSON qua UART.
- Chương trình Python `wsn_node.py` trên máy tính đọc các dòng JSON này, lưu vào CSV/SQLite và tính PDR theo số thứ tự packet (`seq`).

---

## 1. Tổng quan và cấu trúc thư mục

```text
wsn_temperature_new/
├── components/                     # Component ESP-IDF dùng chung cho gateway và node
│   ├── wsn_protocol/               # Packet 12 byte wsn_pkt_t, kênh/cluster/endpoint, bit flags
│   ├── wsn_topology/               # Bảng cây mạng: ID, cha, tầng, vai trò, tên, ngưỡng nhiệt
│   ├── wsn_sensor/                 # Driver DHT11 bit-bang qua GPIO open-drain
│   ├── wsn_alarm/                  # Cảnh báo ngưỡng nhiệt có hysteresis
│   ├── wsn_relay/                  # Hàng đợi + chống trùng + chuyển tiếp packet (chỉ Router)
│   └── wsn_zb/                     # Khởi tạo stack Zigbee, tạo/gia nhập mạng, gửi/nhận packet
│       └── idf_component.yml       # esp-zigbee-lib / esp-zboss-lib ~1.6.0
├── firmware/
│   ├── gateway_coordinator/        # Project ESP-IDF của gateway
│   │   ├── main/main.c             # Nhận packet, theo dõi online/offline, in JSON
│   │   ├── partitions.csv          # Có zb_storage, zb_fct
│   │   └── sdkconfig.defaults      # esp32c6, Zigbee ZCZR, radio native
│   └── node/                       # Project ESP-IDF dùng chung cho mọi node
│       ├── main/main.c             # Vòng lặp đo – đóng gói – gửi
│       ├── main/Kconfig.projbuild  # WSN_NODE_ID, WSN_PARENT_ADDR, WSN_DHT_GPIO, WSN_PERIOD_S
│       ├── cfg/<node>.defaults     # ID và short address cha của từng node
│       ├── cfg/role_router.defaults# CONFIG_ZB_ZCZR=y
│       ├── cfg/role_ed.defaults    # CONFIG_ZB_ZED=y
│       ├── partitions.csv
│       └── sdkconfig.defaults
├── tools/build_node.ps1            # Build (và nạp + monitor) cho một node
├── wsn_node.py                     # Logger + báo cáo PDR trên PC
└── wsn_logs/                       # Kết quả đo (bị .gitignore)
```

Các file và thư mục không thuộc mã nguồn:

| Đường dẫn | Ghi chú |
|---|---|
| `build/`, `firmware/node/build/<node>/` | Thư mục build do ESP-IDF và script tạo ra. |
| `firmware/node/build_n/`, `build_n311/`, `build_n_py311/` | Thư mục build cũ. Script hiện tại **không dùng** chúng; có thể xóa. |
| `managed_components/` | Thư viện Zigbee do Component Manager tải về theo `dependencies.lock`. Bản đang khóa là 1.6.9, chạy với IDF 5.4.2. |
| `CMakeLists.txt`, `sdkconfig`, `dependencies.lock` ở thư mục gốc | Phần còn lại của project gốc `wsn_temperature_new`, không có thư mục `main`. **Không build ở thư mục gốc.** Hãy build trong `firmware/gateway_coordinator` hoặc dùng script cho node. |
| `sdkconfig.ci` | File rỗng, không được dùng. |

Không sửa file trong `build/` hay `managed_components/` để thay đổi cấu hình.

---

## 2. Topology mạng

Cây mạng được khai báo trong `components/wsn_topology/wsn_topology.c` (bảng `s_topo`). Các ID nằm trong `wsn_topology.h`.

```mermaid
graph BT
    N11["N1.1 (id 5)<br/>End Device"] --> N1["N1 (id 1)<br/>Router"]
    N21["N2.1 (id 6)<br/>End Device"] --> N2["N2 (id 2)<br/>Router"]
    N1 --> N["N (id 3)<br/>Router"]
    N2 --> N
    N --> GW["GW (id 0)<br/>Coordinator, 0x0000"]
```

| Tên | ID | Tầng | Vai trò | Cha | Ngưỡng cảnh báo (°C) | Tham số `-Node` | File cfg |
|---|---:|---:|---|---|---|---|---|
| GW | 0 | 0 | Coordinator | — | — | (project gateway) | — |
| N | 3 | 1 | Router | GW | 18 – 30 | `n` | `n.defaults` |
| N1 | 1 | 2 | Router | N | 2 – 8 | `n1` | `n1.defaults` |
| N2 | 2 | 2 | Router | N | 18 – 25 | `n2` | `n2.defaults` |
| N1.1 | 5 | 3 | End Device | N1 | 2 – 8 | `n1_1` | `n1_1.defaults` |
| N2.1 | 6 | 3 | End Device | N2 | 18 – 25 | `n2_1` | `n2_1.defaults` |

ID 4 được để trống (trước đây dành cho N4). Ngưỡng 2–8 °C của N1/N1.1 là giá trị mẫu cho kịch bản tủ lạnh. Nếu đặt hai node này ở nhiệt độ phòng thì cờ ALARM sẽ luôn bật.

### Địa chỉ cha (`CONFIG_WSN_PARENT_ADDR`)

Đây là **short address Zigbee 16 bit** của node cha, không phải cổng COM. Mỗi node in short address của mình trong log khi gia nhập mạng, ví dụ `Da gia nhap mang. PAN ID: 0x...., Short Addr: 0x....`.

| Node | Giá trị hiện tại | Ý nghĩa |
|---|---|---|
| N | `0x0000` | Cha là GW, nên code luôn dùng `0x0000` và bỏ qua giá trị cấu hình. |
| N1, N2 | `0x029c` | Short address của N. |
| N1.1 | `0xa91c` | Short address của N1. |
| N2.1 | `0x0000` | **Chưa cấu hình.** Cha của N2.1 không phải GW mà địa chỉ vẫn là `0x0000`, nên `app_main` in lỗi `chua dien dia chi cua N2 vao CONFIG_WSN_PARENT_ADDR` và **thoát luôn**. N2.1 sẽ không gia nhập mạng và không gửi gì. Hãy điền short address của N2 trước khi nạp. |

Khi gateway tạo mạng mới (factory reset hoặc xóa flash), short address có thể thay đổi. Lúc đó cần đọc lại log của từng node cha, sửa `cfg/*.defaults` rồi build và nạp lại các node con.

### Cổng COM trên máy phát triển

| Board | Cổng |
|---|---|
| Gateway | COM5 |
| N | COM7 |
| N1 | COM8 |
| N1.1 | COM10 |
| N2, N2.1 | Chưa xác định (xem Device Manager) |

---

## 3. Luồng dữ liệu end-to-end

### 3.1 Bức tranh tổng thể: hành trình của một số đo

Ví dụ dưới đây theo dõi **một lần đo nhiệt độ của N1.1**, node xa gateway nhất (3 hop). Với các node khác, dữ liệu đi theo cùng cách, chỉ ít chặng relay hơn. Ví dụ N gửi thẳng lên GW.

```text
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ ① NODE N1.1 (End Device) — đo và gửi                                     │
 │    DHT11 ──xung điện──► wsn_sensor.c : đọc ra 24.0 °C                    │
 │                        wsn_alarm.c  : có vượt ngưỡng không?              │
 │                        wsn_protocol.c: đóng gói thành 12 byte            │
 │                        wsn_zb.c     : gửi qua Zigbee tới cha (N1)        │
 └───────────────────────────────┬──────────────────────────────────────────┘
                                 │ sóng Zigbee, 12 byte, relay_cnt = 0
                                 ▼
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ ② NODE N1 (Router) — chuyển tiếp                                         │
 │    wsn_zb.c    : nhận 12 byte                                            │
 │    wsn_relay.c : N1.1 có phải con của mình? có trùng không? → xếp hàng   │
 │                  tăng relay_cnt lên 1 → gửi tiếp tới cha (N)             │
 └───────────────────────────────┬──────────────────────────────────────────┘
                                 │ relay_cnt = 1
                                 ▼
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ ③ NODE N (Router) — chuyển tiếp (giống ②)                                │
 │    relay_cnt tăng lên 2 → gửi tới GW (địa chỉ 0x0000)                    │
 └───────────────────────────────┬──────────────────────────────────────────┘
                                 │ relay_cnt = 2
                                 ▼
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ ④ GATEWAY (Coordinator)                                                  │
 │    wsn_zb.c            : nhận 12 byte                                    │
 │    gateway main.c      : giải mã → in 1 dòng JSON ra cổng USB (COM5)     │
 │    (song song)         : task giám sát in JSON khi node mất tín hiệu     │
 └───────────────────────────────┬──────────────────────────────────────────┘
                                 │ dây USB, 115200 baud, mỗi packet 1 dòng
                                 ▼
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ ⑤ MÁY TÍNH — wsn_node.py                                                 │
 │    đọc dòng JSON → ghi CSV + SQLite → đếm seq để tính PDR                │
 │    Ctrl+C → ghi summary.csv và tong_hop.csv                              │
 └──────────────────────────────────────────────────────────────────────────┘
```

Router (N, N1, N2) làm **hai việc song song**: đo và gửi số đo của chính nó (giống ①), đồng thời chuyển tiếp packet của node con (②, ③).

### 3.2 Dữ liệu đổi "hình dạng" qua từng chặng

Vẫn là con số 24 °C đó, nhưng ở mỗi chặng nó được biểu diễn khác nhau:

| Chặng | Dạng dữ liệu | Ví dụ |
|---|---|---|
| Dây DATA của DHT11 | 40 xung điện. Xung cao ngắn (~27 µs) là bit 0, xung dài (~70 µs) là bit 1 | `_‾_‾‾‾_‾_...` |
| Trong RAM của node | 5 byte DHT11 → struct `wsn_sensor_sample_t` | `temp_c = 24.0`, `hum_pct = 60.0` |
| Gói tin trên sóng Zigbee | Struct `wsn_pkt_t`, 12 byte, little-endian | `05 2A00 FA470300 6009 E40C 00` |
| Sau 2 lần relay (tới GW) | Vẫn 12 byte đó, chỉ khác byte `flags` (bit 6–7 = 2) | `... E40C 80` |
| Cổng USB của gateway | Một dòng chữ JSON | `{"type":"telemetry","node_id":5,"temp":24.00,...,"hop":3}` |
| Trên máy tính | Một dòng CSV + một bản ghi SQLite | `2026-12-16T14:54:02.123,...,24.0,...` |
| Cuối lần đo | Một dòng tổng kết cho mỗi node | `N1.1, hop 3, nhận 98/100, PDR 98%, DAT` |

Cách đọc 12 byte trong ví dụ trên:

```text
05          → node_id = 5           (N1.1)
2A 00       → seq     = 0x002A = 42
FA 47 03 00 → ts      = 0x000347FA = 215034 ms (node đã chạy ~3,6 phút)
60 09       → temp    = 0x0960 = 2400 → 24.00 °C
E4 0C       → vbat    = 0x0CE4 = 3300 mV
00 / 80     → flags   = 0x00 khi rời N1.1; 0x80 (relay_cnt = 2) khi tới GW
```

### 3.3 Luồng dữ liệu chi tiết theo từng phần

#### 3.3.1 Đọc cảm biến: `components/wsn_sensor/wsn_sensor.c`

1. `wsn_sensor_init(CONFIG_WSN_DHT_GPIO)` cấu hình chân ở chế độ `GPIO_MODE_INPUT_OUTPUT_OD` và bật pull-up nội.
2. `dht11_read_once()` thực hiện một lần đọc:
   - Kiểm tra mức nghỉ của DATA. Nếu DATA đang ở mức 0 thì trả về `BUS_LOW`.
   - Kéo DATA xuống thấp 20 ms để gửi tín hiệu start.
   - Chờ DHT11 phản hồi. Nếu không thấy phản hồi thì trả về `NO_RESPONSE`.
   - Đọc 40 bit. Bit có độ dài mức cao lớn hơn 48 µs là bit 1. Nếu lệch thời gian thì trả về `TIMING`.
   - Kiểm tra checksum. Nếu sai thì trả về `CHECKSUM`.
3. `wsn_sensor_read()` thử tối đa **3 lần**. Sau mỗi lần lỗi, hàm nghỉ **1,1 s** (`DHT_MIN_PERIOD_MS`). Sau 3 lần đọc lỗi liên tiếp, trạng thái "phát hiện cảm biến" chuyển sang mất và log in `[SENSOR] ...`.
4. Kết quả là `wsn_sensor_sample_t { temp_c, hum_pct }` cùng mã trạng thái `wsn_sensor_status_t`. Giá trị của mã trạng thái trùng với `WSN_SENSOR_ERR_*`. Độ ẩm chỉ được đọc ra, **không được gửi đi**.

#### 3.3.2 Vòng lặp node: `firmware/node/main/main.c`

1. Tra `CONFIG_WSN_NODE_ID` trong bảng topology để biết vai trò, cha và ngưỡng nhiệt của node.
2. Xác định địa chỉ cha. Nếu cha là GW thì dùng `0x0000`; nếu không thì dùng `CONFIG_WSN_PARENT_ADDR`.
3. Nếu node có con thì gọi `wsn_relay_start()` và đăng ký `on_rx = wsn_relay_on_rx`.
4. Gọi `wsn_sensor_init()`, sau đó `wsn_zb_start()`.
5. Chờ 6 s rồi gọi `wsn_sensor_probe()` để thử đọc cảm biến một lần lúc khởi động.
6. Vòng lặp vô hạn, mỗi vòng:
   - Chờ `CONFIG_WSN_PERIOD_S` giây.
   - Nếu `wsn_zb_is_joined()` trả về false thì bỏ qua vòng này. Khi đó `seq` **không tăng**.
   - Gọi `wsn_sensor_read()`. Nếu đọc thành công thì gọi `wsn_alarm_update()`. Nếu lỗi thì giữ nguyên trạng thái cảnh báo cũ.
   - `wsn_pkt_make()` đóng gói `node_id`, `seq++`, `ts` (uptime tính bằng ms), `vbat` (cố định **3300 mV**, `VBAT_FIXED_MV`), mã lỗi, nhiệt độ và trạng thái alarm.
   - `wsn_zb_send(parent, &pkt)` gửi packet đi, rồi in log `SEND <node> -> <cha> | seq=..., temp=..., flags=..., tsn=...`.

Chu kỳ gửi thực tế là `CONFIG_WSN_PERIOD_S` cộng thời gian đọc cảm biến, vì code dùng `vTaskDelay` chứ không dùng `vTaskDelayUntil`. Khi DHT11 đọc tốt, mỗi vòng dài hơn khoảng 25 ms. Khi DHT11 lỗi, mỗi vòng dài thêm khoảng 3,4 s. Packet đầu tiên được gửi khoảng 11 s sau khi khởi động.

#### 3.3.3 Định dạng packet `wsn_pkt_t`: `components/wsn_protocol/include/wsn_protocol.h`

Struct `packed`, đúng 12 byte (có `_Static_assert` kiểm tra), little-endian (ESP32-C6):

| Byte | Trường | Kiểu | Ý nghĩa |
|---:|---|---|---|
| 0 | `node_id` | `uint8_t` | ID node **nguồn**. Relay giữ nguyên trường này. |
| 1–2 | `seq` | `uint16_t` | Số thứ tự. Bắt đầu từ 0 sau mỗi lần reset, quay vòng sau 65535. |
| 3–6 | `ts` | `uint32_t` | Uptime của node nguồn (ms). |
| 7–8 | `temp_c_x100` | `int16_t` | Nhiệt độ × 100 (cắt phần lẻ). Bằng **0** khi có lỗi cảm biến. |
| 9–10 | `vbat_mv` | `uint16_t` | Điện áp pin (mV). Hiện cố định 3300. |
| 11 | `flags` | `uint8_t` | Xem bảng bên dưới. |

| Bit `flags` | Macro | Ý nghĩa |
|---|---|---|
| 0 | `WSN_FLAG_SENSOR_ERR` | Lỗi cảm biến. |
| 1 | `WSN_FLAG_LOW_BAT` | Pin yếu. Đã định nghĩa nhưng **chưa có code nào bật bit này**. |
| 2 | `WSN_FLAG_ALARM` | Nhiệt độ vượt ngưỡng (có hysteresis). |
| 3–5 | `WSN_SENSOR_ERR_MASK` | Mã lỗi: 1 `NO_RESPONSE`, 2 `BUS_LOW`, 3 `TIMING`, 4 `CHECKSUM`. |
| 6–7 | `WSN_RELAY_CNT_MASK` | Số lần đã relay (0–3, dừng tăng ở 3). Số hop ứng dụng = `relay_cnt + 1`. |

Cách gói tin được truyền qua Zigbee (`wsn_zb_send()` trong `components/wsn_zb/wsn_zb.c`):

- Hàm gọi là `esp_zb_zcl_custom_cluster_cmd_req`.
- Chế độ địa chỉ `16_ENDP_PRESENT`, gửi **unicast tới short address** của cha.
- Endpoint nguồn và đích đều là 1; profile HA (`0x0104`); cluster `0xFC01`; `custom_cmd_id = 0x00`; hướng client → server.
- Payload là 12 byte của struct.
- Kênh cố định **25** (`esp_zb_set_primary_network_channel_set(1 << 25)`).
- Hàm chỉ trả về TSN. **Không có ACK hay gửi lại ở tầng ứng dụng.**

#### 3.3.4 Nhận và relay ở Router: `components/wsn_relay/wsn_relay.c`

1. Stack Zigbee gọi `zb_action_handler` → `handle_custom_cmd()`. Hàm này kiểm tra endpoint, cluster và kích thước payload (≥ 12 byte), rồi `memcpy` payload ra `wsn_pkt_t` và gọi `on_rx(pkt, src_short)`.
2. `wsn_relay_on_rx()` chạy trong ngữ cảnh của stack Zigbee:
   - Kiểm tra `node_id` có thuộc cây con của node hiện tại không (`wsn_topo_is_descendant`). Nếu không thì log `REJECT`.
   - Chống trùng theo cặp (node nguồn, `seq`): mỗi node nguồn nhớ 16 `seq` gần nhất, coi là trùng nếu cùng `seq` đã thấy trong **60 s**. Nếu trùng thì log `DUP`.
   - Đưa packet vào hàng đợi dài **8**. Nếu hàng đợi đầy thì log `DROP`.
3. Task `forward_task` (ưu tiên 4) lấy packet ra khỏi hàng đợi:
   - Nếu node chưa ở trong mạng thì bỏ packet (`DROP`).
   - Nếu đã ở trong mạng thì tăng `relay_cnt` bằng `wsn_pkt_inc_relay()`, gửi lên cha bằng `wsn_zb_send(parent_short)` và log `FORWARD ... (rx= fwd= dup= rej= drop=)`.

Việc relay này diễn ra ở **tầng ứng dụng**. Bên dưới, mỗi lần unicast từ con lên cha vẫn có thể đi qua mesh routing của Zigbee qua nhiều hop vô tuyến. End Device cũng có thể gia nhập mạng qua một router khác với cha logic của nó. Vì vậy `hop` trong báo cáo là số hop **logic**, không phải số hop vô tuyến.

#### 3.3.5 Gateway: `firmware/gateway_coordinator/main/main.c`

`on_rx()` được `wsn_zb` gọi khi có packet tới:

1. Bỏ packet nếu `node_id` không có trong topology hoặc là GW.
2. Đánh dấu `dup=1` nếu `seq` bằng `seq` của packet trước đó từ cùng node. Gateway chỉ so với packet liền trước và vẫn in packet trùng ra.
3. Cập nhật trạng thái online và `last_seen` của node. Nếu node chuyển từ UNKNOWN hoặc OFFLINE sang online, in JSON `node_status` với `online`.
4. In một dòng JSON `telemetry`. Mutex `s_out_mutex` đảm bảo các dòng không bị chen lẫn nhau.

`node_watchdog_task()` chạy mỗi 1 s:

- Nếu một node đang ONLINE mà không nhận được packet trong `NODE_OFFLINE_TIMEOUT_MS = (3 × NODE_PERIOD_S + 5) s` (20 s với chu kỳ 5 s), gateway in `node_status` offline với `reason="data_timeout"`.
- Nếu sau `NODE_STARTUP_GRACE_MS = 60 s` từ lúc khởi động mà vẫn chưa nhận packet nào từ một node, gateway in offline với `reason="startup_no_data"`.

Đầu ra là UART console mặc định của gateway (`CONFIG_ESP_CONSOLE_UART_DEFAULT`), baud **115200**. Các dòng log ESP-IDF như `I (...) GW_COORD: ...` cũng đi chung UART với JSON.

**JSON `telemetry`** (một dòng):

```json
{"type":"telemetry","node_id":5,"name":"N1.1","seq":42,"ts":215034,"temp":24.00,
 "sensor_ok":true,"sensor_error_code":0,"sensor_error":null,"vbat":3300,"flags":128,
 "src_addr":"0xA91C","relay_cnt":2,"hop":3,"dup":0}
```

| Trường | Nguồn |
|---|---|
| `temp` | `temp_c_x100 / 100` (in 2 chữ số thập phân). Là `null` nếu có lỗi cảm biến. |
| `sensor_ok`, `sensor_error_code`, `sensor_error` | Lấy từ bit 0 và bit 3–5 của `flags`. `sensor_error` là tên lỗi dạng chuỗi hoặc `null`. |
| `src_addr` | Short address của **chặng cuối** (node vừa gửi trực tiếp tới GW, thường là N), không phải node nguồn. |
| `relay_cnt`, `hop` | Lấy từ bit 6–7 của `flags`; `hop = relay_cnt + 1`. |
| `dup` | 1 nếu `seq` trùng với packet liền trước của cùng node. |

**JSON `node_status`**:

```json
{"type":"node_status","node_id":1,"name":"N1","parent_id":3,"status":"offline",
 "reason":"data_timeout","last_seen_age_ms":20012}
```

`reason` nhận một trong các giá trị `packet_received`, `data_timeout`, `startup_no_data`. `last_seen_age_ms` là `null` khi `reason="startup_no_data"`.

#### 3.3.6 Logger PC: `wsn_node.py`

1. Mở cổng serial với DTR/RTS = False để không reset board, rồi xóa buffer cũ.
2. Đọc từng dòng, tìm ký tự `{` đầu tiên rồi `json.loads` phần còn lại. Dòng log thường bị bỏ qua.
3. `Run.handle()` xử lý từng message:
   - **`node_status`**: ghi vào bảng SQLite `node_status` và cập nhật số lần offline, thời gian phát hiện mất node (`last_seen_age_ms`, bỏ qua `startup_no_data`) và tổng thời gian offline.
   - **`telemetry`**: tạo một dòng theo `CSV_FIELDS`. Nếu `sensor_ok=0` thì để `temp` trống. Ghi dòng này vào `all_nodes.csv`, `node_<id>_<name>.csv` và bảng SQLite `telemetry`. Đồng thời đưa `seq` vào `NodeStats.add()` để tính PDR.
4. Khi nhấn Ctrl+C, `Run.close()` tính tổng kết, ghi `summary.csv` của lần đo và nối thêm dòng vào `wsn_logs/tong_hop.csv`.

Cột của CSV và bảng `telemetry`:
`pc_time, pc_epoch, scenario, node_id, name, seq, ts, temp, sensor_ok, sensor_error_code, sensor_error, vbat, flags, src_addr, relay_cnt, hop, rtt_ms, rssi, lqi, dup`.
Gateway hiện **không gửi** `rtt_ms`, `rssi`, `lqi`, nên ba cột này luôn trống.

### 3.4 Vai trò của từng file

#### Component dùng chung (`components/`)

Các component này được cả gateway và node dùng chung. Nhờ vậy, những gì hai bên phải giống nhau, như định dạng packet và topology, chỉ được định nghĩa **một lần**.

| File | Mục đích (vì sao cần nó) | Tác dụng (nó làm gì) | Ai dùng |
|---|---|---|---|
| `wsn_protocol/include/wsn_protocol.h`, `wsn_protocol.c` | Là **"hợp đồng" chung** giữa node, router và gateway. Mọi bên phải hiểu 12 byte theo cùng một cách, nếu không gateway sẽ giải mã sai. | Định nghĩa struct `wsn_pkt_t` 12 byte, kênh 25, cluster `0xFC01`, endpoint 1 và ý nghĩa từng bit `flags`. `wsn_pkt_make()` đóng gói một số đo; `wsn_pkt_inc_relay()` tăng bộ đếm relay. | Node, router, gateway |
| `wsn_topology/include/wsn_topology.h`, `wsn_topology.c` | **Bản đồ mạng duy nhất.** Thay vì mỗi firmware tự ghi cứng "ai là cha của ai", mọi nơi tra cùng một bảng. | Bảng `s_topo` gồm ID, cha, tầng, vai trò, tên và ngưỡng nhiệt. Các hàm tra cứu: `wsn_topo_get()` lấy thông tin node, `wsn_topo_has_children()` hỏi node có phải Router không, `wsn_topo_is_descendant()` hỏi node X có thuộc nhánh của mình không. | Node (biết mình là ai), relay (lọc packet), gateway (tên node, danh sách cần giám sát) |
| `wsn_sensor/include/wsn_sensor.h`, `wsn_sensor.c` | **Tách phần cứng ra khỏi logic.** `main.c` chỉ cần gọi "đọc nhiệt độ", không phải biết chi tiết giao thức xung của DHT11. Đổi sang cảm biến khác chỉ cần sửa file này. | Driver DHT11 bit-bang: gửi start, đo độ dài xung, ghép 40 bit, kiểm tra checksum, thử lại 3 lần. Phân loại lỗi thành 4 mã (`NO_RESPONSE`, `BUS_LOW`, `TIMING`, `CHECKSUM`) để biết hỏng ở đâu. | Node |
| `wsn_alarm/include/wsn_alarm.h`, `wsn_alarm.c` | **Chống cảnh báo nhấp nháy.** DHT11 dao động ±1 °C quanh ngưỡng. Không có hysteresis thì cờ ALARM sẽ bật/tắt liên tục. | Bật cảnh báo khi nhiệt độ ra ngoài `[low, high]`; chỉ tắt khi nhiệt độ quay lại bên trong `[low+1, high−1]`. | Node |
| `wsn_zb/include/wsn_zb.h`, `wsn_zb.c` | **Giấu sự phức tạp của Zigbee.** Stack ESP Zigbee cần rất nhiều bước cài đặt. File này gói tất cả lại thành 4 hàm đơn giản: start, gửi, nhận, hỏi trạng thái. | Khởi tạo NVS và radio. Tạo endpoint và cluster. Coordinator **tạo mạng**, Router/ED **quét và gia nhập**; nếu thất bại thì thử lại. Mở permit-join cho node con. `wsn_zb_send()` gửi 12 byte tới một short address. Khi nhận được, gọi callback `on_rx`. Kiểm tra vai trò khai báo trong code có khớp với cấu hình build (ZED/ZCZR) không. | Node, router, gateway |
| `wsn_relay/include/wsn_relay.h`, `wsn_relay.c` | **Biến Router thành trạm trung chuyển** để node xa vẫn đưa được dữ liệu về GW, đồng thời đếm được số hop. | Lọc packet không thuộc nhánh, loại packet trùng, xếp hàng đợi, tăng `relay_cnt`, gửi lên cha. Đếm `rx`/`fwd`/`dup`/`rej`/`drop` để chẩn đoán. | Chỉ node có con (N, N1, N2) |
| `*/CMakeLists.txt` của mỗi component | Khai báo component cho hệ thống build ESP-IDF. | Liệt kê file nguồn, thư mục include và các component phụ thuộc. | Hệ thống build |
| `wsn_zb/idf_component.yml` | Khai báo thư viện cần tải. | Yêu cầu `esp-zigbee-lib` và `esp-zboss-lib` ~1.6.0. | Component Manager |

#### Firmware gateway (`firmware/gateway_coordinator/`)

| File | Mục đích | Tác dụng |
|---|---|---|
| `main/main.c` | **Cầu nối giữa mạng Zigbee và máy tính.** Đây là nơi duy nhất mọi dữ liệu đổ về. | `on_rx()` giải mã 12 byte và in JSON `telemetry`. `node_watchdog_task()` phát hiện node mất tín hiệu và in `node_status`. Một mutex giữ cho các dòng JSON không bị chen lẫn. |
| `sdkconfig.defaults` | Cấu hình build cố định cho gateway. | Chip esp32c6, bật Zigbee vai trò ZCZR, radio native, dùng bảng partition tùy chỉnh. |
| `partitions.csv` | Stack Zigbee **bắt buộc** có vùng flash riêng để lưu thông tin mạng. | Thêm hai phân vùng `zb_storage` (16K) và `zb_fct` (1K) bên cạnh `nvs` và `factory`. |
| `CMakeLists.txt` | Gắn project với thư mục component dùng chung. | `EXTRA_COMPONENT_DIRS = ../../components`. |
| `main/CMakeLists.txt`, `main/idf_component.yml` | Khai báo phụ thuộc của `main`. | Dùng `wsn_protocol`, `wsn_topology`, `wsn_zb` và thư viện Zigbee. |

#### Firmware node (`firmware/node/`)

| File | Mục đích | Tác dụng |
|---|---|---|
| `main/main.c` | **Một firmware chung cho cả 5 node.** Không phải duy trì 5 bản code riêng. | Đọc ID node từ cấu hình, tự suy ra vai trò và cha. Nếu node có con thì bật relay. Chạy vòng lặp đo → cảnh báo → đóng gói → gửi. |
| `main/Kconfig.projbuild` | Tạo các **tham số cấu hình** để mỗi node khác nhau mà không phải sửa code. | Định nghĩa `WSN_NODE_ID`, `WSN_PARENT_ADDR`, `WSN_DHT_GPIO`, `WSN_PERIOD_S` cùng giá trị mặc định. |
| `cfg/n.defaults` … `cfg/n2_1.defaults` | Phần **"căn cước"** của từng board. | Gán ID và short address của cha cho từng node. |
| `cfg/role_router.defaults`, `cfg/role_ed.defaults` | Thư viện Zigbee cho Router và cho End Device là **hai bản build khác nhau**. | Chọn `CONFIG_ZB_ZCZR` hoặc `CONFIG_ZB_ZED`. |
| `sdkconfig.defaults` | Cấu hình chung cho mọi node. | Chip esp32c6, bật Zigbee, radio native, bảng partition tùy chỉnh. |
| `partitions.csv` | Giống gateway. | Có `zb_storage` và `zb_fct`; vùng app 1200K. |

#### Công cụ phía máy tính

| File | Mục đích | Tác dụng |
|---|---|---|
| `tools/build_node.ps1` | **Tránh nạp nhầm cấu hình.** Mỗi node cần ghép đúng 3 file `.defaults`; làm tay rất dễ sai. | Từ tên node, script tự chọn vai trò, ghép `sdkconfig.defaults` + `role_*.defaults` + `<node>.defaults`, build vào `build/<node>/`, xóa `sdkconfig` cũ để cấu hình mới luôn được áp dụng. Có `-Port` thì nạp và mở monitor. |
| `wsn_node.py` | **Biến luồng JSON thành số liệu báo cáo** (PDR, số packet mất, thời gian offline) cho các bài test T2–T6. | Đọc serial, ghi CSV/SQLite theo từng lần đo, tính PDR theo `seq` (xử lý quay vòng và node reset), so với chỉ tiêu theo số hop, ghi `summary.csv` và `tong_hop.csv`. |

### 3.5 Flow hoạt động của toàn hệ thống

Toàn bộ vòng đời của hệ thống chia làm 5 giai đoạn. Ký hiệu dùng trong các sơ đồ: `──►` là bước tiếp theo, `◆` là chỗ rẽ nhánh theo điều kiện, `↺` là lặp lại.

```text
 GIAI ĐOẠN A ─ BUILD & NẠP (trên PC)
   idf.py build flash                    → gateway
   tools/build_node.ps1 -Node <x> -Port  → từng node (ghép đúng file .defaults)
        │
        ▼
 GIAI ĐOẠN B ─ GATEWAY KHỞI ĐỘNG VÀ TẠO MẠNG
   app_main() ──► wsn_zb_start(COORDINATOR) ──► stack Zigbee chạy
        ◆ flash chưa có mạng?  ── có ──► tạo mạng mới trên kênh 25 (FORMATION)
        │                      └─ không ─► khôi phục mạng cũ từ zb_storage
        ▼
   mạng sẵn sàng (short = 0x0000) ──► mở permit-join 180 s, ↺ mở lại mỗi 150 s
   song song: node_watchdog_task ↺ mỗi 1 s
        │
        ▼
 GIAI ĐOẠN C ─ NODE KHỞI ĐỘNG VÀ GIA NHẬP (lần lượt N → N1/N2 → N1.1/N2.1)
   app_main() ──► tra topology, kiểm tra địa chỉ cha
        ◆ có node con? ── có ──► wsn_relay_start() (tạo hàng đợi + task relay)
        ▼
   wsn_sensor_init() ──► wsn_zb_start(ROUTER | END_DEVICE)
        ◆ chưa có mạng trong flash? ── STEERING: quét kênh 25, gia nhập
        │                              lỗi ──► ↺ quét lại sau 2 s
        ▼
   đã vào mạng ──► (Router) mở permit-join cho node con
   chờ 6 s ──► wsn_sensor_probe()
        │
        ▼
 GIAI ĐOẠN D ─ HOẠT ĐỘNG ỔN ĐỊNH (lặp vô hạn)
   ┌─ mỗi node, mỗi 5 s: đọc DHT11 → cảnh báo → đóng gói 12 byte → gửi cho cha
   ├─ mỗi Router: nhận packet con → lọc → hàng đợi → relay_cnt++ → gửi cho cha
   ├─ gateway: nhận packet → in JSON telemetry (online nếu node mới xuất hiện)
   └─ wsn_node.py: đọc JSON → CSV/SQLite → cập nhật thống kê PDR
        │
        ▼
 GIAI ĐOẠN E ─ SỰ CỐ VÀ PHỤC HỒI
   node mất nguồn / mất sóng / relay chết
        ──► gateway không nhận packet quá 20 s ──► JSON node_status "offline"
        ──► logger: tăng số lần offline, bắt đầu tính thời gian offline
   node gửi lại được ──► gateway in "online" ──► logger cộng dồn thời gian offline
   node nhận ZDO LEAVE ──► quét gia nhập lại sau 1 s
   node reset ──► seq về 0 ──► logger mở "đoạn" seq mới, ghi chú "node reset"
        │
        ▼
 KẾT THÚC LẦN ĐO
   Ctrl+C trên logger ──► tính PDR từng node ──► summary.csv + tong_hop.csv
   (firmware trên các board vẫn tiếp tục chạy)
```

**Dòng thời gian điển hình** khi bật lần lượt các board, mỗi board cách nhau vài giây. Các mốc thời gian là ước lượng theo các delay trong code, thực tế sẽ lệch vài giây:

```text
 t (s) │ Gateway                      │ N                         │ N1                     │ PC
───────┼──────────────────────────────┼───────────────────────────┼────────────────────────┼─────────────────
   0   │ boot, tạo/khôi phục mạng     │                           │                        │ chạy logger
  ~2   │ mạng sẵn sàng, permit-join   │                           │                        │
  ~5   │                              │ boot, STEERING            │                        │
  ~7   │                              │ Da gia nhap mang          │                        │
 ~11   │                              │ probe DHT11               │ boot, STEERING         │
 ~13   │                              │                           │ Da gia nhap mang       │
 ~16   │ nhận N seq 0 → NODE_ONLINE   │ SEND N -> GW seq 0        │                        │ [NODE] Phat hien N
 ~21   │                              │ SEND seq 1                │                        │ [DATA] N seq=1
 ~24   │ nhận N1 seq 0 (hop 2)        │ FORWARD N1 seq 0          │ SEND N1 -> N seq 0     │ [NODE] Phat hien N1
  ...  │ ↺                            │ ↺                         │ ↺                      │ ↺
  60   │ watchdog: node nào chưa gửi  │                           │                        │ [STATUS] ... OFFLINE
       │ → offline "startup_no_data"  │                           │                        │ (startup_no_data)
```

---

### 3.6 Flow của từng component

#### 3.6.1 `wsn_sensor`: đọc DHT11

```text
wsn_sensor_init(gpio)                       (gọi 1 lần lúc khởi động)
  lưu s_pin ──► gpio_config(open-drain, pull-up) ──► thả dây lên mức 1

wsn_sensor_read(&out)                       (gọi mỗi chu kỳ gửi)
  k = 0
  ↺ ┌──────────────────────────────────────────────┐
    │ st = dht11_read_once(&out)                   │
    │ ◆ st == OK ? ── có ──► thoát vòng lặp        │
    │ └─ không ──► vTaskDelay(1,1 s); k++          │
    └── ◆ k < 3 ? ── có ──► thử lại ───────────────┘
  update_state(st)
     ◆ OK   ──► s_fail = 0, s_detected = true
     ◆ lỗi  ──► s_fail++ ; ◆ s_fail ≥ 3 ──► s_detected = false
     ◆ trạng thái đổi ──► log "[SENSOR] Trang thai DHT11: ..."
  ◆ st ≠ OK ──► log_error(st)
  return st

dht11_read_once(&out)
  thả dây, chờ 200 µs ──◆ dây = 0 ? ──► return BUS_LOW
  kéo thấp 20 ms ──► thả dây                         (lệnh start)
  chờ dây xuống   (≤100 µs) ──◆ quá hạn ──► return NO_RESPONSE
  chờ hết mức 0   (≤120 µs) ──◆ quá hạn ──► return TIMING
  chờ hết mức 1   (≤120 µs) ──◆ quá hạn ──► return TIMING
  ↺ 40 lần:
     chờ hết mức 0 (≤100 µs) ──◆ quá hạn ──► return TIMING
     đo mức 1      (≤120 µs) ──◆ quá hạn ──► return TIMING
     dịch byte, ◆ xung > 48 µs ──► bit = 1, ngược lại bit = 0
  ◆ tổng 4 byte ≠ byte 5 ──► return CHECKSUM
  out.hum = b0 + b1×0,1 ; out.temp = b2 + b3×0,1 ──► return OK
```

#### 3.6.2 `wsn_alarm`: cảnh báo có hysteresis

```text
wsn_alarm_init(low, high, hyst=1)   ──► active = false

wsn_alarm_update(temp)
  ◆ active == false ?
  │   └─ ◆ temp < low  HOẶC  temp > high ──► active = true      (BẬT)
  └─ active == true ?
      └─ ◆ low+hyst ≤ temp ≤ high−hyst ──► active = false       (TẮT)
  return active

Ví dụ N (18–30 °C): 31 °C → BẬT ; 30 °C → vẫn BẬT ; 29 °C → TẮT
```

#### 3.6.3 `wsn_protocol`: đóng gói packet

```text
wsn_pkt_make(p, id, seq, ts, vbat, sensor_err, temp, alarm)
  ghi node_id, seq, ts, vbat
  ◆ sensor_err ≠ 0 ?
  │   ├─ có    ──► temp_x100 = 0 ; flags = SENSOR_ERR | (mã lỗi << 3)
  │   └─ không ──► temp_x100 = temp × 100 ; flags = 0
  ◆ alarm ──► flags |= ALARM (bit 2)

wsn_pkt_inc_relay(p)                        (Router gọi trước khi chuyển tiếp)
  c = bit 6-7 của flags ──◆ c < 3 ──► ghi lại c+1 vào bit 6-7
```

#### 3.6.4 `wsn_topology`: tra bảng cây mạng

```text
wsn_topo_get(id)            duyệt bảng s_topo ──► trả bản ghi hoặc NULL
wsn_topo_has_children(id)   ◆ có bản ghi nào parent_id == id ? ──► Router

wsn_topo_is_descendant(ancestor, id)        ví dụ: (N, N1.1)
  n = bản ghi của id
  ↺ tối đa 8 lần:
     ◆ n.parent == ancestor ──► true         N1.1.parent = N1 ≠ N → đi lên
     n = bản ghi của n.parent                 N1.parent   = N    → true
  return false
```

#### 3.6.5 `wsn_zb`: khởi tạo, gia nhập, gửi, nhận

```text
wsn_zb_start(cfg)
  ◆ vai trò trong code ≠ vai trò khi build (ZED/ZCZR) ──► log lỗi, abort()
  nvs_flash_init ──► esp_zb_platform_config(radio native) ──► tạo task zb_task

zb_task
  esp_zb_init(role: ED có timeout 64 phút, keep-alive 3 s; ZC/ZR tối đa 10 con)
  tạo endpoint 1: Basic cluster + custom 0xFC01
       (client: để gửi ; server: chỉ ZC/ZR, để nhận từ con)
  đăng ký endpoint, action handler, chọn kênh 25
  esp_zb_start ──► esp_zb_stack_main_loop()  ↺ mãi mãi

esp_zb_app_signal_handler (máy trạng thái gia nhập mạng)
  SKIP_STARTUP ──► BDB INITIALIZATION
  FIRST_START / REBOOT
    ◆ lỗi ──► ↺ INITIALIZATION sau 1 s
    ◆ factory new (flash trống)
    │   ├─ Coordinator ──► NETWORK_FORMATION
    │   └─ Router/ED   ──► NETWORK_STEERING
    ◆ đã có mạng trong flash
        ├─ địa chỉ/PAN hợp lệ ──► on_network_ready("Khoi dong lai, da co mang")
        └─ không hợp lệ       ──► esp_zb_factory_reset() (xóa zb_storage, khởi động lại)
  FORMATION  ◆ OK ──► on_network_ready("Da tao mang thanh cong") ; lỗi ──► ↺ sau 1 s
  STEERING   ◆ OK ──► on_network_ready("Da gia nhap mang")
             lỗi ──► s_joined = false, log "Chua thay mang" ──► ↺ sau 2 s
  LEAVE (không phải Coordinator) ──► s_joined = false ──► STEERING sau 1 s

on_network_ready(lý do)
  s_joined = true ; log PAN + short address
  ◆ không phải End Device ──► open_join_window: permit-join 180 s, ↺ hẹn mở lại sau 150 s

wsn_zb_send(dst, pkt)                       (gọi từ task ứng dụng, không gọi từ callback)
  tạo yêu cầu ZCL (ep 1 → ep 1, cluster 0xFC01, cmd 0x00, payload 12 byte)
  lock stack ──► esp_zb_zcl_custom_cluster_cmd_req ──► unlock ──► return TSN

Nhận: stack ──► zb_action_handler
  ◆ là CUSTOM_CLUSTER_REQ ──► handle_custom_cmd
       ◆ status lỗi                    ──► bỏ
       ◆ sai endpoint / cluster        ──► bỏ (không phải của WSN)
       ◆ payload < 12 byte             ──► log REJECT, bỏ
       ◆ có on_rx ──► memcpy 12 byte ──► on_rx(pkt, src_short)

wsn_zb_is_joined()
  ◆ s_joined == false ──► false
  lock ──► network_is_valid() (PAN ≠ 0xFFFF, short hợp lệ theo vai trò) ──► unlock
```

#### 3.6.6 `wsn_relay`: chuyển tiếp ở Router

```text
wsn_relay_start(self, parent_short)         (main.c gọi TRƯỚC wsn_zb_start)
  lưu self, parent ──► tạo hàng đợi 8 phần tử ──◆ lỗi ──► abort()
  tạo task forward_task (ưu tiên 4)

wsn_relay_on_rx(pkt, src)                   (chạy trong callback của stack Zigbee)
  ◆ chưa có hàng đợi ──► return
  ◆ node_id không có trong bảng HOẶC không phải con cháu ──► rej++, log REJECT, return
  rx++, log RX
  ◆ is_duplicate(node, seq) ──► dup++, log DUP, return
  ◆ hàng đợi đầy ──► drop++, log DROP
  ngược lại ──► đã vào hàng đợi

is_duplicate(node, seq)
  ↺ 16 ô nhớ của node: ◆ cùng seq VÀ cách đây < 60 s ──► true
  ghi (seq, thời điểm hiện tại) vào ô head ; head = (head+1) % 16 ──► false

forward_task  ↺ mãi mãi
  chờ packet trong hàng đợi (block)
  ◆ chưa ở trong mạng ──► drop++, log DROP, quay lại chờ
  sao chép packet ──► wsn_pkt_inc_relay ──► wsn_zb_send(parent)
  fwd++ ──► log FORWARD (kèm rx/fwd/dup/rej/drop)
```

#### 3.6.7 `firmware/node/main/main.c`: vòng lặp node

```text
app_main()
  me = wsn_topo_get(CONFIG_WSN_NODE_ID)
  ◆ không có HOẶC là Coordinator ──► log lỗi, return (node đứng yên)
  ◆ cha là GW ──► parent = 0x0000
  └─ cha khác ──► parent = CONFIG_WSN_PARENT_ADDR
                  ◆ parent == 0x0000 ──► log "chua dien dia chi", return
  log "Nut X (id), cha Y = 0x...."
  ◆ có node con ──► wsn_relay_start(), on_rx = wsn_relay_on_rx
  wsn_sensor_init(GPIO) ──► wsn_zb_start()
  chờ 6 s ──► wsn_sensor_probe()
  wsn_alarm_init(low, high, 1 °C) ; seq = 0
  ↺ mãi mãi:
     chờ CONFIG_WSN_PERIOD_S giây
     ◆ chưa vào mạng ──► bỏ qua vòng này (seq không tăng)
     st = wsn_sensor_read(&s)
     ◆ st == OK ──► wsn_alarm_update(temp)
     wsn_pkt_make(id, seq++, uptime_ms, 3300, st, temp, alarm)
     wsn_zb_send(parent) ──► log SEND
```

#### 3.6.8 `firmware/gateway_coordinator/main/main.c`: gateway

```text
app_main()
  tạo mutex in JSON ──◆ lỗi ──► abort()
  s_last_seq[*] = -1 ; ghi thời điểm khởi động
  wsn_zb_start(COORDINATOR, on_rx) ──► tạo node_watchdog_task (ưu tiên 3)

on_rx(pkt, src)                             (callback từ wsn_zb)
  ◆ node_id lạ HOẶC là GW ──► log, bỏ
  dup = (seq == seq trước của node) ; lưu seq
  [critical] became_online = (state ≠ ONLINE) ; state = ONLINE ; last_seen = now
  ◆ became_online ──► emit_node_status(online, "packet_received")
  giải mã flags: lỗi cảm biến? mã lỗi? relay_cnt?
  ◆ lỗi cảm biến ──► temp = null, log SENSOR_ERROR
  [mutex] printf JSON telemetry ──► fflush

node_watchdog_task  ↺ mỗi 1 s, với từng node (bỏ GW):
  [critical]
  ◆ ONLINE VÀ (now − last_seen) ≥ 20 s ──► reason = "data_timeout"
  ◆ UNKNOWN VÀ (now − lúc khởi động) ≥ 60 s ──► reason = "startup_no_data"
  ◆ có reason ──► state = OFFLINE
  ◆ có reason ──► emit_node_status(offline, reason, age)

emit_node_status(node, online, reason, age)
  log NODE_ONLINE / NODE_OFFLINE (thêm "nghi mat relay" nếu node có con)
  [mutex] printf JSON node_status ──► fflush
```

#### 3.6.9 `wsn_node.py`: logger trên PC

```text
main
  parse tham số ──◆ thiếu pyserial ──► báo lỗi, thoát
  fill_config: hỏi test / scenario / distance nếu chưa truyền ; tách --nodes
  run_logger

run_logger
  Run(args): tạo thư mục <test>_<scenario>_<d>m_<thời gian>/, ghi config.json,
             mở SQLite (WAL), tạo bảng telemetry, node_status
  ↺ ┌─ mở serial (DTR/RTS = False), xóa buffer
    │  ↺ đọc 1 dòng ──◆ không có "{" ──► bỏ
    │               ──◆ JSON lỗi     ──► bỏ
    │               ──► run.handle(msg, now)
    └─ SerialException ──► log WARN, chờ 2 s, mở lại
  Ctrl+C ──► run.close()

Run.handle(msg)
  ◆ thiếu node_id HOẶC type lạ ──► bỏ
  ◆ chưa theo dõi node này, không có --nodes, là telemetry ──► thêm NodeStats, log [NODE]
  ◆ node_status
  │   ghi SQLite node_status
  │   ◆ offline (đang không offline) ──► offline_count++, offline_since = now,
  │                                     lưu thời gian phát hiện (trừ startup_no_data)
  │   ◆ online (đang offline) ──► cộng dồn thời gian offline
  │   log [STATUS], return
  └─ telemetry
      tạo dòng CSV ; ◆ sensor_ok = 0 ──► temp trống
      ◆ node đang được theo dõi ──► stats.add(seq, ts) ──◆ trùng ──► dup = 1
      ghi all_nodes.csv, node_<id>_<name>.csv, SQLite telemetry
      log [DATA] ... nhận x/expected

NodeStats.add(seq, ts)
  ◆ chưa có đoạn ──► tạo đoạn đầu tiên
  diff = độ lệch seq có dấu (xử lý quay vòng 65535 → 0)
  ◆ đã thấy seq này VÀ cùng ts ──► trùng, return False
  ◆ đã thấy seq này (khác ts) HOẶC diff < −10 ──► node reset: mở đoạn mới
  lưu seq ; ◆ diff > 0 ──► cập nhật seq lớn nhất

Run.close()
  summary(): với từng node ──► tx, rx, mất liên tiếp lớn nhất, PDR ──► kết luận
  ghi summary.csv (mới) + nối tong_hop.csv ──◆ PermissionError ──► nhắc đóng Excel
  in bảng kết quả ──► đóng CSV, SQLite
```

#### 3.6.10 `tools/build_node.ps1`: build và nạp node

```text
nhận -Node (bắt buộc, n|n1|n2|n1_1|n2_1) và -Port (tùy chọn)
◆ Node là n1_1 hoặc n2_1 ──► role = ed  ; ngược lại ──► role = router
build    = build/<node>
defaults = sdkconfig.defaults ; cfg/role_<role>.defaults ; cfg/<node>.defaults
cd firmware/node
xóa build/<node>/sdkconfig   (buộc áp dụng lại các file .defaults)
idf.py -B build/<node> -D SDKCONFIG=... -D SDKCONFIG_DEFAULTS=... build
◆ build lỗi ──► dừng
◆ có -Port ──► idf.py ... -p <Port> flash monitor
quay về thư mục ban đầu
```

---

## 4. Cấu hình và thông số quan trọng

| Thông số | Giá trị | Vị trí |
|---|---|---|
| Kênh Zigbee | 25 | `WSN_ZIGBEE_CHANNEL` – `wsn_protocol.h` |
| Cluster / Endpoint | `0xFC01` / 1 | `wsn_protocol.h` |
| ID node | theo bảng mục 2 | `CONFIG_WSN_NODE_ID` – `cfg/<node>.defaults` |
| Địa chỉ cha | short address | `CONFIG_WSN_PARENT_ADDR` – `cfg/<node>.defaults` |
| Chân DATA DHT11 | GPIO 4 | `CONFIG_WSN_DHT_GPIO` – `Kconfig.projbuild` |
| Chu kỳ gửi | 5 s | `CONFIG_WSN_PERIOD_S` – `Kconfig.projbuild` |
| Chu kỳ dùng để tính timeout ở gateway | 5 s | `NODE_PERIOD_S` – `gateway_coordinator/main/main.c` (**phải khớp tay** với `CONFIG_WSN_PERIOD_S`) |
| Timeout offline / grace lúc khởi động | 20 s / 60 s | `gateway_coordinator/main/main.c` |
| Hysteresis cảnh báo | 1 °C | `ALARM_HYST_C` – `node/main/main.c` |
| Ngưỡng nhiệt từng node | xem mục 2 | `wsn_topology.c` |
| vbat | cố định 3300 mV | `VBAT_FIXED_MV` – `node/main/main.c` |
| Hàng đợi relay / bộ nhớ chống trùng / cửa sổ chống trùng | 8 / 16 seq / 60 s | `wsn_relay.c` |
| Cửa sổ permit-join | mở 180 s, mở lại mỗi 150 s | `wsn_zb.c` (chỉ Coordinator/Router) |
| `max_children` (ZC/ZR) | 10 | `wsn_zb.c` |
| ED timeout / keep-alive | 64 phút / 3000 ms | `wsn_zb.c` |
| Vai trò Zigbee khi build | GW: `ZB_ZCZR`; Router: `role_router.defaults`; ED: `role_ed.defaults` | Nếu vai trò khai báo trong code không khớp với cấu hình build, `wsn_zb_start()` gọi `abort()`. |
| Target / Flash | esp32c6 / 2 MB | `sdkconfig.defaults` |
| Partition | `nvs`, `phy_init`, `factory`, `zb_storage` (16K), `zb_fct` (1K) | `partitions.csv` của từng project |
| Mục tiêu PDR theo hop | 1 hop: 95 %, 2–3 hop: 90 % | `PDR_TARGET` – `wsn_node.py` |
| Mục tiêu RTT theo hop | 300/500/600 ms (chỉ áp dụng khi có dữ liệu RTT) | `RTT_TARGET` – `wsn_node.py` |
| Bảng node/hop phía PC | `NODES`, `TOPO_HOP` | `wsn_node.py` (phải đồng bộ với `wsn_topology.c`) |

Cách xử lý khi node gia nhập hoặc mất mạng (`wsn_zb.c`):

- Thiết bị mới: Coordinator tạo mạng (`NETWORK_FORMATION`). Router và ED quét tìm mạng (`NETWORK_STEERING`). Nếu thất bại thì thử lại sau 2 s.
- Khởi động lại với mạng đã lưu: kiểm tra địa chỉ và PAN. Nếu không hợp lệ, gọi `esp_zb_factory_reset()` rồi quét lại.
- Khi nhận `ZDO_SIGNAL_LEAVE`: quét lại sau 1 s.
- Nếu node mất node cha mà stack không báo LEAVE, ứng dụng không có cơ chế nào buộc node gia nhập lại.

---

## 5. Cài đặt

### ESP-IDF

- **ESP-IDF v5.4.2**. VS Code đang trỏ tới `D:/Espressif/frameworks/esp-idf-v5.4.2/`. Dùng cửa sổ *ESP-IDF PowerShell* hoặc terminal đã nạp môi trường để có lệnh `idf.py`.
- Thư viện `espressif/esp-zigbee-lib` và `esp-zboss-lib` được tải tự động trong lần build đầu tiên. Phiên bản đang khóa là 1.6.9.

### Phần cứng

- ESP32-C6 cho cả gateway và node.
- Nối DATA của DHT11 vào GPIO 4, cùng VCC 3,3 V và GND. Nên thêm điện trở pull-up ngoài 4,7–10 kΩ cho DATA.
- DHT11 có độ phân giải 1 °C, sai số ±2 °C. Driver chỉ đọc nhiệt độ dương, không xử lý bit dấu cho nhiệt độ âm.
- Nếu log có `Brownout detector was triggered` thì nguồn hoặc cáp đang yếu. Không tắt brownout detector để bỏ qua lỗi này.

### Python

Cần Python 3 và gói `pyserial`:

```powershell
py -m pip install pyserial
```

Cài `pyserial` bằng đúng trình Python dùng để chạy `wsn_node.py`.

---

## 6. Build và nạp

### 6.1 Gateway

```powershell
cd "D:\HUST\2026.1\Wireless Sensor\wsn_temperature_new\firmware\gateway_coordinator"
idf.py -p COM5 build flash monitor
```

Gateway sẵn sàng khi log có `Da tao mang thanh cong` hoặc `Khoi dong lai, da co mang`, kèm PAN ID và `Short Addr: 0x0000`. Nếu thấy `Failed to find zb_storage partition`, kiểm tra project có dùng đúng `partitions.csv` không. Nếu cần, xóa `sdkconfig` và `build/` rồi build lại.

Nhấn **Ctrl+]** để thoát monitor. Firmware vẫn tiếp tục chạy trên board.

### 6.2 Node: `tools/build_node.ps1`

Chạy từ thư mục gốc của repo, trong ESP-IDF PowerShell:

```powershell
cd "D:\HUST\2026.1\Wireless Sensor\wsn_temperature_new"

.\tools\build_node.ps1 -Node n1                 # chỉ build
.\tools\build_node.ps1 -Node n  -Port COM7      # build + flash + monitor
.\tools\build_node.ps1 -Node n1 -Port COM8
.\tools\build_node.ps1 -Node n1_1 -Port COM10
.\tools\build_node.ps1 n2 COMx                  # cũng chấp nhận tham số theo vị trí
```

`-Node` nhận một trong các giá trị `n | n1 | n2 | n1_1 | n2_1` và là tham số bắt buộc. `-Port` là tham số tùy chọn.

Script lần lượt làm các việc sau:

1. Chọn vai trò: `n1_1` và `n2_1` là `ed`, các node còn lại là `router`.
2. Build trong `firmware/node/build/<node>/` với `SDKCONFIG=build/<node>/sdkconfig` và
   `SDKCONFIG_DEFAULTS="sdkconfig.defaults;cfg/role_<role>.defaults;cfg/<node>.defaults"`.
3. **Xóa `build/<node>/sdkconfig` trước mỗi lần build**, để thay đổi trong các file `.defaults` luôn được áp dụng. Vì vậy mọi chỉnh sửa qua `menuconfig` sẽ mất ở lần build sau. Muốn giữ cấu hình thì sửa trong `.defaults`.
4. Nếu có `-Port`, chạy tiếp `idf.py ... -p <Port> flash monitor`.

Muốn đổi chu kỳ gửi hoặc chân GPIO cho một node, thêm `CONFIG_WSN_PERIOD_S=<s>` hoặc `CONFIG_WSN_DHT_GPIO=<n>` vào `cfg/<node>.defaults`. Muốn đổi cho tất cả node thì thêm vào `firmware/node/sdkconfig.defaults`.

### 6.3 Log cần để ý trên node

| Log | Ý nghĩa |
|---|---|
| `Nut <tên> (id=..), cha <tên> = 0x....` | Cấu hình node đã được nạp đúng. |
| `chua dien dia chi cua ... vao CONFIG_WSN_PARENT_ADDR` | Địa chỉ cha bằng `0x0000` trong khi cha không phải GW. Node dừng, không chạy tiếp. |
| `Sai cau hinh build: vai tro nut ...` | Vai trò trong code không khớp với cấu hình build `ZB_ZED`/`ZB_ZCZR`. Node gọi `abort()`. |
| `Thiet bi moi, tim mang Zigbee tren kenh 25...` / `Chua thay mang, quet lai sau 2 s...` | Node đang quét tìm mạng. |
| `Da gia nhap mang. PAN ID ..., Short Addr ...` / `Khoi dong lai, da co mang` | Node đã vào mạng. Ghi lại short address để điền cho các node con. |
| `SEND N1 -> N | seq=.., temp=.., flags=0x.., tsn=..` | Node đã gửi packet. |
| `RX` / `FORWARD` / `DUP` / `REJECT` / `DROP` (tag `WSN_RELAY`) | Hoạt động relay của Router. |
| `[SENSOR] ...`, `DHT11 KHONG PHAN HOI`, `Sai checksum` | Lỗi cảm biến. |

### 6.4 Thứ tự khởi động mạng

1. Bật gateway và chờ log tạo hoặc khôi phục mạng.
2. Bật N, chờ `Da gia nhap mang` rồi đến `SEND N -> GW`. Ghi lại short address của N.
3. Điền short address của N vào `n1.defaults` và `n2.defaults` nếu đã thay đổi. Sau đó nạp và bật N1, N2.
4. Điền short address của N1 vào `n1_1.defaults` và của N2 vào `n2_1.defaults`. Sau đó nạp và bật N1.1, N2.1.
5. Kiểm tra gateway in JSON `telemetry` cho tất cả node. Logger chỉ cần nối với gateway, không cần nối serial tới các node.

Thông tin mạng được lưu trong flash (`zb_storage`). Nếu xóa flash hoặc factory reset gateway, phải lặp lại từ bước 2.

---

## 7. Ghi log và báo cáo với `wsn_node.py`

Đóng monitor của gateway trước, vì chỉ một chương trình được giữ COM5 tại một thời điểm. Sau đó chạy từ thư mục gốc của repo:

```powershell
py wsn_node.py --port COM5
py wsn_node.py --port COM5 --test T3 --scenario xuyen_tuong --distance 5 --nodes 3,1,5 --expected 100
```

| Tùy chọn | Ý nghĩa | Mặc định |
|---|---|---|
| `--port` | Cổng COM của gateway (**bắt buộc**) | — |
| `--baud` | Baud rate | `115200` |
| `--out` | Thư mục gốc chứa kết quả | `wsn_logs` |
| `--test` | Mã bài test. Bỏ trống thì chương trình hỏi `Ma bai test (T2/T3/T4/T5/T6) [T2]` | hỏi, mặc định `T2` |
| `--scenario` | Tên kịch bản. Bỏ trống thì chương trình hỏi `Ten kich ban (vd: gan, xa, xuyen_tuong) [gan]` | hỏi, mặc định `gan` |
| `--distance` | Khoảng cách (m). Bỏ trống thì chương trình hỏi `Khoang cach (m)` | hỏi, có thể để trống |
| `--nodes` | Danh sách ID node cần thống kê, ví dụ `3,1,5`. Bỏ trống thì node nào gửi telemetry sẽ được thêm tự động | tự phát hiện |
| `--expected` | Số packet kỳ vọng cho mỗi node. `0` nghĩa là dùng toàn bộ dải `seq` quan sát được | `0` |

Logger **không tự dừng** khi đã đủ số packet. Nhấn **Ctrl+C** để kết thúc; logger sẽ đóng file và ghi báo cáo. Nếu mất kết nối COM, logger thử kết nối lại mỗi 2 s.

Để đo PDR từ `seq = 0`, hãy chạy logger trước rồi mới reset các node cần đo.

### File đầu ra

Mỗi lần chạy tạo một thư mục `wsn_logs/<test>_<scenario>_<distance>m_<YYYYmmdd_HHMMSS>/`, ví dụ `T3_xuyen_tuong_5m_20261216_150000/`. Thư mục gồm:

| File | Nội dung |
|---|---|
| `config.json` | Tham số của lần chạy (`vars(args)`). |
| `all_nodes.csv` | Telemetry của mọi node, UTF-8 BOM, flush sau mỗi dòng. |
| `node_<id>_<name>.csv` | Telemetry riêng của từng node, ví dụ `node_5_N1_1.csv`. |
| `wsn_data.db` | SQLite (WAL) gồm bảng `telemetry` và `node_status`. |
| `summary.csv` | Tổng kết theo node: số packet phát/nhận/mất/trùng, số packet mất liên tiếp lớn nhất, PDR, số lần offline, thời gian phát hiện mất node, `ket_qua`, `ghi_chu`. |

Ngoài ra, `wsn_logs/tong_hop.csv` được nối thêm các dòng tổng kết của mọi lần đo.

### Cách tính PDR (`NodeStats`)

- Logger tách các bước nhảy `seq` có dấu để xử lý trường hợp `seq` quay vòng 65535 → 0.
- Nếu `seq` lùi quá 10, hoặc trùng `seq` nhưng khác `ts`, logger coi là node đã reset và mở một **đoạn** mới.
- Một packet chỉ bị tính là trùng khi trùng cả `seq` lẫn `ts`.
- Trong mỗi đoạn: `tx = seq_max − seq_min + 1`, `rx` là số `seq` khác nhau nhận được, và `PDR = Σrx / Σtx × 100`.
- Nếu `--expected N > 0` và node không reset lần nào, cửa sổ thống kê bị cắt còn N packet đầu tiên.
- Packet mất trước `seq` đầu tiên hoặc sau `seq` cuối cùng nhận được **không được tính**. Vì vậy đây chỉ là ước lượng.

Giá trị `ket_qua`:

| Giá trị | Điều kiện |
|---|---|
| `KHONG CO DU LIEU` | Không nhận được packet nào từ node. |
| `XEM THOI GIAN PHAT HIEN` | Bài test là T6. |
| `CHUA DU MAU` | Có `--expected` nhưng chưa nhận đủ số packet đó. |
| `THIEU SO HOP` | Không biết node có bao nhiêu hop. |
| `DAT` / `KHONG DAT` | So PDR với `PDR_TARGET`. RTT chỉ được xét khi có dữ liệu RTT. |

Nếu `0 < tx < 100`, cột `ghi_chu` có thêm "mau duoi 100 goi".

---

## 8. Thay đổi cấu hình thường gặp

| Muốn thay đổi | Sửa ở đâu |
|---|---|
| Cây mạng, ID, vai trò, ngưỡng nhiệt | `wsn_topology.c` (bảng `s_topo`) và `wsn_topology.h`. Đồng bộ thêm `NODES`/`TOPO_HOP` trong `wsn_node.py`, danh sách `ValidateSet` cùng quy tắc chọn vai trò trong `build_node.ps1`, và các file `cfg/*.defaults`. |
| Kênh, cluster, định dạng packet, flags | `wsn_protocol.h` (phải build lại **cả** gateway và mọi node). |
| Chu kỳ gửi | `CONFIG_WSN_PERIOD_S` trong `.defaults`, **đồng thời** `NODE_PERIOD_S` trong `gateway_coordinator/main/main.c`. |
| Chân DHT11 | `CONFIG_WSN_DHT_GPIO`. |
| Địa chỉ cha | `firmware/node/cfg/<node>.defaults`. |
| Timeout offline | `NODE_OFFLINE_TIMEOUT_MS` và `NODE_STARTUP_GRACE_MS` – `gateway_coordinator/main/main.c`. |
| Mục tiêu PDR/RTT | `PDR_TARGET`, `RTT_TARGET` – `wsn_node.py`. |

---

## 9. Khắc phục sự cố

| Hiện tượng | Kiểm tra |
|---|---|
| `Could not open COMx` | Cáp USB phải là loại có truyền dữ liệu; kiểm tra số COM trong Device Manager; đóng monitor hoặc logger khác đang giữ cổng. |
| Node báo `Chua thay mang` liên tục | Gateway hoặc node cha phải được bật trước. Kênh phải là 25. Vai trò build phải đúng (Router dùng ZCZR, ED dùng ZED). |
| Node con không xuất hiện ở gateway | Node cha phải đang chạy và có log `FORWARD`. `CONFIG_WSN_PARENT_ADDR` phải đúng short address hiện tại của cha. Thử thêm log `REJECT`/`DROP` trên cha. |
| N2.1 không làm gì sau khi boot | `CONFIG_WSN_PARENT_ADDR` vẫn là `0x0000` (xem mục 2). |
| Gateway báo `NODE_OFFLINE` | Gateway không nhận packet trong 20 s. Kiểm tra nguồn, vùng phủ sóng, relay của node cha và `NODE_PERIOD_S`. |
| `sensor_error` = `NO_RESPONSE` / `BUS_LOW` / `TIMING` / `CHECKSUM` | Kiểm tra 3,3 V, GND, GPIO 4, pull-up ngoài và độ dài dây. Packet vẫn được gửi nhưng `temp` là `null`. |
| `Brownout detector was triggered` | Đổi nguồn hoặc cáp, đo điện áp 3V3 lúc radio đang phát. |
| `PermissionError` khi ghi CSV | Đóng file trong Excel hoặc dừng logger cũ. |
| `Chua cai pyserial` | `py -m pip install pyserial`. |
