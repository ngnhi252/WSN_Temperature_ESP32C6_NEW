# Nhật ký thay đổi: nhánh `ban-gon` so với bản gốc `45c69d6`

Nhánh `ban-gon` được làm lại từ bản gốc `45c69d6` qua 4 bước, mỗi bước một commit:

| Commit | Bước | Nội dung |
|---|---|---|
| `d46aa97` | 1 | Chu kỳ `period_s` trong bảng topology, offline theo từng node, `vTaskDelayUntil`, ngưỡng N1/N1.1 18–30 °C, ALARM sau 2 lần vượt liên tiếp, `vbat = 0` |
| `8c4293f` | 2 | APP_ACK từ GW về node nguồn qua relay, hàng đợi gửi chung trong `wsn_zb`, ED nhận được ACK, node in `RTT_CSV` |
| `34115f6` | 3 | RSSI/LQI chặng cuối trong JSON của GW, relay in RSSI/LQI ở log RX |
| `45d05f0` | 4 | Deep sleep cho End Device (`CONFIG_WSN_DEEP_SLEEP`, mặc định tắt) |

Bản đầy đủ trước đó (`a9fe021`) được giữ nguyên ở nhánh `ban-day-du`. Bản gọn **không** có HEARTBEAT, DIAG, `relay_status`, mức WARN hay component `wsn_battery`.

---

## 1. Sơ đồ luồng dữ liệu: cũ và mới

```text
          BẢN GỐC 45c69d6                     │            BẢN GỌN ban-gon
                                              │
  N1.1 ── DATA 12 B ──► N1                    │  N1.1 ── DATA 12 B ──► N1
                        │ hàng đợi relay       │    ▲                   │ học địa chỉ N1.1
                        │ + forward_task       │    │ APP_ACK 3 B       │ hàng đợi gửi chung (wsn_zb)
                        ▼                      │    │                   ▼
                        N  ── DATA ──► GW      │    N1 ◄── APP_ACK ──── N  ── DATA ──► GW
                                       │       │                        ▲                │
                                       ▼       │                        └── APP_ACK ─────┤
                                  JSON UART    │                                         ▼
                                       │       │                                    JSON UART
                                       ▼       │                              (+ rssi, lqi)
                                  wsn_node.py  │                                         │
                                               │                                         ▼
  Không có gói nào đi xuống.                   │                                    wsn_node.py
  Node không biết gói có tới GW không.         │
                                               │  N1.1 đo RTT = t(nhận ACK) − t(gửi DATA)
                                               │  và in "RTT_CSV,N1.1,<seq>,<rtt_ms>"
                                               │  ra log của chính nó (không gửi lên GW).
```

Tóm tắt khác biệt:

- **Cũ:** dữ liệu chỉ đi **một chiều** từ node lên GW.
- **Mới:** dữ liệu vẫn đi lên như cũ, thêm một gói APP_ACK nhỏ đi **ngược xuống** theo đúng đường đó để node nguồn đo được RTT.

---

## 2. Bảng các gói tin

Cả hai gói đều là lệnh ZCL tùy biến trên cluster `0xFC01`, endpoint 1 → 1, profile HA, gửi unicast tới short address. Mã gói chính là `custom_cmd_id`.

| Gói | Mã (`custom_cmd_id`) | Kích thước | Cũ/Mới | Ai gửi | Gửi cho ai | Khi nào |
|---|---|---:|---|---|---|---|
| **DATA** (`wsn_pkt_t`) | `0x00` (`WSN_CMD_DATA`) | 12 byte | **Cũ**, giữ nguyên khung | Node nguồn; Router chuyển tiếp | Node cha; Router gửi tiếp lên cha của nó, tới GW | Mỗi `period_s` (5 s) một lần ở node nguồn; Router chuyển ngay khi nhận |
| **APP_ACK** (`wsn_ack_t`) | `0x01` (`WSN_CMD_ACK`) | 3 byte | **Mới** | GW; Router chuyển xuống | GW gửi về chặng vừa chuyển DATA tới (thường là N); Router gửi xuống con dẫn tới node nguồn | Mỗi lần GW nhận một DATA hợp lệ, **kể cả DATA trùng** |

