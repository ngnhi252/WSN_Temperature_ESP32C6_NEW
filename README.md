# WSN Temperature

Firmware ESP-IDF (ESP32-C6) cho mạng cảm biến nhiệt độ Zigbee:

- Một **gateway** đóng vai Coordinator.
- Năm **node** đọc DHT11. Node Router vừa gửi số đo của chính nó, vừa chuyển tiếp (relay) packet của các node con lên node cha.
- Gateway in mỗi packet nhận được thành một dòng JSON qua UART và trả **APP_ACK** về node nguồn. Node nguồn đo RTT và in ra log dạng `RTT_CSV`.
- End Device (N1.1, N2.1) tự deep sleep giữa hai lần gửi khi chế độ ngủ được bật.
- **Chu kỳ gửi và chế độ ngủ chọn trên dashboard**, không phải nạp lại firmware (mục 6.5).
- Chi tiết thay đổi so với bản gốc `45c69d6`: xem `note_log.md`.
- **Dashboard web `server/`** (FastAPI + WebSocket + SQLite) là chương trình duy nhất cần chạy khi đo T1–T8: đọc cổng gateway và cổng từng node, tính PDR/RTT, tự lưu mỗi lần đo vào một thư mục trong `wsn_logs/` (mục 7 và 10).
- `wsn_node.py` là logger dòng lệnh cũ, giữ lại để dự phòng (mục 7.6).

---

## Hướng dẫn nhanh: chạy code để đo T1–T8

Làm lần lượt từ trên xuống. Chi tiết từng bài ở mục 10, lỗi thường gặp ở mục 9.

### Bước 1. Build và nạp (một lần cho cả 6 board)

Gói APP_ACK đã dài thêm 2 byte để mang chu kỳ và chế độ ngủ, nên gateway và cả 5 node phải cùng nạp bản này. Bản cũ và bản mới không chạy chung được. Sau đó đổi chu kỳ hay chế độ ngủ thì làm trên dashboard, **không phải nạp lại**.

Mở **ESP-IDF PowerShell**, đứng ở thư mục gốc của repo. Nạp xong mỗi board thì bấm **Ctrl+]** để thoát monitor rồi sang board kế tiếp.

```powershell
cd firmware\gateway_coordinator
idf.py -p COM12 build flash monitor
cd ..\..
.\tools\build_node.ps1 n    COM7
.\tools\build_node.ps1 n1   COM10
.\tools\build_node.ps1 n2   COM8
.\tools\build_node.ps1 n1_1 COM11
.\tools\build_node.ps1 n2_1 COM5
```

Trong log của node, kiểm tra 2 dòng: `Cau hinh: chu ky 5 s, deep sleep: tat` (giá trị ban đầu) và `Cong suat phat: .. dBm` (chép số này vào mục 10 của báo cáo).

Nếu gateway vừa tạo mạng mới, địa chỉ các node có thể đổi: xem mục 6.4 trước khi nạp N1, N2, N1.1, N2.1.

### Bước 2. Mở dashboard

Đóng hết monitor, rồi chạy ở thư mục gốc của repo:

```powershell
.\tools\run_dashboard.ps1
```

Vào `http://127.0.0.1:8000`, chọn cổng COM cho gateway và các node cần đo RTT, bấm **Kết nối**. Lần đầu trên máy mới thì cài Python trước (mục 5).

### Bước 3. Chọn chu kỳ và chế độ ngủ

Ở khung **Phiên đo T1–T8**, chọn bài test thì dashboard tự điền giá trị theo bảng dưới. Bấm **Áp dụng** rồi chờ dòng trạng thái báo *Mọi node đang online đã chạy đúng*, sau đó mới bấm **Bắt đầu đo**.

| Bài | Chu kỳ | Chế độ ngủ (N1.1, N2.1) | Báo OFFLINE sau |
|---|---:|---|---:|
| T1–T5 | 5 s | tắt | 20 s |
| T6 | 3 s | tắt | 14 s |
| T7 | 30 s, đo xong đổi 120 s | bật | 95 s, 365 s |
| T8 | 30 s | bật | 95 s |

- Node nhận cấu hình mới trong gói ACK của lần gửi kế tiếp, nên phải chờ tối đa một chu kỳ **cũ** (đang 120 s thì chờ tới 2 phút), rồi thêm một chu kỳ mới để gateway xác nhận.
- Chế độ ngủ chỉ bật được khi chu kỳ từ 30 s. Router và gateway không bao giờ ngủ.
- Đang đo thì không đổi được. Gateway và node nhớ lựa chọn cả khi mất điện.

### Bước 4. Đo

Với mỗi kịch bản: chọn bài, nhập kịch bản và khoảng cách, tích node cần thống kê → **Bắt đầu đo** → chờ đủ → **Kết thúc đo**. File tự lưu vào `wsn_logs/<bài>/<phiên>/`, tổng hợp ở `wsn_logs/tong_hop.csv`.

| Bài | Bật những board nào | Làm gì | Đo bao lâu | Chỉ tiêu trong báo cáo |
|---|---|---|---|---|
| T1 | GW và cả 5 node | Đặt DHT11 cạnh nhiệt kế chuẩn, ghi số của nhiệt kế | ≥ 30 mẫu mỗi điểm, 3 vùng nhiệt | ±2 °C; ≤ ±1,0 °C sau bù offset |
| T2 | GW, N | Tích N, cắm cổng N | 10 phút (≥ 100 gói) | PDR ≥ 95 %, RTT ≤ 300 ms |
| T3 | GW và cả 5 node | Tích N1, N2, N1.1, N2.1; cắm cổng của cả 5 node để có log từng chặng | 10 phút (≥ 100 gói mỗi node) | 2-hop: PDR ≥ 90 %, RTT ≤ 500 ms; 3-hop: PDR ≥ 90 %, RTT ≤ 600 ms |
| T4 | Tăng dần: N; +N1; +N2; +N1.1; +N2.1 | Mỗi mức một phiên `tai_1` … `tai_5`; node chưa tới lượt thì tắt nguồn | 10 phút mỗi mức | So sánh PDR, RTT |
| T5 | GW, N (thêm node của chặng cần khảo sát) | Mỗi vị trí hoặc vật cản một phiên: 3 m, 10 m, qua tường, trong/ngoài tủ | 10 phút mỗi vị trí | So sánh RSSI, LQI, PDR, RTT |
| T6 | GW và cả 5 node | Rút nguồn relay và bấm **Vừa rút nguồn** cùng lúc; khi đã OFFLINE thì cắm lại và bấm **Vừa cắm lại**. Lần lượt N1, N2, N | 5 lần mỗi relay | Phát hiện < 15 s; ghi thời gian phục hồi |
| T7 | GW, N, N1, N1.1 | Mắc đồng hồ/INA219 nối tiếp nguồn N1.1; đo dòng thức, TX, RX, ngủ; thời gian thức lấy từ log `Deep sleep .. ms (thuc .. ms)` | Vài chu kỳ ở 30 s, lặp lại ở 120 s | Ghi số đo thật, so sánh 2 chu kỳ |
| T8 | GW và cả 5 node | Làm nóng N2.1 quá 45 °C, N2 quá 35 °C; làm mát N1.1 dưới 18 °C; xem cảnh báo, lịch sử, xuất CSV, quay video | 30 phút | ALARM đúng ngưỡng, hiển thị ≤ 2 s |

Trước khi đo thật, chạy thử T3 khoảng 10 phút: nếu tỷ lệ mất ACK của N1, N2 vẫn cao thì dừng lại xử lý, chưa đo các bài khác.

---

## 1. Tổng quan và cấu trúc thư mục

