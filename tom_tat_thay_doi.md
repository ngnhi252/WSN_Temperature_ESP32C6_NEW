# Tóm tắt thay đổi và việc cần bổ sung

Nhánh `ban-gon` được làm lại từ commit gốc `45c69d6`. Bản đầy đủ nhưng phức tạp (`a9fe021`) được giữ nguyên ở nhánh `ban-day-du`.

Cập nhật: 29/12/2026.

---

## 1. Nội dung đã chỉnh sửa

### 1.1 Theo từng bước

| Bước | Commit | Nội dung |
|---|---|---|
| 1 | `d46aa97` | **Chu kỳ và cảnh báo.** Mỗi node có cột `period_s` (5 s) trong `wsn_topology.c`, thay cho Kconfig `WSN_PERIOD_S`. Node gửi đúng nhịp bằng `vTaskDelayUntil`. Gateway coi node là offline sau `3 × chu kỳ + 5 s`. Cảnh báo cần vượt ngưỡng **2 lần liên tiếp** mới bật ALARM (`WSN_ALARM_CONFIRM_COUNT`). Ngưỡng của N1 và N1.1 đổi thành 18–30 °C. Trường `vbat` = 0 (không đo). |
| 2 | `8c4293f` | **APP_ACK và RTT.** Cluster 0xFC01 chỉ có 2 loại gói: DATA (cmd 0x00, 12 byte) và ACK (cmd 0x01, 3 byte: `node_id`, `seq`). Gateway trả ACK cho mọi gói DATA, ACK đi ngược qua các relay về node nguồn. Node in `RTT_CSV,<tên>,<seq>,<ms>`, hoặc `-1` nếu quá 2 s. `wsn_zb` có một hàng đợi gửi chung; relay bỏ task riêng và tự học địa chỉ nút con để chuyển ACK xuống. End Device bật `rx_on_when_idle` để nhận ACK ngay. |
| 3 | `34115f6` | **RSSI và LQI.** Lấy từ gói nhận được và từ APS indication. JSON của gateway có thêm `"rssi"` và `"lqi"`; log relay cũng in hai giá trị này. |
| 4 | `45d05f0` | **Deep sleep cho End Device.** Tùy chọn `CONFIG_WSN_DEEP_SLEEP` (chỉ cho ZED, mặc định tắt). Khi bật, `seq`, thời gian và trạng thái ALARM được giữ trong RTC memory qua các lần ngủ. |
| – | `7d356d9` | Thêm `note_log.md`, cập nhật README. |
| – | `34bbbfa`, `0cb9071`, `83ba215` | Điền địa chỉ cha (xem 1.3) và bảng cổng COM trong README. |
| – | `390412a` | Log chẩn đoán: `ACK <tên>` ở node nguồn, `ACK_FWD` ở relay. |

### 1.1b Phần mềm trên máy tính (bước 2, không sửa firmware)

| Commit | Nội dung |
|---|---|
| `f56cbed` | `.gitignore` thêm `server/.venv/`, `server/data/`. Đã kiểm tra: git không theo dõi file DB, `blynk_config.json` hay token nào, kể cả trong lịch sử. |
| `73f464c` | Đưa dashboard `server/` và `tools/run_dashboard.ps1` vào git, **bản chép nguyên**, để các commit sau xem được diff. |
| `0af6b46` | **Dashboard báo ALARM đúng.** Ngưỡng N1, N1.1 = 18–30 °C như firmware. Server chỉ dùng bit ALARM của firmware, bỏ đoạn tự bật ALARM khi một mẫu ngoài ngưỡng. Giả lập: N1, N1.1 trong 18–30 °C, ALARM sau 2 lần vượt liên tiếp + hysteresis 1 °C, `vbat` = 0, có `rssi`/`lqi`. |
| `d65f0a5` | **`wsn_node.py --node-ports`.** Mỗi cổng node một luồng, tự nối lại khi mất cổng. Mọi dòng (kể cả gateway) lưu vào `log_<tên>.txt` kèm giờ PC (ms). `RTT_CSV` tách ra `rtt.csv`. `summary`/`tong_hop` có `rtt_tb_ms`, `rtt_max_ms`, cột mới `so_ack_mat` (đếm −1); không có RTT thì ghi chú "chua do RTT". `tong_hop.csv` cũ khác cột được đổi tên `tong_hop_cu_<thời gian>.csv`. |
| `8927c35` | **RSSI/LQI chặng cuối N→GW.** Server lưu vào SQLite (DB cũ được `ALTER TABLE`, giữ dữ liệu), xuất CSV, hiện trên thẻ node. `wsn_node.py` chỉ tính `rssi_tb_dbm`, `lqi_tb` cho N. |
| `580d077` | `NODES` trong `wsn_node.py` dùng tên `N1.1`, `N2.1` như firmware. |
| `8ffab22` | README: lệnh chạy cho từng bài T1–T8 (mục 10), `--node-ports`, file đầu ra mới, dashboard. |