Các trường của **DATA** (không đổi so với bản gốc, little-endian, `packed`):

| Byte | Trường | Kiểu | Ý nghĩa |
|---:|---|---|---|
| 0 | `node_id` | `uint8_t` | ID node nguồn |
| 1–2 | `seq` | `uint16_t` | Số thứ tự gói |
| 3–6 | `ts` | `uint32_t` | Thời gian chạy của node (ms). Khi bật deep sleep thì cộng dồn qua các lần ngủ |
| 7–8 | `temp_c_x100` | `int16_t` | Nhiệt độ × 100; = 0 khi lỗi cảm biến |
| 9–10 | `vbat_mv` | `uint16_t` | **Mới đổi ý nghĩa giá trị:** luôn là `0`, nghĩa là chưa đo (bản gốc gửi `3300` giả) |
| 11 | `flags` | `uint8_t` | Bit 0 lỗi cảm biến, bit 1 pin yếu (chưa dùng), bit 2 ALARM, bit 3–5 mã lỗi, bit 6–7 `relay_cnt` |

Các trường của **APP_ACK** (mới):

| Byte | Trường | Kiểu | Ý nghĩa |
|---:|---|---|---|
| 0 | `node_id` | `uint8_t` | Node nguồn của gói DATA được xác nhận |
| 1–2 | `seq` | `uint16_t` | `seq` của gói DATA được xác nhận |

APP_ACK chỉ dùng để **đo RTT**. Không có cơ chế gửi lại: mất DATA hay mất ACK thì node chỉ in `-1`.

---

## 3. Đường đi của một gói DATA từ N1.1 tới GW và APP_ACK quay về

Ví dụ: N1.1 gửi gói `seq = 42`. Địa chỉ trong ví dụ lấy theo `cfg/*.defaults` hiện tại: N = `0x923c`, N1 = `0x58c5`; địa chỉ của N1.1 là bất kỳ (ở đây gọi là `0xBEEF`).

### 3.1 DATA đi lên (3 chặng)

| Chặng | Ở đâu | Việc xảy ra | Hàm |
|---|---|---|---|
| 0 | N1.1 | Đọc DHT11, cập nhật cảnh báo, đóng gói 12 byte (`relay_cnt = 0`). Xóa hàng đợi ACK, ghi `t0 = esp_timer_get_time()`, gửi tới N1 (`0x58c5`) | `measure_send()` → `wsn_pkt_make()` → `wsn_zb_send(parent, WSN_CMD_DATA, …)` trong `firmware/node/main/main.c` |
| 1 | N1.1 → N1 | Stack của N1 nhận frame, kiểm tra cmd `0x00` và ≥ 12 byte, gắn RSSI/LQI | `handle_custom_cmd()` trong `components/wsn_zb/wsn_zb.c` |
| | N1 | `on_rx()` thấy không phải ACK của mình → chuyển cho relay. Relay kiểm tra N1.1 thuộc cây con, **ghi nhớ địa chỉ N1.1 = `0xBEEF`**, in `RX ... rssi, lqi`, chống trùng, `relay_cnt = 1`, xếp vào hàng đợi gửi chung | `on_rx()` (node `main.c`) → `wsn_relay_on_rx()` → `relay_data()` → `wsn_zb_post(N, WSN_CMD_DATA, …)` |
| | N1 | Task `wsn_zb_tx` lấy ra và gửi lên N (`0x923c`) | `tx_task()` → `wsn_zb_send()` |
| 2 | N1 → N | Giống chặng 1. N ghi nhớ **địa chỉ N1 = `0x58c5`** (vì `wsn_topo_next_hop_down(N, N1.1) = N1`), `relay_cnt = 2`, gửi lên GW (`0x0000`) | `relay_data()` → `wsn_zb_post(0x0000, …)` → `tx_task()` |
| 3 | N → GW | GW nhận, kiểm tra `node_id`. **Xếp APP_ACK `{5, 42}` gửi về `src_short = 0x923c` (N)**. Đánh dấu dup, cập nhật online, in JSON `telemetry` có `hop = 3`, `src_addr = 0x923C`, `rssi`, `lqi` của chặng N → GW | `on_rx()` trong `firmware/gateway_coordinator/main/main.c` |