```text
wsn_temperature_new/
├── components/                     # Component ESP-IDF dùng chung cho gateway và node
│   ├── wsn_protocol/               # DATA 12 byte wsn_pkt_t, APP_ACK 5 byte wsn_ack_t, kênh/cluster/endpoint, bit flags
│   ├── wsn_topology/               # Bảng cây mạng: ID, cha, tầng, vai trò, tên, ngưỡng nhiệt
│   ├── wsn_cfg/                    # Chu kỳ gửi và chế độ ngủ: giá trị hợp lệ, lưu NVS
│   ├── wsn_sensor/                 # Driver DHT11 bit-bang qua GPIO open-drain
│   ├── wsn_alarm/                  # Cảnh báo ngưỡng: bật sau 2 lần vượt liên tiếp, tắt có hysteresis
│   ├── wsn_relay/                  # Chống trùng, chuyển DATA lên cha và APP_ACK xuống con (chỉ Router)
│   └── wsn_zb/                     # Stack Zigbee, tạo/gia nhập mạng, gửi/nhận, hàng đợi gửi chung, RSSI/LQI
│       └── idf_component.yml       # esp-zigbee-lib / esp-zboss-lib ~1.6.0
├── firmware/
│   ├── gateway_coordinator/        # Project ESP-IDF của gateway
│   │   ├── main/main.c             # Nhận DATA, trả APP_ACK, theo dõi online/offline, in JSON
│   │   ├── partitions.csv          # Có zb_storage, zb_fct
│   │   └── sdkconfig.defaults      # esp32c6, Zigbee ZCZR, radio native
│   └── node/                       # Project ESP-IDF dùng chung cho mọi node
│       ├── main/main.c             # Vòng lặp đo – đóng gói – gửi – chờ APP_ACK (RTT); deep sleep cho ED
│       ├── main/Kconfig.projbuild  # WSN_NODE_ID, WSN_PARENT_ADDR, WSN_DHT_GPIO
│       ├── cfg/<node>.defaults     # ID và short address cha của từng node
│       ├── cfg/role_router.defaults# CONFIG_ZB_ZCZR=y
│       ├── cfg/role_ed.defaults    # CONFIG_ZB_ZED=y
│       ├── partitions.csv
│       └── sdkconfig.defaults
├── server/                         # Dashboard FastAPI cho T1–T8 (chạy bằng tools/run_dashboard.ps1)
│   ├── topology.py                 # Bản sao bảng topology (tên, ngưỡng) phải khớp wsn_topology.c
│   ├── stats.py, database.py       # Trạng thái node, PDR, SQLite, export CSV
│   ├── ingest.py, ports.py         # Mỗi cổng COM một luồng đọc, tự nối lại, nhớ lựa chọn cổng; chế độ giả lập
│   ├── measure.py                  # Phiên đo: tạo thư mục, ghi log/CSV liên tục, hoàn tất phiên dở dang
│   ├── results.py, fileio.py       # Ghép RTT, summary.csv, tong_hop.csv
│   ├── tests/                      # Kiểm tra bằng dữ liệu giả, không cần mạch
│   ├── static/                     # Giao diện web
│   ├── .venv/                      # Môi trường Python (bị .gitignore)
│   └── data/                       # wsn_dashboard.db, ports.json, blynk_config.json có token (bị .gitignore)
├── tools/build_node.ps1            # Build (và nạp + monitor) cho một node
├── tools/run_dashboard.ps1         # Chạy dashboard
├── tieu_chi.py                     # Chỉ tiêu và cách kết luận từng bài test, theo báo cáo
├── wsn_node.py                     # Logger dòng lệnh, dự phòng cho dashboard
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
| N | 3 | 1 | Router | GW | 18 – 40 | `n` | `n.defaults` |
| N1 | 1 | 2 | Router | N | 18 – 30 | `n1` | `n1.defaults` |
| N2 | 2 | 2 | Router | N | ≤ 35 | `n2` | `n2.defaults` |
| N1.1 | 5 | 3 | End Device | N1 | 18 – 26 | `n1_1` | `n1_1.defaults` |
| N2.1 | 6 | 3 | End Device | N2 | ≤ 45 | `n2_1` | `n2_1.defaults` |

ID 4 được để trống (trước đây dành cho N4). Chu kỳ gửi không nằm trong bảng này: mọi node dùng chung một chu kỳ, chọn trên dashboard (mục 6.5).

### Địa chỉ cha (`CONFIG_WSN_PARENT_ADDR`)

Đây là **short address Zigbee 16 bit** của node cha, không phải cổng COM. Mỗi node in short address của mình trong log khi gia nhập mạng, ví dụ `Da gia nhap mang. PAN ID: 0x...., Short Addr: 0x....`.

| Node | Giá trị hiện tại | Ý nghĩa |
|---|---|---|
| N | `0x0000` | Cha là GW, nên code luôn dùng `0x0000` và bỏ qua giá trị cấu hình. |
| N1, N2 | `0x923c` | Short address của N (đọc từ `src_addr` của gói N trong JSON gateway, 28/12/2026). |
| N1.1 | `0x58c5` | Short address của N1 (đọc từ log `RX N1 ... src_short` của N, 29/12/2026). |
| N2.1 | `0xbaf5` | Short address của N2 (đọc từ log `RX N2 ... src_short` của N, 29/12/2026). |

Khi gateway tạo mạng mới (factory reset hoặc xóa flash), short address có thể thay đổi. Lúc đó cần đọc lại log của từng node cha, sửa `cfg/*.defaults` rồi build và nạp lại các node con.

### Cổng COM trên máy phát triển

| Board | Cổng |
|---|---|
| Gateway | COM12 |
| N | COM7 |
| N1 | COM10 |
| N1.1 | COM11 |
| N2 | COM8 |
| N2.1 | COM5 |

Cổng COM có thể đổi khi cắm sang lỗ USB khác. Trước khi nạp, kiểm tra lại: board gateway in JSON `{"type":"telemetry",...}`, board node in `WSN_NODE: Nut <tên> ...`. Nạp nhầm firmware node vào cổng của gateway sẽ xóa gateway.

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
 │    gateway main.c      : giải mã → in 1 dòng JSON ra cổng USB (COM12)    │
 │    (song song)         : task giám sát in JSON khi node mất tín hiệu     │
 └───────────────────────────────┬──────────────────────────────────────────┘
                                 │ dây USB, 115200 baud, mỗi packet 1 dòng
                                 ▼
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ ⑤ MÁY TÍNH — dashboard (server/)                                         │
 │    đọc dòng JSON → ghi CSV + SQLite → đếm seq để tính PDR                │
 │    "Kết thúc đo" → ghi summary.csv và tong_hop.csv                       │
 └──────────────────────────────────────────────────────────────────────────┘
```

Router (N, N1, N2) làm **hai việc song song**: đo và gửi số đo của chính nó (giống ①), đồng thời chuyển tiếp packet của node con (②, ③).

**APP_ACK đi ngược lại.** Ngay khi nhận DATA ở ④, gateway trả một gói APP_ACK 5 byte (`node_id`, `seq`, chu kỳ, chế độ ngủ) về **chặng vừa gửi tới** (N). N tra `wsn_topo_next_hop_down()` để biết con nào dẫn tới N1.1 (là N1) và gửi xuống địa chỉ của N1 mà nó đã học được từ gói DATA đi lên. N1 làm tương tự và gửi tới N1.1. N1.1 lấy thời điểm nhận ACK trừ thời điểm gửi DATA để ra RTT và in `RTT_CSV,N1.1,<seq>,<rtt_ms>`. Quá 2 s không có ACK thì in `-1`. RTT **không** được gửi lên gateway. Đường đi chi tiết từng chặng: xem `note_log.md`, mục 3.

### 3.2 Dữ liệu đổi "hình dạng" qua từng chặng

Vẫn là con số 24 °C đó, nhưng ở mỗi chặng nó được biểu diễn khác nhau:

| Chặng | Dạng dữ liệu | Ví dụ |
|---|---|---|
| Dây DATA của DHT11 | 40 xung điện. Xung cao ngắn (~27 µs) là bit 0, xung dài (~70 µs) là bit 1 | `_‾_‾‾‾_‾_...` |
| Trong RAM của node | 5 byte DHT11 → struct `wsn_sensor_sample_t` | `temp_c = 24.0`, `hum_pct = 60.0` |
| Gói tin trên sóng Zigbee | Struct `wsn_pkt_t`, 12 byte, little-endian | `05 2A00 FA470300 6009 0000 00` |
| Sau 2 lần relay (tới GW) | Vẫn 12 byte đó, chỉ khác byte `flags` (bit 6–7 = 2) | `... 0000 80` |
| Cổng USB của gateway | Một dòng chữ JSON | `{"type":"telemetry","node_id":5,"temp":24.00,...,"hop":3,"rssi":-52,"lqi":255,...}` |
| Trên máy tính | Một dòng CSV + một bản ghi SQLite | `2026-12-16T14:54:02.123,...,24.0,...` |
| Cuối lần đo | Một dòng tổng kết cho mỗi node | `N1.1, hop 3, nhận 98/100, PDR 98%, DAT` |

Cách đọc 12 byte trong ví dụ trên:

```text
05          → node_id = 5           (N1.1)
2A 00       → seq     = 0x002A = 42
FA 47 03 00 → ts      = 0x000347FA = 215034 ms (node đã chạy ~3,6 phút)
60 09       → temp    = 0x0960 = 2400 → 24.00 °C
00 00       → vbat    = 0 (chưa đo pin)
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

1. Tra `CONFIG_WSN_NODE_ID` trong bảng topology để biết vai trò, cha, ngưỡng nhiệt của node.
2. Xác định địa chỉ cha. Nếu cha là GW thì dùng `0x0000`; nếu không thì dùng `CONFIG_WSN_PARENT_ADDR`.
3. Tạo hàng đợi ACK. Đăng ký `on_rx` của `main.c`: APP_ACK của chính node thì đưa vào hàng đợi ACK, các gói khác chuyển cho `wsn_relay_on_rx()` nếu node có con (khi đó gọi `wsn_relay_start()` trước).
4. Gọi `wsn_sensor_init()`, sau đó `wsn_zb_start()`.
5. Đọc chu kỳ và chế độ ngủ đã lưu bằng `wsn_cfg_load()` (chưa có thì 5 s, không ngủ).
6. Nếu là End Device và chế độ ngủ bật: chờ vào mạng rồi đo ngay. Nếu không: chờ 6 s rồi gọi `wsn_sensor_probe()` để thử đọc cảm biến một lần lúc khởi động.
7. Vòng lặp vô hạn, mỗi vòng:
   - `apply_new_cfg()`: ACK vừa nhận mang cấu hình khác thì dùng ngay và lưu lại.
   - End Device có chế độ ngủ bật thì `deep_sleep_rest()` và không đi tiếp (xem mục 6.5).
   - `vTaskDelayUntil(next_period_s())`.
   - Nếu `wsn_zb_is_joined()` trả về false thì bỏ qua vòng này. Khi đó `seq` **không tăng**.
   - `measure_send()`: gọi `wsn_sensor_read()`. Nếu đọc thành công thì gọi `wsn_alarm_update()`. Nếu lỗi thì giữ nguyên trạng thái cảnh báo cũ.
   - `wsn_pkt_make()` đóng gói `node_id`, `seq++`, `ts` (uptime tính bằng ms), `vbat = 0` (chưa đo pin, `VBAT_NOT_MEASURED`), mã lỗi, nhiệt độ và trạng thái alarm.
   - Xóa hàng đợi ACK, ghi `t0 = esp_timer_get_time()`, `wsn_zb_send(parent, WSN_CMD_DATA, ...)` rồi in log `SEND <node> -> <cha> | seq=..., temp=..., flags=..., tsn=...`.
   - `wait_ack_print_rtt()`: chờ APP_ACK có đúng `seq` tối đa 2 s, in `RTT_CSV,<tên>,<seq>,<rtt_ms>` (`-1` nếu quá hạn).

Vì dùng `vTaskDelayUntil`, chu kỳ gửi giữ đúng giá trị đã chọn dù thời gian đọc cảm biến và chờ ACK thay đổi (miễn tổng thời gian một vòng không vượt chu kỳ). Packet đầu tiên được gửi khoảng 11 s sau khi khởi động.

#### 3.3.3 Định dạng packet `wsn_pkt_t`: `components/wsn_protocol/include/wsn_protocol.h`

Struct `packed`, đúng 12 byte (có `_Static_assert` kiểm tra), little-endian (ESP32-C6):

| Byte | Trường | Kiểu | Ý nghĩa |
|---:|---|---|---|
| 0 | `node_id` | `uint8_t` | ID node **nguồn**. Relay giữ nguyên trường này. |
| 1–2 | `seq` | `uint16_t` | Số thứ tự. Bắt đầu từ 0 sau mỗi lần reset, quay vòng sau 65535. |
| 3–6 | `ts` | `uint32_t` | Uptime của node nguồn (ms). |
| 7–8 | `temp_c_x100` | `int16_t` | Nhiệt độ × 100 (cắt phần lẻ). Bằng **0** khi có lỗi cảm biến. |
| 9–10 | `vbat_mv` | `uint16_t` | Điện áp pin (mV). Hiện luôn là **0**, nghĩa là chưa đo. |
| 11 | `flags` | `uint8_t` | Xem bảng bên dưới. |

| Bit `flags` | Macro | Ý nghĩa |
|---|---|---|
| 0 | `WSN_FLAG_SENSOR_ERR` | Lỗi cảm biến. |
| 1 | `WSN_FLAG_LOW_BAT` | Pin yếu. Đã định nghĩa nhưng **chưa có code nào bật bit này**. |
| 2 | `WSN_FLAG_ALARM` | Nhiệt độ vượt ngưỡng 2 lần đo liên tiếp (tắt có hysteresis). |
| 3–5 | `WSN_SENSOR_ERR_MASK` | Mã lỗi: 1 `NO_RESPONSE`, 2 `BUS_LOW`, 3 `TIMING`, 4 `CHECKSUM`. |
| 6–7 | `WSN_RELAY_CNT_MASK` | Số lần đã relay (0–3, dừng tăng ở 3). Số hop ứng dụng = `relay_cnt + 1`. |

Gói thứ hai là **APP_ACK** (`wsn_ack_t`, `packed`, đúng 5 byte): byte 0 `node_id` (node nguồn của DATA được xác nhận), byte 1–2 `seq`, byte 3 `period_s` (chu kỳ gửi, giây), byte 4 `sleep` (1 = End Device ngủ giữa hai lần gửi). Cluster `0xFC01` chỉ có hai gói này:

| `custom_cmd_id` | Macro | Payload | Hướng |
|---|---|---|---|
| `0x00` | `WSN_CMD_DATA` | `wsn_pkt_t`, 12 byte | node → cha → … → GW |
| `0x01` | `WSN_CMD_ACK` | `wsn_ack_t`, 5 byte | GW → … → con → node nguồn |

Cách gói tin được truyền qua Zigbee (`wsn_zb_send(dst, cmd, data, len)` trong `components/wsn_zb/wsn_zb.c`):

- Hàm gọi là `esp_zb_zcl_custom_cluster_cmd_req`.
- Chế độ địa chỉ `16_ENDP_PRESENT`, gửi **unicast tới short address** đích.
- Endpoint nguồn và đích đều là 1; profile HA (`0x0104`); cluster `0xFC01`; `custom_cmd_id = cmd`; hướng client → server.
- Kênh cố định **25** (`esp_zb_set_primary_network_channel_set(1 << 25)`).
- Hàm chỉ trả về TSN. APP_ACK chỉ dùng để **đo RTT**; **không có gửi lại** ở tầng ứng dụng.
- Code chạy trong callback của stack (relay, gateway) không gọi `wsn_zb_send()` mà gọi `wsn_zb_post()`: bản tin vào **hàng đợi gửi chung** 16 phần tử và task `wsn_zb_tx` gửi sau.

#### 3.3.4 Nhận và relay ở Router: `components/wsn_relay/wsn_relay.c`

1. Stack Zigbee gọi `zb_action_handler` → `handle_custom_cmd()`. Hàm này kiểm tra endpoint, cluster, mã lệnh (`0x00` hoặc `0x01`) và kích thước payload (≥ 12 byte cho DATA, ≥ 5 byte cho ACK), rồi chép payload vào `wsn_zb_rx_t` (`cmd`, `src_short`, `rssi`, `lqi`, `pkt`/`ack`) và gọi `on_rx(&rx)`.
2. `wsn_relay_on_rx()` chạy trong ngữ cảnh của stack Zigbee. Với **DATA** (`relay_data()`):
   - Kiểm tra `node_id` có thuộc cây con của node hiện tại không (`wsn_topo_is_descendant`). Nếu không thì log `REJECT`.
   - **Học địa chỉ con**: con dẫn tới nguồn là `wsn_topo_next_hop_down(self, node_id)`; ghi `src_short` của frame vào `s_child_short[]`. Khi địa chỉ đổi thì log `ROUTE | <con> = 0x....`.
   - Log `RX ... rssi=..., lqi=...` (RSSI/LQI của chặng vừa nhận).
   - Chống trùng theo cặp (node nguồn, `seq`): mỗi node nguồn nhớ 16 `seq` gần nhất, coi là trùng nếu cùng `seq` đã thấy trong **60 s**. Nếu trùng thì log `DUP`.
   - Tăng `relay_cnt` bằng `wsn_pkt_inc_relay()` rồi `wsn_zb_post(parent_short, WSN_CMD_DATA, ...)`. Hàng đợi gửi chung đầy thì log `DROP`, ngược lại log `FORWARD ... (rx= fwd= dup= rej= drop=)`.
3. Với **APP_ACK** (`relay_ack()`): tìm con dẫn tới `ack.node_id` bằng `wsn_topo_next_hop_down()`, lấy địa chỉ đã học, `wsn_zb_post(địa chỉ con, WSN_CMD_ACK, ...)`. Chưa biết địa chỉ hoặc hàng đợi đầy thì log `ACK_DROP`.
4. Task `wsn_zb_tx` (trong `wsn_zb.c`) gửi bản tin ra. Nếu node chưa ở trong mạng thì bỏ và log `TX_DROP`.

Việc relay này diễn ra ở **tầng ứng dụng**. Bên dưới, mỗi lần unicast từ con lên cha vẫn có thể đi qua mesh routing của Zigbee qua nhiều hop vô tuyến. End Device cũng có thể gia nhập mạng qua một router khác với cha logic của nó. Vì vậy `hop` trong báo cáo là số hop **logic**, không phải số hop vô tuyến.

#### 3.3.5 Gateway: `firmware/gateway_coordinator/main/main.c`

`on_rx()` được `wsn_zb` gọi khi có bản tin tới (gateway chỉ xử lý DATA, bỏ qua bản tin khác):

1. Bỏ packet nếu `node_id` không có trong topology hoặc là GW.
2. Trả APP_ACK (`node_id`, `seq`) bằng `wsn_zb_post(src_short, WSN_CMD_ACK, ...)`, tức là về **chặng vừa gửi tới**. Gói trùng cũng được ACK, vì ACK trước có thể đã mất. Hàng đợi đầy thì log `ACK_DROP`.
3. Đánh dấu `dup=1` nếu `seq` bằng `seq` của packet trước đó từ cùng node. Gateway chỉ so với packet liền trước và vẫn in packet trùng ra.
4. Cập nhật trạng thái online và `last_seen` của node. Nếu node chuyển từ UNKNOWN hoặc OFFLINE sang online, in JSON `node_status` với `online`.
5. In một dòng JSON `telemetry`. Mutex `s_out_mutex` đảm bảo các dòng không bị chen lẫn nhau.

`node_watchdog_task()` chạy mỗi 1 s:

- Nếu một node đang ONLINE mà không nhận được packet trong `NODE_OFFLINE_TIMEOUT_MS(period_s) = (3 × period_s + 5) s`, gateway in `node_status` offline với `reason="data_timeout"`. `period_s` là chu kỳ đang chọn trên dashboard (20 s với chu kỳ 5 s). Vừa đổi chu kỳ thì node chưa xác nhận vẫn được tính theo chu kỳ cũ nếu chu kỳ cũ dài hơn, để không báo mất nhầm.
- Nếu sau 60 s (`NODE_STARTUP_GRACE_MS`) hoặc `3 × period_s + 5` s, lấy số lớn hơn, từ lúc khởi động mà vẫn chưa nhận packet nào từ một node, gateway in offline với `reason="startup_no_data"`.

Đầu ra là UART console mặc định của gateway (`CONFIG_ESP_CONSOLE_UART_DEFAULT`), baud **115200**. Các dòng log ESP-IDF như `I (...) GW_COORD: ...` cũng đi chung UART với JSON.

**JSON `telemetry`** (một dòng):

```json
{"type":"telemetry","node_id":5,"name":"N1.1","seq":42,"ts":215034,"temp":24.00,
 "sensor_ok":true,"sensor_error_code":0,"sensor_error":null,"vbat":0,"flags":128,
 "src_addr":"0x029C","relay_cnt":2,"hop":3,"rssi":-52,"lqi":255,"dup":0}
```

| Trường | Nguồn |
|---|---|
| `temp` | `temp_c_x100 / 100` (in 2 chữ số thập phân). Là `null` nếu có lỗi cảm biến. |
| `sensor_ok`, `sensor_error_code`, `sensor_error` | Lấy từ bit 0 và bit 3–5 của `flags`. `sensor_error` là tên lỗi dạng chuỗi hoặc `null`. |
| `src_addr` | Short address của **chặng cuối** (node vừa gửi trực tiếp tới GW, thường là N), không phải node nguồn. |
| `relay_cnt`, `hop` | Lấy từ bit 6–7 của `flags`; `hop = relay_cnt + 1`. |
| `vbat` | Luôn là `0` (chưa đo pin). |
| `rssi`, `lqi` | RSSI (dBm) và LQI của **chặng cuối** (frame từ `src_addr` tới GW). RSSI lấy từ header ZCL, LQI từ APS indication; `lqi = 0` nếu không lấy được. |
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
Gateway gửi `rssi` và `lqi` của chặng cuối nên hai cột này đã có số. Cột `rtt_ms` luôn trống, vì RTT chỉ được in ở log của node nguồn (`RTT_CSV`, xem mục 6.6), không gửi lên gateway. `vbat = 0` được ghi bình thường như một số.

### 3.4 Vai trò của từng file

#### Component dùng chung (`components/`)

Các component này được cả gateway và node dùng chung. Nhờ vậy, những gì hai bên phải giống nhau, như định dạng packet và topology, chỉ được định nghĩa **một lần**.

| File | Mục đích (vì sao cần nó) | Tác dụng (nó làm gì) | Ai dùng |
|---|---|---|---|
| `wsn_protocol/include/wsn_protocol.h`, `wsn_protocol.c` | Là **"hợp đồng" chung** giữa node, router và gateway. Mọi bên phải hiểu 12 byte theo cùng một cách, nếu không gateway sẽ giải mã sai. | Định nghĩa struct `wsn_pkt_t` 12 byte (DATA, `WSN_CMD_DATA = 0x00`), `wsn_ack_t` 5 byte (APP_ACK, `WSN_CMD_ACK = 0x01`), kênh 25, cluster `0xFC01`, endpoint 1 và ý nghĩa từng bit `flags`. `wsn_pkt_make()` đóng gói một số đo; `wsn_pkt_inc_relay()` tăng bộ đếm relay. | Node, router, gateway |
| `wsn_topology/include/wsn_topology.h`, `wsn_topology.c` | **Bản đồ mạng duy nhất.** Thay vì mỗi firmware tự ghi cứng "ai là cha của ai", mọi nơi tra cùng một bảng. | Bảng `s_topo` gồm ID, cha, tầng, vai trò, tên và ngưỡng nhiệt. Các hàm tra cứu: `wsn_topo_get()` lấy thông tin node, `wsn_topo_has_children()` hỏi node có phải Router không, `wsn_topo_is_descendant()` hỏi node X có thuộc nhánh của mình không, `wsn_topo_next_hop_down()` hỏi con nào dẫn xuống node X. | Node (biết mình là ai), relay (lọc packet, chuyển ACK xuống), gateway (tên node, danh sách giám sát) |
| `wsn_cfg/include/wsn_cfg.h`, `wsn_cfg.c` | Chu kỳ và chế độ ngủ phải **đổi được lúc đang chạy** và còn giữ khi mất điện. | Struct `wsn_cfg_t`, `wsn_cfg_valid()` kiểm tra giá trị (3–120 s, ngủ từ 30 s), `wsn_cfg_load()`/`wsn_cfg_save()` đọc ghi NVS. | Node, gateway |
| `wsn_sensor/include/wsn_sensor.h`, `wsn_sensor.c` | **Tách phần cứng ra khỏi logic.** `main.c` chỉ cần gọi "đọc nhiệt độ", không phải biết chi tiết giao thức xung của DHT11. Đổi sang cảm biến khác chỉ cần sửa file này. | Driver DHT11 bit-bang: gửi start, đo độ dài xung, ghép 40 bit, kiểm tra checksum, thử lại 3 lần. Phân loại lỗi thành 4 mã (`NO_RESPONSE`, `BUS_LOW`, `TIMING`, `CHECKSUM`) để biết hỏng ở đâu. | Node |
| `wsn_alarm/include/wsn_alarm.h`, `wsn_alarm.c` | **Chống cảnh báo nhấp nháy.** DHT11 dao động ±1 °C quanh ngưỡng. Không có hysteresis thì cờ ALARM sẽ bật/tắt liên tục. | Bật cảnh báo khi nhiệt độ ra ngoài `[low, high]` **2 lần đo liên tiếp** (`WSN_ALARM_CONFIRM_COUNT`); chỉ tắt khi nhiệt độ quay lại bên trong `[low+1, high−1]`. | Node |
| `wsn_zb/include/wsn_zb.h`, `wsn_zb.c` | **Giấu sự phức tạp của Zigbee.** Stack ESP Zigbee cần rất nhiều bước cài đặt. File này gói tất cả lại thành vài hàm đơn giản: start, gửi, xếp hàng gửi, nhận, hỏi trạng thái. | Khởi tạo NVS và radio. Tạo endpoint và cluster (client + server cho mọi vai trò). ED bật rx-on-when-idle. Coordinator **tạo mạng**, Router/ED **quét và gia nhập**; nếu thất bại thì thử lại. Mở permit-join cho node con. `wsn_zb_send()` gửi DATA hoặc ACK tới một short address; `wsn_zb_post()` đưa vào hàng đợi gửi chung cho task `wsn_zb_tx`. Khi nhận được, kiểm tra kích thước theo mã lệnh, gắn RSSI/LQI rồi gọi callback `on_rx`. Kiểm tra vai trò khai báo trong code có khớp với cấu hình build (ZED/ZCZR) không. | Node, router, gateway |
| `wsn_relay/include/wsn_relay.h`, `wsn_relay.c` | **Biến Router thành trạm trung chuyển** để node xa vẫn đưa được dữ liệu về GW, đồng thời đếm được số hop. | DATA: lọc packet không thuộc nhánh, học địa chỉ con, loại packet trùng, tăng `relay_cnt`, xếp vào hàng đợi gửi chung lên cha. APP_ACK: chuyển xuống con dẫn tới node nguồn. Đếm `rx`/`fwd`/`dup`/`rej`/`drop` để chẩn đoán. | Chỉ node có con (N, N1, N2) |
| `*/CMakeLists.txt` của mỗi component | Khai báo component cho hệ thống build ESP-IDF. | Liệt kê file nguồn, thư mục include và các component phụ thuộc. | Hệ thống build |
| `wsn_zb/idf_component.yml` | Khai báo thư viện cần tải. | Yêu cầu `esp-zigbee-lib` và `esp-zboss-lib` ~1.6.0. | Component Manager |

#### Firmware gateway (`firmware/gateway_coordinator/`)

| File | Mục đích | Tác dụng |
|---|---|---|
| `main/main.c` | **Cầu nối giữa mạng Zigbee và máy tính.** Đây là nơi duy nhất mọi dữ liệu đổ về. | `on_rx()` giải mã 12 byte, trả APP_ACK và in JSON `telemetry` (có `rssi`, `lqi`). `node_watchdog_task()` phát hiện node mất tín hiệu và in `node_status`. Một mutex giữ cho các dòng JSON không bị chen lẫn. |
| `sdkconfig.defaults` | Cấu hình build cố định cho gateway. | Chip esp32c6, bật Zigbee vai trò ZCZR, radio native, dùng bảng partition tùy chỉnh. |
| `partitions.csv` | Stack Zigbee **bắt buộc** có vùng flash riêng để lưu thông tin mạng. | Thêm hai phân vùng `zb_storage` (16K) và `zb_fct` (1K) bên cạnh `nvs` và `factory`. |
| `CMakeLists.txt` | Gắn project với thư mục component dùng chung. | `EXTRA_COMPONENT_DIRS = ../../components`. |
| `main/CMakeLists.txt`, `main/idf_component.yml` | Khai báo phụ thuộc của `main`. | Dùng `wsn_protocol`, `wsn_topology`, `wsn_zb` và thư viện Zigbee. |

#### Firmware node (`firmware/node/`)

| File | Mục đích | Tác dụng |
|---|---|---|
| `main/main.c` | **Một firmware chung cho cả 5 node.** Không phải duy trì 5 bản code riêng. | Đọc ID node từ cấu hình, tự suy ra vai trò và cha. Nếu node có con thì bật relay. Chạy vòng lặp đo → cảnh báo → đóng gói → gửi → chờ APP_ACK, in `RTT_CSV`. End Device có thể chạy chế độ deep sleep. |
| `main/Kconfig.projbuild` | Tạo các **tham số cấu hình** để mỗi node khác nhau mà không phải sửa code. | Định nghĩa `WSN_NODE_ID`, `WSN_PARENT_ADDR`, `WSN_DHT_GPIO` cùng giá trị mặc định. Chu kỳ gửi **không** nằm ở đây mà chọn trên dashboard. |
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
        ◆ có node con? ── có ──► wsn_relay_start() (xóa bảng địa chỉ con)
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
   ┌─ mỗi node, mỗi chu kỳ:   đọc DHT11 → cảnh báo → đóng gói 12 byte → gửi cho cha
   │                          → chờ APP_ACK ≤ 2 s → in RTT_CSV
   ├─ mỗi Router: nhận DATA con → lọc, học địa chỉ con → relay_cnt++ → hàng đợi → gửi cho cha
   │              nhận APP_ACK → tìm con dẫn tới node nguồn → hàng đợi → gửi xuống
   ├─ gateway: nhận DATA → APP_ACK về chặng vừa gửi → in JSON telemetry (online nếu node mới xuất hiện)
   └─ wsn_node.py: đọc JSON → CSV/SQLite → cập nhật thống kê PDR
        │
        ▼
 GIAI ĐOẠN E ─ SỰ CỐ VÀ PHỤC HỒI
   node mất nguồn / mất sóng / relay chết
        ──► gateway không nhận packet quá 3 × period_s + 5 s (20 s) ──► JSON node_status "offline"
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

#### 3.6.2 `wsn_alarm`: cảnh báo xác nhận 2 lần, tắt có hysteresis

```text
wsn_alarm_init(low, high, hyst=1)   ──► active = false, exceed_count = 0