### 1.2 Những gì cố ý KHÔNG thêm hoặc KHÔNG đổi

- Không có gói HEARTBEAT, DIAG, WARN, relay_status, cũng không đo pin (`wsn_battery`).
- Giữ nguyên tên node, ID và các trường JSON cũ; chỉ thêm `rssi` và `lqi`.
- Trường `vbat` (2 byte) được để dành. Bản gốc `45c69d6` gửi hằng số 3300 mV (`VBAT_FIXED_MV`, giá trị giả, không đo ADC); bản này gửi 0 = chưa đo. Cờ `LOW_BAT` không bao giờ được bật, nên không có cảnh báo pin yếu.
- Dashboard không hiển thị RTT; RTT lấy bằng `wsn_node.py`.

### 1.3 Cấu hình hiện tại

| Node | ID | Vai trò | Cha | `CONFIG_WSN_PARENT_ADDR` | Cổng COM |
|---|---|---|---|---|---|
| GW | 0 | Coordinator | – | – | COM12 |
| N | 3 | Router | GW | `0x0000` | COM7 |
| N1 | 1 | Router | N | `0x923c` | COM10 |
| N2 | 2 | Router | N | `0x923c` | COM8 |
| N1.1 | 5 | End Device | N1 | `0x58c5` | COM11 |
| N2.1 | 6 | End Device | N2 | `0xbaf5` | COM5 |

Nếu gateway tạo mạng mới (xóa flash gateway) thì short address sẽ đổi. Khi đó phải đọc lại log và sửa `cfg/*.defaults`.

### 1.4 Kết quả chạy thử trên mạch (29/12/2026)

| Node | Hop | Gói lên gateway | RTT | RSSI / LQI chặng cuối |
|---|---|---|---|---|
| N | 1 | Đủ | khoảng 30 ms | khoảng −52 đến −66 dBm / 70–140 |
| N1 | 2 | Đủ | 66–68 ms | khoảng −64 dBm / 80 |
| N2 | 2 | Đủ | 66–74 ms | khoảng −60 dBm / 90–100 |
| N1.1 | 3 | Đủ, có ACK_FWD | chưa đọc được RTT | N1.1 → N1: −65 đến −87 dBm / 0–76 (yếu) |
| N2.1 | 3 | Đủ, có ACK_FWD | chưa đọc được RTT | N2.1 → N2: −67 đến −83 dBm / 5–66 (yếu) |

Các vấn đề quan sát được:

- **Nguồn của board N yếu** và hay bị brownout. Có lần N reset 50 lần trong 25 s.
- **Sau khi một relay khởi động lại**, một số ACK đến trễ 3–30 s, nên RTT bị in −1. Reset node con (N2) thì hết. Gói không mất, chỉ đến muộn.
- **Hai chặng tới End Device (N1.1, N2.1) có LQI thấp**, nên đặt gần node cha hơn.
- **Một board chưa nạp lại** từng chạy code cũ với tên N2, làm trùng `node_id`. Đã xử lý bằng cách nạp lại thành N2.1.

### 1.5 Sửa theo báo cáo (30/12/2026)