### 3.2 APP_ACK quay về (3 chặng)

| Chặng | Ở đâu | Việc xảy ra | Hàm |
|---|---|---|---|
| 1 | GW → N | Task `wsn_zb_tx` của GW gửi ACK 3 byte tới N | `tx_task()` → `wsn_zb_send(0x923c, WSN_CMD_ACK, …)` |
| | N | `on_rx()`: ACK nhưng `node_id = 5` không phải N → chuyển cho relay. `wsn_topo_next_hop_down(N, N1.1) = N1`, địa chỉ đã học là `0x58c5` → xếp vào hàng đợi | `relay_ack()` → `wsn_zb_post(0x58c5, WSN_CMD_ACK, …)` |
| 2 | N → N1 | Giống trên: `next_hop_down(N1, N1.1) = N1.1`, địa chỉ đã học `0xBEEF` | `relay_ack()` → `wsn_zb_post(0xBEEF, …)` |
| 3 | N1 → N1.1 | N1.1 là End Device nhưng có server role của cluster và rx-on-when-idle, nên nhận ngay (không chờ poll). `on_rx()` thấy ACK của chính mình → đẩy `{seq 42, thời điểm nhận}` vào hàng đợi ACK | `on_rx()` (node `main.c`) |
| | N1.1 | `wait_ack_print_rtt()` đang chờ (tối đa 2 s) nhận được đúng `seq 42` → `rtt = (t_nhận − t0) / 1000` → in `RTT_CSV,N1.1,42,<rtt_ms>`. Quá 2 s thì in `-1`. ACK đến muộn của gói cũ bị bỏ | `wait_ack_print_rtt()` |

Nếu Router vừa khởi động lại và chưa thấy DATA nào của nhánh đó đi qua, nó chưa biết địa chỉ con → in `ACK_DROP ... khong biet duong xuong`. Từ gói DATA tiếp theo thì đường xuống đã có.

---

## 4. Thay đổi theo từng phần

### 4.1 Node (`firmware/node/`)

| File | Hàm / mục | Thay đổi | Bước |
|---|---|---|---|
| `main/main.c` | `app_main()` | Chu kỳ lấy từ `me->period_s`; `vTaskDelay` → `vTaskDelayUntil`. `VBAT_FIXED_MV 3300` → `VBAT_NOT_MEASURED 0`. Tạo hàng đợi ACK; luôn đăng ký `on_rx` của `main.c` (trước đây chỉ Router đăng ký `wsn_relay_on_rx`) | 1, 2 |
| `main/main.c` | `on_rx()` (mới) | ACK của chính mình → hàng đợi ACK; còn lại → `wsn_relay_on_rx()` nếu là Router | 2 |
| `main/main.c` | `wait_ack_print_rtt()` (mới) | Chờ ACK đúng `seq` tối đa 2 s (`ACK_WAIT_MS`), in `RTT_CSV` | 2 |
| `main/main.c` | `measure_send()` (mới) | Gom phần đo → đóng gói → gửi → chờ ACK để dùng chung cho chế độ thường và deep sleep | 4 |
| `main/main.c` | `deep_sleep_cycle()`, `rtc_state_t s_rtc` (mới, chỉ biên dịch khi `CONFIG_WSN_DEEP_SLEEP`) | Thức → chờ vào mạng ≤ 15 s → `measure_send()` → ngủ phần còn lại của chu kỳ. Giữ `seq`, `ts_offset_ms`, `wsn_alarm_t` trong RTC memory | 4 |
| `main/Kconfig.projbuild` | | Bỏ `WSN_PERIOD_S`. Thêm `WSN_DEEP_SLEEP` (`bool`, `depends on ZB_ZED`, `default n`) | 1, 4 |
| `cfg/role_ed.defaults` | | Thêm `# CONFIG_WSN_DEEP_SLEEP is not set` (tắt) | 4 |
| `main/CMakeLists.txt` | | Thêm `esp_hw_support` vào `REQUIRES` (cho `esp_sleep.h`) | 4 |