wsn_alarm_update(temp)
  ◆ active == false ?
  │   ├─ ◆ temp < low  HOẶC  temp > high ──► exceed_count++
  │   │      ◆ exceed_count ≥ 2 ──► active = true                (BẬT)
  │   └─ ngược lại ──► exceed_count = 0
  └─ active == true ?
      └─ ◆ low+hyst ≤ temp ≤ high−hyst ──► active = false, exceed_count = 0   (TẮT)
  return active

Ví dụ N1 (18–30 °C): 31 °C → chưa bật ; 31 °C lần nữa → BẬT ; 30 °C → vẫn BẬT ; 29 °C → TẮT
                    31 °C → 25 °C → 31 °C → chưa bật (không liên tiếp)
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
  ◆ End Device ──► esp_zb_set_rx_on_when_idle(true)   (nhận APP_ACK ngay, không chờ poll)
  tạo endpoint 1: Basic cluster + custom 0xFC01
       (client: để gửi ; server: mọi vai trò, để nhận — ED cần server để nhận APP_ACK)
  đăng ký endpoint, action handler, APS indication handler (lấy LQI), chọn kênh 25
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

wsn_zb_send(dst, cmd, data, len)            (gọi từ task ứng dụng, không gọi từ callback)
  tạo yêu cầu ZCL (ep 1 → ep 1, cluster 0xFC01, cmd 0x00 DATA / 0x01 ACK, payload len byte)
  lock stack ──► esp_zb_zcl_custom_cluster_cmd_req ──► unlock ──► return TSN