- **Relay chờ 50 ms trước khi chuyển tiếp** (`RELAY_TX_DELAY_MS`). Log 30/12: 74/96 gói N1 và 78/95 ACK của N1 bị trễ khoảng 3 s khi N chuyển hộ; gửi trực tiếp thì nhanh. **Chưa thử trên mạch.**
- **Ngưỡng ALARM theo mục 3.7:** N 18–40, N1 18–30, N1.1 18–26, N2 ≤ 35, N2.1 ≤ 45 °C. Không có mức WARN.
- **Chu kỳ gửi và chế độ ngủ chọn trên dashboard**, gateway gửi kèm trong APP_ACK (dài 5 byte thay vì 3, nên phải nạp cả 6 board một lần). T1–T5 là 5 s; T6 là 3 s; T7 là 30 s và 120 s; T8 và vận hành là 30 s. Chế độ ngủ bật cho T7, T8, chỉ có tác dụng ở N1.1, N2.1. Mới chạy mô phỏng, **chưa thử trên mạch.**
- **T6:** gateway quét mỗi 0,5 s, báo OFFLINE sau 14–14,5 s kể từ gói cuối (mục tiêu < 15 s).
- **Kết luận theo báo cáo** (`tieu_chi.py`): chỉ T2, T3 xét PDR và RTT, cần ≥ 100 gói và ≥ 100 mẫu RTT.

---

## 2. Đối chiếu với các bài kiểm thử T1–T8

| Mã | Trạng thái | Đã có | Còn thiếu |
|---|---|---|---|
| T1 Đo nhiệt độ | Đủ phần code | DHT11 mỗi 5 s, báo lỗi cảm biến, ghi CSV | Đo cạnh nhiệt kế tham chiếu, tính sai số và độ lặp lại, chụp ảnh |
| T2 Truyền 1-hop | Đủ | `seq`, PDR, RTT (`--node-ports` → `rtt.csv`, `rtt_tb_ms`, `so_ack_mat`), RSSI/LQI của N | Đo thực tế |
| T3 Truyền 2-hop | Đủ | `log_<tên>.txt` ở source, relay và GW ghi cùng lúc, có giờ PC; `hop`, `relay_cnt`, PDR, RTT | Quay video |
| T4 Tải đa nút | Đủ phần code | Logger tách theo `--scenario`, có RTT | Chạy 1, 2, 3 node (tắt nguồn node không dùng; N luôn bật) rồi lập bảng |
| T5 Vị trí, vật cản | Đủ phần code | RSSI, LQI, PDR; logger có `--distance` | `rssi`/`lqi` của gateway là chặng cuối N→GW: chỉ dùng trực tiếp cho N. Link khác đọc dòng `RX` trong `log_<relay>.txt`. Đo thực tế, vẽ sơ đồ và đồ thị |
| T6 Lỗi, khôi phục | Cơ bản đủ | Gateway báo `node_status` offline/online sau 20 s; logger tính thời gian phát hiện và thời gian offline | Đường đi cố định, nên khi relay tắt thì nút con mất liên lạc tới khi relay bật lại. Cần ghi rõ trong báo cáo. |
| T7 Năng lượng | **Thiếu** | Có deep sleep (chưa thử trên mạch); chu kỳ đổi được | Đo dòng, tính dòng trung bình và tuổi thọ pin, so sánh 2 chu kỳ |
| T8 Tích hợp | Đủ phần code | 3 sensor + GW, 2-hop, ngưỡng, lịch sử; dashboard `server/` (thẻ node có RSSI/LQI, sơ đồ cây, lịch sử có dải ngưỡng, sự kiện, export CSV) | Chạy với mạch thật, quay video. Dashboard không hiện RTT |

---

## 3. Việc cần bổ sung

### 3.1 Đưa RTT vào CSV: **đã làm** (`d65f0a5`)

`wsn_node.py --node-ports` đọc cổng của các node và tách `RTT_CSV` vào `rtt.csv` và `summary.csv`. Firmware không đổi. Cột `rtt_ms` trong CSV telemetry vẫn trống (gateway không gửi RTT).

### 3.2 Dashboard (T8): **đã có** (`server/`, commit `0af6b46`, `8927c35`)