### 4.2 Component dùng chung (`components/`)

| File | Hàm / mục | Thay đổi | Bước |
|---|---|---|---|
| `wsn_topology/include/wsn_topology.h` | `wsn_node_info_t` | Thêm trường `period_s` | 1 |
| `wsn_topology/wsn_topology.c` | `s_topo[]` | Thêm cột `period_s = 5`; ngưỡng N1, N1.1 từ 2–8 °C thành **18–30 °C** | 1 |
| `wsn_alarm/include/wsn_alarm.h`, `wsn_alarm.c` | `wsn_alarm_t`, `wsn_alarm_update()` | Thêm `exceed_count`, `WSN_ALARM_CONFIRM_COUNT = 2`: chỉ bật ALARM sau 2 lần đo vượt ngưỡng liên tiếp. Cách tắt (hysteresis 1 °C) giữ nguyên. API vẫn trả `bool` | 1 |
| `wsn_protocol/include/wsn_protocol.h` | | Thêm `WSN_CMD_DATA`, `WSN_CMD_ACK`, struct `wsn_ack_t` 3 byte. Chú thích `vbat_mv`: 0 = chưa đo. `wsn_pkt_t` **không đổi** | 1, 2 |
| `wsn_zb/include/wsn_zb.h` | `wsn_zb_rx_t`, `wsn_zb_rx_cb_t` | Callback nhận một struct `{cmd, src_short, rssi, lqi, pkt/ack}` thay cho `(pkt, src_short)` | 2, 3 |
| `wsn_zb/wsn_zb.c` | `wsn_zb_send()` | Thêm tham số `cmd, data, len` để gửi được cả DATA và ACK | 2 |
| `wsn_zb/wsn_zb.c` | `wsn_zb_post()`, `tx_task()` (mới) | **Hàng đợi gửi chung** 16 phần tử + task `wsn_zb_tx`, để code chạy trong callback của stack không gọi hàm gửi trực tiếp | 2 |
| `wsn_zb/wsn_zb.c` | `handle_custom_cmd()` | Kiểm tra kích thước theo mã lệnh (DATA ≥ 12, ACK ≥ 3, mã khác bị REJECT); điền RSSI (`msg->info.header.rssi`) và LQI | 2, 3 |
| `wsn_zb/wsn_zb.c` | `aps_indication_cb()` (mới) | Ghi lại LQI của frame APS gần nhất trên cluster `0xFC01`, trả `false` để stack xử lý tiếp | 3 |
| `wsn_zb/wsn_zb.c` | `zb_task()` | Server role của cluster `0xFC01` cho **mọi** vai trò (trước đây ED không có). ED gọi `esp_zb_set_rx_on_when_idle(true)`. Đăng ký `aps_indication_cb` | 2, 3 |

### 4.3 Relay (`components/wsn_relay/`)

| File | Hàm | Thay đổi | Bước |
|---|---|---|---|
| `include/wsn_relay.h` | `wsn_relay_on_rx()` | Nhận `const wsn_zb_rx_t *` | 2 |
| `wsn_relay.c` | `relay_data()` (tách từ `wsn_relay_on_rx` cũ) | Học địa chỉ con vào `s_child_short[]` (log `ROUTE`), log RX thêm `rssi`, `lqi`, gửi lên cha qua `wsn_zb_post()` | 2, 3 |
| `wsn_relay.c` | `relay_ack()` (mới) | Chuyển ACK xuống con tìm bằng `wsn_topo_next_hop_down()` | 2 |
| `wsn_relay.c` | `forward_task()`, hàng đợi relay 8 phần tử | **Bỏ**. DATA chuyển tiếp giờ đi qua hàng đợi gửi chung của `wsn_zb` (cùng hàng đợi với ACK). Log `FORWARD` không còn in `tsn` | 2 |