wsn_zb_post(dst, cmd, data, len)            (gọi được trong callback của stack)
  ◆ len > 12 HOẶC hàng đợi 16 phần tử đầy ──► return false
  chép vào hàng đợi gửi chung ──► return true
tx_task "wsn_zb_tx"  ↺ mãi mãi
  chờ bản tin ──◆ chưa vào mạng ──► log TX_DROP, bỏ
             └─► wsn_zb_send(dst, cmd, data, len)

Nhận: stack ──► aps_indication_cb (cluster 0xFC01: nhớ src + LQI, return false)
      stack ──► zb_action_handler
  ◆ là CUSTOM_CLUSTER_REQ ──► handle_custom_cmd
       ◆ status lỗi                    ──► bỏ
       ◆ sai endpoint / cluster        ──► bỏ (không phải của WSN)
       ◆ cmd lạ HOẶC payload ngắn (DATA < 12, ACK < 3) ──► log REJECT, bỏ
       ◆ có on_rx ──► rx = {cmd, src_short, rssi (header ZCL), lqi (khớp src thì lấy, không thì 0)}
                     chép payload vào rx.pkt / rx.ack ──► on_rx(&rx)

wsn_zb_is_joined()
  ◆ s_joined == false ──► false
  lock ──► network_is_valid() (PAN ≠ 0xFFFF, short hợp lệ theo vai trò) ──► unlock
```

#### 3.6.6 `wsn_relay`: chuyển tiếp ở Router

```text
wsn_relay_start(self, parent_short)         (main.c gọi TRƯỚC wsn_zb_start)
  lưu self, parent ──► s_child_short[*] = 0xFFFF (chưa biết) ──► s_started = true

wsn_relay_on_rx(rx)                         (chạy trong callback của stack Zigbee)
  ◆ chưa start ──► return
  ◆ cmd = DATA ──► relay_data(pkt, src, rssi, lqi)
  ◆ cmd = ACK  ──► relay_ack(ack)