Dashboard FastAPI được chép vào và sửa cho khớp firmware (ngưỡng, ALARM, RSSI/LQI). Chạy bằng `tools\run_dashboard.ps1` (README mục 10, T8). Không dùng chung COM12 với `wsn_node.py`.

### 3.3 Năng lượng (T7)

- **Phần cứng:** đo dòng bằng đồng hồ vạn năng, điện trở shunt hoặc INA219 ở các trạng thái active, TX, RX và sleep.
- **Firmware (tùy chọn):** in mốc thời gian thức và ngủ mỗi chu kỳ để tính dòng trung bình:
  `I_tb = (I_active·t_active + I_sleep·t_sleep) / T`.
- **Thử deep sleep trên mạch:** trên dashboard chọn chu kỳ 30 s, bật chế độ ngủ, bấm Áp dụng; N1.1, N2.1 in `CAU HINH MOI | chu ky 30 s, deep sleep: BAT` rồi ngủ.
- **So sánh 2 chu kỳ:** 30 s và 120 s. Đổi trên dashboard, không phải nạp lại.

### 3.4 Phần cứng và bố trí

- Board N: dùng cáp USB tốt, cắm thẳng vào máy, có thể gắn tụ 100–470 µF giữa 5V và GND.
- Đặt N1.1 và N2.1 gần node cha hơn (mục tiêu LQI ≥ 60).
- Tránh dùng sạc dự phòng tự ngắt khi tải nhỏ.

### 3.5 Vấn đề đã biết, chưa sửa (ghi vào báo cáo)

- **ACK đến trễ 3–30 s sau khi relay khởi động lại.** Code ứng dụng không giữ ACK lại (`tx_task` gửi ngay, không thử lại), nên độ trễ nằm ở stack Zigbee. Relay vừa khởi động lại có neighbor/routing table trống, phải tìm route hoặc chờ Link Status (15 s một lần) mới gửi được unicast xuống node con, và frame được giữ lại chờ route. Ngoài ra relay quên địa chỉ node con (`s_child_short`, chỉ học lại từ gói DATA kế tiếp), nên ACK đầu tiên của mỗi node con bị `ACK_DROP`. Node nguồn chỉ chờ ACK 2 s nên ghi RTT = −1. Reset node con làm nó gửi Device_annce và Link Status mới, nên hết ngay (suy luận, cần sniffer để xác nhận).
- **Deep sleep với chu kỳ 5 s:** mỗi lần thức mất khoảng 1–2,5 s (khởi động, rejoin, đo, chờ ACK), trường hợp xấu tới khoảng 20 s. Chu kỳ 5 s gần như không tiết kiệm được và có thể làm gateway báo offline sai nếu một lần vào mạng thất bại. Đo T7 với 30 s và 120 s.

### 3.6 Đo đạc và minh chứng (làm thủ công)

- T1: bảng mẫu nhiệt độ so với nhiệt kế tham chiếu, kèm ảnh.
- T3, T6, T8: video quay đồng thời log ở source, relay và GW (và dashboard ở T8).
- T4, T5: chạy `wsn_node.py` với `--scenario` và `--distance` cho từng cấu hình, lấy kết quả từ `tong_hop.csv`.

---

## 4. Lệnh hay dùng

```powershell
# Build + nạp + monitor một node (trong ESP-IDF PowerShell)
.\tools\build_node.ps1 n2_1 COM5

# Máy thiếu RAM: build với ít luồng hơn
cd firmware\node
ninja -C build/n2_1 -j 2

# Ghi log ở gateway, tính PDR theo kịch bản
python wsn_node.py --port COM12 --test T2 --scenario 1hop --distance 3

# Thêm RTT và log của node (đóng idf monitor trước)
python wsn_node.py --port COM12 --test T3 --scenario 2hop --nodes 1 --node-ports "N=COM7,N1=COM10"

# Dashboard (không chạy cùng lúc với wsn_node.py)
.\tools\run_dashboard.ps1 -Port COM12
```

Lệnh đầy đủ cho từng bài T1–T8: README mục 10.