### 4.4 Gateway (`firmware/gateway_coordinator/main/main.c`)

| Hàm / mục | Thay đổi | Bước |
|---|---|---|
| `NODE_PERIOD_S`, `NODE_OFFLINE_TIMEOUT_MS` | Bỏ hằng số chung; thay bằng macro `NODE_OFFLINE_TIMEOUT_MS(period_s) = (3 × period_s + 5) s`, tính riêng cho từng node | 1 |
| `node_watchdog_task()` | Dùng `NODE_OFFLINE_TIMEOUT_MS(n->period_s)` | 1 |
| `on_rx()` | Nhận `wsn_zb_rx_t`; chỉ xử lý DATA. Gửi APP_ACK về `src_short` cho **mọi** DATA hợp lệ, kể cả gói trùng | 2 |
| `on_rx()` – JSON telemetry | Thêm `rssi`, `lqi` | 3 |

### 4.5 JSON

| JSON | Trường | Cũ | Mới |
|---|---|---|---|
| `telemetry` | `vbat` | `3300` (giả) | `0` (chưa đo) |
| `telemetry` | `rssi` | không có | RSSI (dBm) chặng cuối, đặt trước `dup` |
| `telemetry` | `lqi` | không có | LQI chặng cuối (0 nếu không lấy được), đặt trước `dup` |
| `node_status` | | | Không đổi. Chỉ có thời điểm báo `data_timeout` là tính theo `period_s` của từng node |

Tất cả trường cũ giữ nguyên tên, thứ tự và kiểu. `wsn_node.py` đã đọc sẵn `rssi`, `lqi` (`msg.get(...)`), nên các cột này trong CSV và trung bình `rssi_tb_dbm`, `lqi_tb` trong `summary.csv` giờ có số. `vbat = 0` được ghi như số bình thường, không ảnh hưởng tính PDR. Cột `rtt_ms` vẫn trống vì RTT không được gửi lên gateway; khi `rtt_ms` trống, `wsn_node.py` chỉ xét PDR để kết luận `DAT`/`KHONG DAT`.

---

## 5. Những phần giữ nguyên

- Tên node, ID (`N`=3, `N1`=1, `N2`=2, `N1.1`=5, `N2.1`=6), cây cha–con, vai trò Router/End Device.
- Khung DATA 12 byte và ý nghĩa từng bit `flags`; `wsn_pkt_make()`, `wsn_pkt_inc_relay()`.
- Kênh 25, cluster `0xFC01`, endpoint 1, profile HA.
- Driver DHT11 `wsn_sensor` (không sửa dòng nào).
- Quy trình tạo/gia nhập mạng, permit-join, xử lý LEAVE và NVS không hợp lệ trong `wsn_zb.c`.
- Chống trùng ở relay (16 seq / 60 s) và cờ `dup` ở gateway.
- Ngưỡng của N (18–30), N2 và N2.1 (18–25); hysteresis 1 °C.
- `node_status`, grace 60 s lúc khởi động, mutex in JSON ở gateway.
- `wsn_node.py`, `tools/build_node.ps1`, `cfg/<node>.defaults` (địa chỉ cha), `partitions.csv`, `sdkconfig.defaults`.
- Router và gateway luôn thức.

---

## 6. Số dòng thêm/xóa của từng file

`git diff --numstat 45c69d6 ban-gon` (trước khi thêm `note_log.md`):