relay_data(pkt, src, rssi, lqi)
  ◆ node_id không có trong bảng HOẶC không phải con cháu ──► rej++, log REJECT, return
  con = wsn_topo_next_hop_down(self, node_id) ; ◆ địa chỉ con khác src ──► lưu src, log ROUTE
  rx++, log RX (kèm rssi, lqi)
  ◆ is_duplicate(node, seq) ──► dup++, log DUP, return
  sao chép packet ──► wsn_pkt_inc_relay
  ◆ wsn_zb_post(parent, DATA) thất bại ──► drop++, log DROP
  ngược lại ──► fwd++, log FORWARD (kèm rx/fwd/dup/rej/drop)

relay_ack(ack)
  con = wsn_topo_next_hop_down(self, ack.node_id)
  ◆ không có con HOẶC chưa biết địa chỉ con ──► log ACK_DROP
  ◆ wsn_zb_post(địa chỉ con, ACK) thất bại ──► log ACK_DROP

is_duplicate(node, seq)
  ↺ 16 ô nhớ của node: ◆ cùng seq VÀ cách đây < 60 s ──► true
  ghi (seq, thời điểm hiện tại) vào ô head ; head = (head+1) % 16 ──► false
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
  tạo hàng đợi ACK (4 phần tử)
  ◆ có node con ──► wsn_relay_start()
  on_rx = on_rx của main.c ; wsn_sensor_init(GPIO) ──► wsn_zb_start()
  s_cfg = wsn_cfg_load()                    (chu kỳ, chế độ ngủ đã lưu)
  ◆ không phải vừa thức dậy ──► seq = 0, ts_offset = 0, wsn_alarm_init(low, high, 1 °C)
  ◆ End Device VÀ ngủ bật ──► (khởi động nguội: chờ 2 s) ──► chờ vào mạng ≤ 15 s ──► measure_send()
  └─ còn lại ──► chờ 6 s ──► wsn_sensor_probe()
  ↺ mãi mãi:
     apply_new_cfg()                        (cấu hình trong ACK khác đang dùng ──► dùng và lưu NVS)
     ◆ End Device VÀ ngủ bật ──► deep_sleep_rest() (không trở về, xem mục 6.5)
     vTaskDelayUntil(next_period_s)
     ◆ chưa vào mạng ──► bỏ qua vòng này (seq không tăng)
     measure_send(parent, seq++, ts, &alarm)

on_rx(rx)                                   (callback từ wsn_zb)
  ◆ ACK VÀ ack.node_id == mình ──► đẩy {seq, thời điểm nhận} vào hàng đợi ACK, nhớ cấu hình đi kèm
  ◆ còn lại VÀ là Router ──► wsn_relay_on_rx(rx)

measure_send(parent, seq, ts, alarm)
  st = wsn_sensor_read(&s) ; ◆ st == OK ──► wsn_alarm_update(temp)
  wsn_pkt_make(id, seq, ts, 0, st, temp, alarm)
  xóa hàng đợi ACK ; t0 = esp_timer_get_time()
  wsn_zb_send(parent, DATA) ──► log SEND
  wait_ack_print_rtt(seq, t0)
     ↺ đến khi quá t0 + 2 s: lấy ACK trong hàng đợi ──◆ đúng seq ──► rtt = (t_nhận − t0) / 1000
     printf "RTT_CSV,<tên>,<seq>,<rtt_ms hoặc -1>"
```

#### 3.6.8 `firmware/gateway_coordinator/main/main.c`: gateway

```text
app_main()
  tạo mutex in JSON ──◆ lỗi ──► abort()
  s_last_seq[*] = -1 ; ghi thời điểm khởi động
  wsn_zb_start(COORDINATOR, on_rx) ──► tạo node_watchdog_task (ưu tiên 3)

on_rx(rx)                                   (callback từ wsn_zb)
  ◆ không phải DATA ──► bỏ
  ◆ node_id lạ HOẶC là GW ──► log, bỏ
  wsn_zb_post(src, ACK {node_id, seq}) ──◆ hàng đợi đầy ──► log ACK_DROP   (cả gói trùng)
  dup = (seq == seq trước của node) ; lưu seq
  [critical] became_online = (state ≠ ONLINE) ; state = ONLINE ; last_seen = now
  ◆ became_online ──► emit_node_status(online, "packet_received")
  giải mã flags: lỗi cảm biến? mã lỗi? relay_cnt?
  ◆ lỗi cảm biến ──► temp = null, log SENSOR_ERROR
  [mutex] printf JSON telemetry (kèm rssi, lqi của chặng cuối) ──► fflush

node_watchdog_task  ↺ mỗi 1 s, với từng node (bỏ GW):
  [critical]
  ◆ ONLINE VÀ (now − last_seen) ≥ 3 × period_s + 5 s ──► reason = "data_timeout"
  ◆ UNKNOWN VÀ (now − lúc khởi động) ≥ max(60 s, 3 × period_s + 5 s) ──► reason = "startup_no_data"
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
| Chu kỳ gửi | 5 s ban đầu; chọn 3–120 s | Dashboard; `WSN_CFG_DEFAULT_PERIOD_S` – `wsn_cfg.h` |
| Timeout offline / grace lúc khởi động | 3 × `period_s` + 5 s (20 s) / 60 s | `NODE_OFFLINE_TIMEOUT_MS(period_s)`, `NODE_STARTUP_GRACE_MS` – `gateway_coordinator/main/main.c` |
| Cảnh báo: số lần vượt liên tiếp / hysteresis | 2 lần / 1 °C | `WSN_ALARM_CONFIRM_COUNT` – `wsn_alarm.h`; `ALARM_HYST_C` – `node/main/main.c` |
| Ngưỡng nhiệt từng node | xem mục 2 | `wsn_topology.c` |
| vbat | 0 (chưa đo) | `VBAT_NOT_MEASURED` – `node/main/main.c` |
| Thời gian chờ APP_ACK | 2 s | `ACK_WAIT_MS` – `node/main/main.c` |
| Hàng đợi gửi chung / hàng đợi ACK ở node | 16 / 4 phần tử | `TX_QUEUE_LEN` – `wsn_zb.c`; `node/main/main.c` |
| Bộ nhớ chống trùng / cửa sổ chống trùng | 16 seq / 60 s | `wsn_relay.c` |
| Deep sleep (chỉ End Device) | tắt ban đầu; bật được khi chu kỳ ≥ 30 s | Dashboard; `WSN_CFG_SLEEP_MIN_S` – `wsn_cfg.h`; chờ vào mạng tối đa 15 s (`JOIN_WAIT_S` – `node/main/main.c`) |
| Cửa sổ permit-join | mở 180 s, mở lại mỗi 150 s | `wsn_zb.c` (chỉ Coordinator/Router) |
| `max_children` (ZC/ZR) | 10 | `wsn_zb.c` |
| ED timeout / keep-alive | 64 phút / 3000 ms | `wsn_zb.c` |
| Vai trò Zigbee khi build | GW: `ZB_ZCZR`; Router: `role_router.defaults`; ED: `role_ed.defaults` | Nếu vai trò khai báo trong code không khớp với cấu hình build, `wsn_zb_start()` gọi `abort()`. |
| Target / Flash | esp32c6 / 2 MB | `sdkconfig.defaults` |
| Partition | `nvs`, `phy_init`, `factory`, `zb_storage` (16K), `zb_fct` (1K) | `partitions.csv` của từng project |
| Mục tiêu PDR theo hop | 1 hop: 95 %, 2–3 hop: 90 % | `PDR_TARGET` – `tieu_chi.py` |
| Mục tiêu RTT theo hop | 300/500/600 ms (chỉ áp dụng khi có dữ liệu RTT) | `RTT_TARGET` – `tieu_chi.py` |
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

Dashboard dùng môi trường riêng trong `server\.venv` (script `tools\run_dashboard.ps1` tìm Python ở đó):

```powershell
py -m venv server\.venv
server\.venv\Scripts\pip install -r server\requirements.txt
```

Chỉ khi cần dùng `wsn_node.py` dự phòng: `py -m pip install pyserial`.

---

## 6. Build và nạp

### 6.1 Gateway

```powershell
cd "D:\HUST\2026.1\Wireless Sensor\wsn_temperature_new\firmware\gateway_coordinator"
idf.py -p COM12 build flash monitor
```

Gateway sẵn sàng khi log có `Da tao mang thanh cong` hoặc `Khoi dong lai, da co mang`, kèm PAN ID và `Short Addr: 0x0000`. Nếu thấy `Failed to find zb_storage partition`, kiểm tra project có dùng đúng `partitions.csv` không. Nếu cần, xóa `sdkconfig` và `build/` rồi build lại.

Nhấn **Ctrl+]** để thoát monitor. Firmware vẫn tiếp tục chạy trên board.

### 6.2 Node: `tools/build_node.ps1`

Chạy từ thư mục gốc của repo, trong ESP-IDF PowerShell:

```powershell
cd "D:\HUST\2026.1\Wireless Sensor\wsn_temperature_new"

.\tools\build_node.ps1 -Node n1                 # chỉ build
.\tools\build_node.ps1 -Node n  -Port COM7      # build + flash + monitor
.\tools\build_node.ps1 -Node n1 -Port COM10
.\tools\build_node.ps1 -Node n1_1 -Port COMx      # cổng của N1.1
.\tools\build_node.ps1 n2 COMx                  # cũng chấp nhận tham số theo vị trí
```

`-Node` nhận một trong các giá trị `n | n1 | n2 | n1_1 | n2_1` và là tham số bắt buộc. `-Port` là tham số tùy chọn.

Script lần lượt làm các việc sau:

1. Chọn vai trò: `n1_1` và `n2_1` là `ed`, các node còn lại là `router`.
2. Build trong `firmware/node/build/<node>/` với `SDKCONFIG=build/<node>/sdkconfig` và
   `SDKCONFIG_DEFAULTS="sdkconfig.defaults;cfg/role_<role>.defaults;cfg/<node>.defaults"`.
3. **Xóa `build/<node>/sdkconfig` trước mỗi lần build**, để thay đổi trong các file `.defaults` luôn được áp dụng. Vì vậy mọi chỉnh sửa qua `menuconfig` sẽ mất ở lần build sau. Muốn giữ cấu hình thì sửa trong `.defaults`.
4. Nếu có `-Port`, chạy tiếp `idf.py ... -p <Port> flash monitor`.

Muốn đổi chân GPIO cho một node, thêm `CONFIG_WSN_DHT_GPIO=<n>` vào `cfg/<node>.defaults`. Muốn đổi cho tất cả node thì thêm vào `firmware/node/sdkconfig.defaults`.