| File | Thêm | Xóa |
|---|---:|---:|
| `README.md` | 217 | 114 |
| `components/wsn_alarm/include/wsn_alarm.h` | 10 | 5 |
| `components/wsn_alarm/wsn_alarm.c` | 6 | 1 |
| `components/wsn_protocol/include/wsn_protocol.h` | 13 | 1 |
| `components/wsn_relay/include/wsn_relay.h` | 6 | 3 |
| `components/wsn_relay/wsn_relay.c` | 47 | 48 |
| `components/wsn_topology/include/wsn_topology.h` | 1 | 0 |
| `components/wsn_topology/wsn_topology.c` | 9 | 8 |
| `components/wsn_zb/include/wsn_zb.h` | 22 | 5 |
| `components/wsn_zb/wsn_zb.c` | 80 | 16 |
| `firmware/gateway_coordinator/main/main.c` | 18 | 7 |
| `firmware/node/cfg/role_ed.defaults` | 2 | 0 |
| `firmware/node/main/CMakeLists.txt` | 1 | 1 |
| `firmware/node/main/Kconfig.projbuild` | 8 | 3 |
| `firmware/node/main/main.c` | 134 | 21 |
| **Tổng code (không tính README)** | **357** | **119** |
| **Tổng (có README)** | **574** | **233** |

`note_log.md` là file mới, không có trong bảng trên. Để so sánh, bản đầy đủ `a9fe021` thêm 1000 / xóa 141 dòng code so với `45c69d6`.

---

## 7. Hướng dẫn nhanh

### Bật deep sleep (N1.1, N2.1)

1. Mở `firmware/node/cfg/role_ed.defaults`, thay dòng `# CONFIG_WSN_DEEP_SLEEP is not set` bằng `CONFIG_WSN_DEEP_SLEEP=y`.
2. Build và nạp lại: `.\tools\build_node.ps1 -Node n1_1 -Port COMx` (COMx là cổng của N1.1) (tương tự `n2_1`). Script tự xóa `sdkconfig` cũ.
3. Log trước mỗi lần ngủ: `Deep sleep <ms> ms (thuc <ms> ms), seq ke tiep=<n>`.

Tắt lại thì trả dòng đó về như cũ và nạp lại. Router không bật được tùy chọn này (`depends on ZB_ZED`).

### Đổi chu kỳ gửi

1. Sửa cột `period_s` của node trong `components/wsn_topology/wsn_topology.c`.
2. Build và nạp lại **node đó và gateway** (gateway dùng cùng giá trị để báo offline sau `3 × period_s + 5` s).
3. Nên để `period_s` ≥ 6 s nếu muốn có chỗ cho cả lần đọc DHT11 lỗi (~3,4 s) lẫn thời gian chờ ACK (2 s). Mặc định là 5 s, đủ khi DHT11 đọc tốt (~25 ms + RTT).

### Lấy log `RTT_CSV`

1. Mở monitor của node cần đo, ví dụ trong `firmware/node`: `idf.py -B build/n1_1 -p COMx monitor`.
2. Nhấn **Ctrl+T rồi Ctrl+L** để monitor ghi log ra file (nhấn lại để dừng).
3. Lọc thành CSV: `Select-String -Path <file_log> -Pattern '^RTT_CSV,' | ForEach-Object { $_.Line } | Set-Content rtt_n1_1.csv`.

Mỗi dòng có dạng `RTT_CSV,<tên>,<seq>,<rtt_ms>`; `-1` là không có ACK trong 2 s.

---

## 8. Những chỗ chưa chắc chắn, cần kiểm tra khi build và chạy trên mạch

Code **chưa được build**. Các điểm dưới đây được suy ra từ việc đọc code và header của `esp-zigbee-lib` 1.6, cần xác nhận trên mạch.

**Biên dịch**