Muốn đổi **chu kỳ gửi** hoặc **chế độ ngủ**, chọn trên dashboard rồi bấm **Áp dụng** (mục 6.5), không phải nạp lại. Chu kỳ phải lớn hơn thời gian một vòng: đọc DHT11 (tới ~3,4 s khi lỗi) + chờ ACK (tới 2 s).

### 6.3 Log cần để ý trên node

| Log | Ý nghĩa |
|---|---|
| `Nut <tên> (id=..), cha <tên> = 0x....` | Cấu hình node đã được nạp đúng. |
| `chua dien dia chi cua ... vao CONFIG_WSN_PARENT_ADDR` | Địa chỉ cha bằng `0x0000` trong khi cha không phải GW. Node dừng, không chạy tiếp. |
| `Sai cau hinh build: vai tro nut ...` | Vai trò trong code không khớp với cấu hình build `ZB_ZED`/`ZB_ZCZR`. Node gọi `abort()`. |
| `Thiet bi moi, tim mang Zigbee tren kenh 25...` / `Chua thay mang, quet lai sau 2 s...` | Node đang quét tìm mạng. |
| `Da gia nhap mang. PAN ID ..., Short Addr ...` / `Khoi dong lai, da co mang` | Node đã vào mạng. Ghi lại short address để điền cho các node con. |
| `SEND N1 -> N | seq=.., temp=.., flags=0x.., tsn=..` | Node đã gửi packet. |
| `RTT_CSV,N1,<seq>,<rtt_ms>` | RTT của packet vừa gửi (ms); `-1` nếu 2 s không có APP_ACK. Dòng in bằng `printf`, không có tiền tố log. |
| `RX ... rssi=.., lqi=..` / `FORWARD` / `DUP` / `REJECT` / `DROP` (tag `WSN_RELAY`) | Hoạt động relay DATA của Router, kèm RSSI/LQI của chặng vừa nhận. |
| `ROUTE \| N1.1 = 0x....` | Router vừa học (hoặc đổi) địa chỉ của node con, dùng để chuyển APP_ACK xuống. |
| `ACK_DROP` (tag `WSN_RELAY` hoặc `GW_COORD`) | Không chuyển được APP_ACK: chưa biết địa chỉ con hoặc hàng đợi gửi đầy. |
| `TX_DROP \| cmd=..` (tag `WSN_ZB`) | Bản tin trong hàng đợi gửi bị bỏ vì node chưa ở trong mạng. |
| `CAU HINH MOI \| chu ky .. s, deep sleep: ..` | Node vừa nhận chu kỳ hoặc chế độ ngủ mới từ gateway. |
| `Deep sleep .. ms (thuc .. ms), seq ke tiep=..` | End Device bật deep sleep sắp ngủ. |
| `[SENSOR] ...`, `DHT11 KHONG PHAN HOI`, `Sai checksum` | Lỗi cảm biến. |

### 6.4 Thứ tự khởi động mạng

1. Bật gateway và chờ log tạo hoặc khôi phục mạng.
2. Bật N, chờ `Da gia nhap mang` rồi đến `SEND N -> GW`. Ghi lại short address của N.
3. Điền short address của N vào `n1.defaults` và `n2.defaults` nếu đã thay đổi. Sau đó nạp và bật N1, N2.
4. Điền short address của N1 vào `n1_1.defaults` và của N2 vào `n2_1.defaults`. Sau đó nạp và bật N1.1, N2.1.
5. Kiểm tra gateway in JSON `telemetry` cho tất cả node. PDR chỉ cần cổng gateway; muốn có RTT thì cắm thêm cổng của node.

Thông tin mạng được lưu trong flash (`zb_storage`). Nếu xóa flash hoặc factory reset gateway, phải lặp lại từ bước 2.

### 6.5 Chu kỳ gửi và deep sleep (chọn trên dashboard)

Đường đi của một lần đổi cấu hình:

1. Dashboard gửi `CFG <chu kỳ> <0|1>` xuống cổng USB của gateway (`CFG?` để hỏi cấu hình hiện tại).
2. Gateway kiểm tra (3–120 s, chế độ ngủ cần từ 30 s), lưu NVS, in lại `{"type":"config","period_s":30,"sleep":true,"pending":[5,6]}`. `pending` là các node chưa chạy chu kỳ mới. Lệnh sai thì in `{"type":"config_error"}`.
3. Mọi APP_ACK sau đó mang theo cấu hình. Node thấy khác thì dùng ngay, lưu NVS và in `CAU HINH MOI | ...`. Node đang ngủ cũng nhận được, vì nó luôn thức chờ ACK của gói vừa gửi.
4. Gateway bỏ node khỏi `pending` khi hai gói liên tiếp của node cách nhau đúng chu kỳ mới (theo `ts`).

Mất ACK thì node nhận ở gói kế tiếp. Khi đổi từ chu kỳ dài sang ngắn, node phải hết chu kỳ cũ mới biết. Chỉ N1.1 và N2.1 ngủ; Router và gateway không bao giờ ngủ. Khi chế độ ngủ bật, mỗi chu kỳ:

1. Thức dậy (timer). Nếu là khởi động nguội (cắm điện, reset) thì xóa trạng thái RTC và chờ 2 s cho DHT11.
2. Chờ vào lại mạng, tối đa 15 s (`JOIN_WAIT_S`). Quá hạn thì bỏ lần đo này.
3. `measure_send()`: đo, gửi DATA, chờ APP_ACK tối đa 2 s, in `RTT_CSV`.
4. Ngủ phần còn lại của chu kỳ: `period_s − thời gian đã thức` (ít nhất 1 s).

Mọi node: khi một lần đo vừa vượt ngưỡng mà chưa ALARM, lần đo kế tiếp diễn ra sau 5 s (`WSN_ALARM_RECHECK_S`, nếu chu kỳ dài hơn 5 s) thay vì chờ hết chu kỳ, nên ở chu kỳ 30 s ALARM bật trong khoảng 35 s kể từ lúc nhiệt độ vượt ngưỡng.

`seq`, `ts` (cộng dồn thời gian thức + ngủ) và trạng thái ALARM (kể cả số lần vượt ngưỡng liên tiếp) được giữ trong RTC memory (`RTC_DATA_ATTR rtc_state_t s_rtc`), nên logger không coi mỗi lần thức là node reset.

### 6.6 Lấy log RTT

RTT chỉ được in ở node nguồn, mỗi packet một dòng. Cách dễ nhất là chọn cổng của node trên dashboard (mục 7): RTT được ghi thẳng vào `rtt.csv`, `telemetry.csv` và `summary.csv`. Cách thủ công bằng idf monitor ở dưới vẫn dùng được.

```text
RTT_CSV,N1.1,42,87
RTT_CSV,N1.1,43,-1
```

Các cột: tên node, `seq`, RTT (ms) đo bằng `esp_timer` từ lúc gửi DATA tới lúc nhận APP_ACK đúng `seq`; `-1` là quá 2 s không có ACK.

Cách lấy file CSV:

1. Mở monitor của node (ví dụ `idf.py -B build/n1_1 -p COMx monitor` trong `firmware/node`).
2. Nhấn **Ctrl+T rồi Ctrl+L** để monitor bắt đầu ghi toàn bộ log ra file (monitor in tên file). Nhấn lại để dừng ghi.
3. Lọc các dòng RTT trong PowerShell:

```powershell
Select-String -Path <file_log> -Pattern '^RTT_CSV,' | ForEach-Object { $_.Line } | Set-Content rtt_n1_1.csv
```

---

## 7. Đo và lưu kết quả bằng dashboard

### 7.1 Khởi động

**Đóng mọi idf monitor (Ctrl+]) trước**, vì mỗi cổng COM chỉ một chương trình mở được. Chạy từ thư mục gốc của repo:

```powershell
.\tools\run_dashboard.ps1                                              # chọn cổng trên web
.\tools\run_dashboard.ps1 -Port COM12 -NodePorts "N=COM7,N1=COM10"     # nối luôn khi mở
.\tools\run_dashboard.ps1 -Simulate                                    # dữ liệu giả lập, không cần mạch
```

Mở `http://127.0.0.1:8000`. Nhấn **Ctrl+C** trong cửa sổ PowerShell để tắt.

### 7.2 Chọn cổng COM

Khung **Cổng COM** có một dòng cho gateway và một dòng cho mỗi node. Node nào không cắm thì để trống, rồi bấm **Kết nối**. Lựa chọn được nhớ trong `server/data/ports.json`; lần sau mở web chỉ cần bấm **Kết nối**.

- Mỗi cổng một luồng đọc, mở với DTR/RTS = False nên không reset board. Mất cổng nào thì cổng đó tự thử lại mỗi 2 s, các cổng khác vẫn đọc bình thường.
- Đổi hoặc thêm một cổng rồi bấm **Kết nối** giữa lúc đo không làm ngắt các cổng còn lại.
- Cổng gateway cho telemetry, PDR và online/offline. Cổng node cho RTT (`RTT_CSV`) và log relay.

### 7.3 Một lần đo

1. Chọn bài test, nhập kịch bản, khoảng cách (có thể bỏ trống), tích các node cần thống kê (không tích node nào = mọi node có dữ liệu).
2. Bấm **Bắt đầu đo**. Bộ đếm về 0 và thư mục của lần đo được tạo ngay.
3. Theo dõi số gói đã nhận của từng node. Đủ 100 gói thì web báo, nhưng **không tự dừng**.
4. Bấm **Kết thúc đo**. Dashboard ghép RTT vào `telemetry.csv`, tạo `summary.csv` và nối thêm vào `wsn_logs/tong_hop.csv`. Không cần bấm tải. Web hiện kết quả, đường dẫn thư mục và nút **Mở thư mục** (chỉ dùng được khi mở web tại `http://127.0.0.1` trên chính máy chạy server).

Để đo PDR từ `seq = 0`, bấm **Bắt đầu đo** trước rồi mới reset các node cần đo.

Ngoài lúc đo, dữ liệu vẫn vào SQLite để xem lịch sử nhưng không tạo thư mục.

Nếu file đang mở trong Excel lúc kết thúc, web báo tên file và hiện nút **Ghi lại**: đóng file rồi bấm nút đó.

### 7.4 File kết quả

`wsn_logs/<test>/<test>_<kịch bản>_<khoảng cách>m_<YYYYmmdd_HHMMSS>/`, ví dụ `wsn_logs/T3/T3_2hop_5m_20261230_150000/`:

| File | Nội dung |
|---|---|
| `telemetry.csv` | Telemetry của mọi node, thêm `test`, `scenario`, `distance_m`, `rtt_ms`, `ack_lost`. Hai cột RTT được điền khi kết thúc đo. |
| `rtt.csv` | Mọi mẫu RTT đọc được, kể cả `-1` và mẫu không có telemetry tương ứng (gói mất trên đường lên). |
| `node_status.csv` | Giờ offline/online của từng node do gateway báo, dùng cho T6. |
| `summary.csv` | Mỗi node một dòng, cùng các cột như `wsn_node.py`, thêm `ti_le_ack_mat_pct`. |
| `log_<tên>.txt` | Nguyên văn từng cổng (`log_GW.txt`, `log_N1_1.txt`, ...), đầu dòng là giờ máy tính tới mili giây. Dòng `###` đánh dấu bắt đầu/kết thúc đo và lúc nối/mất cổng. |
| `session.json` | Thông tin và trạng thái của phiên. **Không xóa hay sửa**: dashboard dựa vào file này để liệt kê phiên và hoàn tất phiên dở dang. |

`wsn_logs/tong_hop.csv` gom `summary.csv` của mọi phiên. File cũ khác bộ cột được đổi tên thành `tong_hop_cu_<thời gian>.csv`.

Khung **Các phiên đã đo** ở cuối trang liệt kê mọi phiên có trong `wsn_logs/`, kể cả sau khi khởi động lại server, và cho tải từng file. Các thư mục do `wsn_node.py` tạo không hiện ở đây.

**Tắt server khi đang đo**: Ctrl+C thì phiên tự kết thúc và lưu đủ file. Nếu mất điện, bị kill hoặc đóng thẳng cửa sổ, log và CSV vẫn còn tới khoảng một giây cuối; lần mở server sau sẽ tự ghép RTT, tạo `summary.csv` còn thiếu và ghi chú "server tat dot ngot khi dang do".

### 7.5 Cách tính

- PDR tính theo dải `seq`, giống `wsn_node.py` (mục 7.6, không cắt cửa sổ `--expected`).
- RTT ghép với telemetry theo (phiên, node, `seq`), lấy cặp gần nhau nhất trong 10 s. RTT đến trước hay sau telemetry đều được.
- `rtt_ms = -1` là mất ACK: chỉ đếm vào `so_ack_mat`, không tính vào trung bình. `ti_le_ack_mat_pct = so_ack_mat / tổng số mẫu RTT`.
- `rssi_tb_dbm`, `lqi_tb` chỉ có cho N, vì gateway đo ở chặng cuối N→GW.
- Dữ liệu giả lập có ghi chú "DU LIEU GIA LAP" trong `summary.csv`.

Kết luận (`ket_qua`) trên web, trong `summary.csv` và `tong_hop.csv` đều lấy từ `ket_luan()` trong `tieu_chi.py`, dùng chung với `wsn_node.py`. Bảng giá trị: xem cuối mục 7.6.

Kiểm tra phần mềm bằng dữ liệu giả, không cần mạch (khoảng 30 s):

```powershell
server\.venv\Scripts\python -m unittest server.tests.test_fake_data
```

### 7.6 Dự phòng: `wsn_node.py`

Chỉ dùng khi dashboard không chạy được. Hai chương trình không chạy cùng lúc vì mỗi cổng COM chỉ một chương trình mở được. Bộ cột `tong_hop.csv` của hai bên khác nhau (dashboard có thêm `ti_le_ack_mat_pct`), nên khi đổi qua lại, bên chạy sau đổi tên file cũ thành `tong_hop_cu_<thời gian>.csv` rồi tạo file mới.

**Đóng mọi idf monitor (Ctrl+]) trước khi chạy**, vì mỗi cổng COM chỉ một chương trình được mở tại một thời điểm. Chạy từ thư mục gốc của repo:

```powershell
py wsn_node.py --port COM12
py wsn_node.py --port COM12 --test T3 --scenario xuyen_tuong --distance 5 --nodes 3,1,5 --expected 100
py wsn_node.py --port COM12 --test T3 --scenario 2hop --nodes 1 --node-ports "N=COM7,N1=COM10"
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
| `--node-ports` | Cổng của các node, dạng `TEN=COMx` cách nhau dấu phẩy, ví dụ `"N=COM7,N1=COM10,N1.1=COM11"`. Mỗi cổng một luồng đọc riêng (không reset board, mất cổng thì tự nối lại). Dùng để lấy `RTT_CSV` và log relay. Bỏ trống thì chỉ đọc gateway như cũ | không có |

Logger **không tự dừng** khi đã đủ số packet. Nhấn **Ctrl+C** để kết thúc; logger sẽ đóng file và ghi báo cáo. Nếu mất kết nối COM (gateway hoặc node), logger thử kết nối lại mỗi 2 s; mất cổng node không làm dừng việc đọc gateway.

Để đo PDR từ `seq = 0`, hãy chạy logger trước rồi mới reset các node cần đo.

#### File đầu ra

Mỗi lần chạy tạo một thư mục `wsn_logs/<test>_<scenario>_<distance>m_<YYYYmmdd_HHMMSS>/`, ví dụ `T3_xuyen_tuong_5m_20261216_150000/`. Thư mục gồm:

| File | Nội dung |
|---|---|
| `config.json` | Tham số của lần chạy (`vars(args)`). |
| `all_nodes.csv` | Telemetry của mọi node, UTF-8 BOM, flush sau mỗi dòng. |
| `node_<id>_<name>.csv` | Telemetry riêng của từng node, ví dụ `node_5_N1_1.csv`. Cột `rtt_ms` ở đây luôn trống (gateway không gửi RTT); RTT nằm trong `rtt.csv`. |
| `wsn_data.db` | SQLite (WAL) gồm bảng `telemetry` và `node_status`. |
| `log_<tên>.txt` | Mọi dòng đọc được từ từng cổng, kể cả gateway (`log_GW.txt`), đầu dòng là giờ máy tính tới mili giây. Dòng `###` đánh dấu lúc nối/mất cổng. |
| `rtt.csv` | Chỉ có khi dùng `--node-ports`: `pc_time, scenario, node, seq, rtt_ms` tách từ các dòng `RTT_CSV`. |
| `summary.csv` | Tổng kết theo node: số packet phát/nhận/mất/trùng, số packet mất liên tiếp lớn nhất, PDR, `rtt_tb_ms`, `rtt_max_ms`, `so_ack_mat`, RSSI/LQI, số lần offline, thời gian phát hiện mất node, `ket_qua`, `ghi_chu`. |

Ngoài ra, `wsn_logs/tong_hop.csv` được nối thêm các dòng tổng kết của mọi lần đo. Nếu `tong_hop.csv` cũ có bộ cột khác (bản trước chưa có `so_ack_mat`), logger đổi tên nó thành `tong_hop_cu_<thời gian>.csv` rồi tạo file mới.

Quy ước RTT và RSSI trong `summary.csv`:

- `rtt_tb_ms`, `rtt_max_ms` chỉ tính từ các RTT hợp lệ. Mỗi dòng `RTT_CSV,...,-1` chỉ được đếm vào `so_ack_mat`.
- Không có dòng RTT nào (không dùng `--node-ports`, hoặc không mở cổng của node đó) thì `ghi_chu` có "chua do RTT".
- `rssi_tb_dbm`, `lqi_tb` chỉ điền cho node 1 hop (N). RSSI/LQI trong JSON là của **chặng cuối N→GW**, vì gói của mọi node đều vào gateway qua N; với các node khác hai cột này để trống. Muốn đo link N1→N hay N1.1→N1, xem dòng `RX ... rssi=.., lqi=..` trong `log_<tên relay>.txt`.

#### Cách tính PDR (`NodeStats`, dashboard dùng cùng cách)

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
| `GHI SO LIEU` | T4, T5: chỉ so sánh giữa các kịch bản. |
| `XEM THOI GIAN` | T6: xem thời gian phát hiện (< 15 s) và phục hồi. |
| `XEM TIEU CHI RIENG` | T1, T7, T8: không xét theo PDR/RTT. |
| `CHUA DU MAU (x/100)` | T2, T3: dưới 100 packet nguồn. |
| `DAT PDR, CHUA DU MAU RTT (x/100)` | T2, T3: PDR đạt nhưng dưới 100 mẫu RTT hợp lệ. |
| `THIEU SO HOP` | Không biết node có bao nhiêu hop. |
| `DAT` / `KHONG DAT` | T2, T3: PDR và `rtt_tb_ms` cùng đạt chỉ tiêu theo số hop trong `tieu_chi.py`. −1 không tính vào trung bình. |

Nếu `0 < tx < 100`, cột `ghi_chu` có thêm "mau duoi 100 goi".

---

## 8. Thay đổi cấu hình thường gặp

| Muốn thay đổi | Sửa ở đâu |
|---|---|
| Cây mạng, ID, vai trò, ngưỡng nhiệt | `wsn_topology.c` (bảng `s_topo`) và `wsn_topology.h`. Đồng bộ thêm `NODES`/`TOPO_HOP` trong `wsn_node.py`, `TOPOLOGY_LIST` trong `server/topology.py` (dashboard), danh sách `ValidateSet` cùng quy tắc chọn vai trò trong `build_node.ps1`, và các file `cfg/*.defaults`. |
| Kênh, cluster, định dạng packet, flags | `wsn_protocol.h` (phải build lại **cả** gateway và mọi node). |
| Chu kỳ gửi, chế độ ngủ | Chọn trên dashboard (mục 6.5). Giới hạn và giá trị ban đầu ở `wsn_cfg.h`; đổi giới hạn thì sửa cả `server/app.py`. |
| Thời gian chờ APP_ACK | `ACK_WAIT_MS` – `node/main/main.c`. |
| Chân DHT11 | `CONFIG_WSN_DHT_GPIO`. |
| Địa chỉ cha | `firmware/node/cfg/<node>.defaults`. |
| Timeout offline | Công thức `NODE_OFFLINE_TIMEOUT_MS(period_s)` và `NODE_STARTUP_GRACE_MS` – `gateway_coordinator/main/main.c`. |
| Mục tiêu PDR/RTT | `PDR_TARGET`, `RTT_TARGET` – `tieu_chi.py`. |

---

## 9. Khắc phục sự cố