1. `wsn_zb.h` dùng **union ẩn danh** trong `wsn_zb_rx_t` (chuẩn C11, ESP-IDF build bằng gnu17 nên dự kiến không lỗi).
2. `#include "aps/esp_zigbee_aps.h"` trong `wsn_zb.c`: header có trong `managed_components/espressif__esp-zigbee-lib/include/aps/`, nhưng không được `esp_zigbee_core.h` include sẵn. Nếu không tìm thấy header thì kiểm tra đường include của thư viện.
3. `esp_hw_support` vừa được thêm vào `REQUIRES` của node cho `esp_sleep.h`; chỉ dùng khi bật deep sleep.
4. Nên build ít nhất 3 cấu hình: gateway, một Router (`n1`), một End Device (`n1_1`), và thêm `n1_1` với deep sleep bật.

**APP_ACK và RTT**

5. **Mã lệnh khi nhận:** code giả định `msg->info.command.id` ở phía nhận bằng `custom_cmd_id` phía gửi. Nếu sai, ACK sẽ bị coi là DATA và bị loại với log `REJECT | cmd=0, payload 3 byte (can 12)`.
6. **Payload 3 byte với kiểu `ESP_ZB_ZCL_ATTR_TYPE_SET`:** cách gửi giống DATA 12 byte của bản gốc. Cần xem gateway/relay có nhận đúng 3 byte không (không có log `REJECT`).
7. **rx-on-when-idle trên ED đã từng vào mạng:** khả năng "rx-on" được báo cho node cha lúc ED gia nhập. N1.1/N2.1 đã gia nhập từ trước với rx-off (thông tin lưu trong `zb_storage`), nên node cha có thể vẫn giữ ACK chờ ED poll (keep-alive 3 s) → RTT > 2 s → in `-1`. Nếu gặp, **xóa flash ED** (`idf.py erase-flash`) để nó gia nhập lại.
8. **Router khởi động lại** thì quên địa chỉ con; ACK đầu tiên sau đó có thể bị `ACK_DROP` cho tới khi DATA tiếp theo đi qua.
9. RTT gồm cả thời gian chờ trong hàng đợi gửi ở GW và ở mỗi relay, không chỉ thời gian trên sóng.
10. Dòng `RTT_CSV` in bằng `printf` trên cùng UART với log ESP-IDF; cần xem có bị chen giữa dòng log khác không.

**RSSI/LQI**

11. **LQI** lấy từ APS indication, với giả định callback APS chạy **trước** callback ZCL của cùng frame. Nếu thứ tự khác, `lqi` sẽ luôn là `0` (RSSI không bị ảnh hưởng).
12. **RSSI** lấy từ `msg->info.header.rssi`; cần xem có giá trị âm hợp lý (ví dụ −40 … −90 dBm) thay vì `0`.

**Deep sleep**

13. Thời gian ngủ = `period_s − thời gian thức` đo bằng `esp_timer`, **không tính** thời gian khởi động ROM/bootloader. Chu kỳ thực tế sẽ dài hơn `period_s` một chút và `ts` lệch dần.
14. Sau mỗi lần thức, ED phải vào lại mạng. Nếu việc này mất lâu (chờ tối đa 15 s), một chu kỳ có thể dài hơn `3 × period_s + 5 = 20 s` → gateway báo `data_timeout` dù node vẫn sống. Cần xem log `thuc ... ms` trên mạch.
15. Khi ngủ, chân GPIO của DHT11 không còn được cấu hình; dây DATA chỉ còn điện trở kéo lên ngoài. Cần xem lần đọc ngay sau khi thức có ổn không (chế độ deep sleep không gọi `wsn_sensor_probe()`).
16. Khi deep sleep bật, ALARM vẫn cần 2 lần vượt ngưỡng liên tiếp qua các lần thức (`exceed_count` nằm trong RTC memory); cần thử một lần để xác nhận.

**Đã có từ bản gốc, chưa sửa**

17. `cfg/n2_1.defaults` vẫn có `CONFIG_WSN_PARENT_ADDR=0x0000`, nên N2.1 sẽ dừng ngay khi khởi động. Cần điền short address của N2.