| Hiện tượng | Kiểm tra |
|---|---|
| `Could not open COMx` / `PermissionError` khi mở cổng | Cáp USB phải là loại có truyền dữ liệu; kiểm tra số COM trong Device Manager; đóng idf monitor, dashboard hoặc logger khác đang giữ cổng. |
| Node báo `Chua thay mang` liên tục | Gateway hoặc node cha phải được bật trước. Kênh phải là 25. Vai trò build phải đúng (Router dùng ZCZR, ED dùng ZED). |
| Node con không xuất hiện ở gateway | Node cha phải đang chạy và có log `FORWARD`. `CONFIG_WSN_PARENT_ADDR` phải đúng short address hiện tại của cha. Thử thêm log `REJECT`/`DROP` trên cha. |
| N2.1 không làm gì sau khi boot | `CONFIG_WSN_PARENT_ADDR` vẫn là `0x0000` (xem mục 2). |
| Gateway báo `NODE_OFFLINE` | Gateway không nhận packet trong 3 × `period_s` + 5 s (20 s). Kiểm tra nguồn, vùng phủ sóng, relay của node cha, và dòng trạng thái chu kỳ trên dashboard. |
| Bấm **Áp dụng** thì báo *Gateway không trả lời* | Gateway còn firmware cũ, hoặc chọn nhầm cổng COM. |
| Node không nhận được ACK nào sau khi nạp | Còn board chạy bản cũ (ACK 3 byte). Nạp lại cả 6 board. |
| `RTT_CSV,...,-1` liên tục | APP_ACK không về tới node. Xem log `ACK_DROP`/`ROUTE` ở các Router trên đường đi và `TX_DROP` ở gateway. |
| `sensor_error` = `NO_RESPONSE` / `BUS_LOW` / `TIMING` / `CHECKSUM` | Kiểm tra 3,3 V, GND, GPIO 4, pull-up ngoài và độ dài dây. Packet vẫn được gửi nhưng `temp` là `null`. |
| `Brownout detector was triggered` | Đổi nguồn hoặc cáp, đo điện áp 3V3 lúc radio đang phát. |
| Web báo "Chưa lưu xong" / "Không ghi được ..." | File đang mở trong Excel. Đóng file rồi bấm **Ghi lại**; số liệu không mất. |
| Web báo "Đã có một dashboard khác đang dùng wsn_logs" | Còn một cửa sổ dashboard khác đang chạy. Tắt bớt một cái rồi khởi động lại. |
| Cổng báo "Sai cổng?" | Chọn nhầm cổng: dòng `RTT_CSV` đọc được mang tên node khác. Đổi lại lựa chọn rồi bấm **Kết nối**. |
| `Chua cai pyserial` | `py -m pip install pyserial`. |

---

## 10. Cách đo từng bài kiểm thử T1–T8

Chỉ cần dashboard (mục 7). Quy tắc chung:

- Mở dashboard, chọn cổng, bấm **Kết nối**, rồi với mỗi kịch bản: điền form → **Bắt đầu đo** → **Kết thúc đo**.
- Cổng COM theo mục 2 (GW COM12, N COM7, N1 COM10, N2 COM8, N1.1 COM11, N2.1 COM5). Kiểm tra lại trong Device Manager trước mỗi buổi đo.
- Tích node chỉ để chọn node **thống kê**. Node không tích vẫn phát sóng; muốn bỏ hẳn node nào thì phải tắt nguồn node đó.
- 100 gói với chu kỳ 5 s mất khoảng 8,5 phút.

| Bài | Kịch bản (ví dụ) | Khoảng cách | Node thống kê | Cổng cần cắm |
|---|---|---|---|---|
| T1 | `phong_tham_chieu` | — | N | GW |
| T2 | `1hop` | 3 | N | GW, N |
| T3 | `3hop` | — | N1, N2, N1.1, N2.1 | GW và cả 5 node |
| T4 | `tai_1` … `tai_5` | — | N, rồi thêm lần lượt N1, N2, N1.1, N2.1 | GW và các node thống kê |
| T5 | `thang`, `xuyen_tuong` | 2, 5 | N | GW, N |
| T6 | `tat_N1` | — | N1, N1.1 | GW, N1.1 |
| T7 | `chu_ky_30s` | — | N1.1 | GW, N1.1 |
| T8 | `tich_hop` | — | (bỏ trống) | GW, tùy chọn các node |

### T1 – Đo nhiệt độ

Đặt DHT11 của node cạnh nhiệt kế tham chiếu, chờ ổn định vài phút, rồi ghi khoảng 30 mẫu. Lấy cột `temp` trong `telemetry.csv`, ghi số đọc của nhiệt kế tham chiếu vào cột bên cạnh (Excel). Sai số = `temp − T_ref`, độ lặp lại = độ lệch chuẩn của `temp`. Lặp lại ở 2–3 mức nhiệt nếu có. DHT11 có độ phân giải 1 °C, sai số danh định ±2 °C.

### T2 – Truyền 1-hop (N → GW)

Chờ đủ 100 gói. Xem trong `summary.csv`: `so_goi_phat`, `so_goi_nhan`, `pdr_pct`, `rtt_tb_ms`, `rtt_max_ms`, `so_ack_mat`, `ti_le_ack_mat_pct`, `rssi_tb_dbm`, `lqi_tb`. RTT từng gói nằm trong `rtt.csv` và cột `rtt_ms` của `telemetry.csv`.

### T3 – Truyền 2-hop và 3-hop

Bằng chứng tuyến đi qua relay, cùng một `seq` (ví dụ 2-hop N1 → N → GW):

- `log_N1.txt` (nguồn): `SEND N1 -> N | seq=..`, `ACK N1 | seq=..`, `RTT_CSV,N1,..`.
- `log_N.txt` (relay): `RX N1 | seq=.., rssi=.., lqi=..`, `FORWARD 0x0000 | node=N1, seq=.., relay_cnt=1`, `ACK_FWD`.
- `log_GW.txt` (gateway): JSON có `"name":"N1"`, `"hop":2`, `"relay_cnt":1`.

Tuyến 3-hop (N1.1 → N1 → N → GW) tương tự, có thêm một chặng: `log_N1.txt` ghi `relay_cnt=1`, `log_N.txt` ghi `relay_cnt=2`, gateway có `"hop":3`. Nhánh N2.1 → N2 → N → GW làm giống vậy.

### T4 – Tải đa nút

Đo 5 kịch bản (T = 5 s): `tai_1` (chỉ N), `tai_2` (N + N1), `tai_3` (N + N1 + N2), `tai_4` (thêm N1.1), `tai_5` (thêm N2.1). Trước mỗi kịch bản chỉ cấp nguồn cho gateway và các node trong kịch bản đó. N là relay của mọi node nên luôn phải bật, và N cũng tự gửi số đo. So sánh `pdr_pct`, `rtt_tb_ms`, `so_ack_mat` của các dòng `tai_1` đến `tai_5` trong `tong_hop.csv`.

### T5 – Vị trí, vật cản

Mỗi vị trí hoặc vật cản là một phiên đo riêng; giữ nguyên các node khác. `rssi_tb_dbm`, `lqi_tb` chỉ có cho N (chặng N→GW). Muốn đo link N1→N hay N1.1→N1, dời node con, chọn cổng của node cha và lọc RSSI/LQI trong log của node cha:

```powershell
Select-String -Path wsn_logs\T5\<thu_muc>\log_N1.txt -Pattern 'RX N1.1'
```

### T6 – Lỗi và khôi phục (tắt relay)

Ví dụ tắt relay N1 (node con N1.1 mất đường lên):

0. Trên dashboard chọn T6 (chu kỳ 3 s, tắt ngủ), bấm **Áp dụng**, chờ mọi node xác nhận.
1. Bắt đầu đo, chạy ổn định ít nhất 2 phút.
2. Rút nguồn N1, ghi lại giờ. Trong vòng 15 s (3 × chu kỳ + 5 s = 14 s) dashboard báo N1 OFFLINE, sau đó tới N1.1. Với chu kỳ 5 s thì mất khoảng 20 s, không đạt mục tiêu.
3. Cắm lại N1, ghi lại giờ, chờ `ONLINE` của cả N1 và N1.1, rồi kết thúc đo.

Kết quả: `so_lan_offline`, `phat_hien_mat_s` (tuổi gói cuối lúc gateway báo, khoảng 14–14,5 s; mục tiêu < 15 s), `thoi_gian_offline_s` trong `summary.csv`. Thời gian phục hồi = giờ dòng `online` trong `node_status.csv` trừ giờ cắm lại N1. Đường đi cố định nên N1.1 không tự chuyển sang cha khác. Vài ACK đầu sau khi relay khởi động lại có thể bị `-1` hoặc đến muộn (xem `tom_tat_thay_doi.md`).

### T7 – Năng lượng

Đo dòng bằng đồng hồ, điện trở shunt hoặc INA219 nối vào nguồn của board (không cấp qua USB khi đo). Thời gian thức mỗi chu kỳ lấy từ dòng `Deep sleep .. ms (thuc .. ms)` trong `log_N1_1.txt` (mục 6.5).

Dòng trung bình `I_tb = (I_thuc · t_thuc + I_ngu · t_ngu) / T`, tuổi thọ ≈ dung lượng pin (mAh) / `I_tb`. So sánh 2 chu kỳ 30 s và 120 s bằng cách đổi chu kỳ trên dashboard (chế độ ngủ bật). Đo dòng ở N1.1.

### T8 – Tích hợp và dashboard

Trên dashboard chọn T8 (chu kỳ 30 s, bật ngủ cho N1.1, N2.1), bấm **Áp dụng**, chờ mọi node xác nhận rồi chạy ít nhất 30 phút.

Cần kiểm tra:

- Thẻ node: nhiệt độ, ONLINE/OFFLINE, CẢNH BÁO, RTT mới nhất / trung bình / tỷ lệ mất ACK, `RSSI/LQI chặng cuối N→GW`.
- Rút cáp gateway: mọi node mờ đi và hiện "MẤT KẾT NỐI". Cắm lại: node chỉ ONLINE khi có gói mới.
- Sơ đồ cây: gói của N1.1/N2.1 chạy qua N1/N2 rồi N (2-hop trở lên).
- Biểu đồ lịch sử: bấm tên một node để thấy dải ngưỡng của node đó.
- Ngưỡng: làm nóng DHT11 của N2.1 quá 45 °C và N2 quá 35 °C, làm mát N1.1 dưới 18 °C. Dashboard chỉ báo CẢNH BÁO khi firmware đặt bit ALARM, tức sau 2 lần đo liên tiếp vượt ngưỡng; tắt khi về trong `[low+1, high−1]`.
- Export: nút **Telemetry CSV** (toàn bộ lịch sử trong SQLite, có `rssi`, `lqi`, `rtt_ms`) và **Summary CSV** (thống kê đang hiện trên web).

Dữ liệu dashboard lưu ở `server/data/wsn_dashboard.db`. Token Blynk (nếu dùng) nằm trong `server/data/blynk_config.json`; cả thư mục này bị `.gitignore`.
