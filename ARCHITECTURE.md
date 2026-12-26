# Giám sát Tact Time — Kiến trúc

Trạng thái: **v0.2.0**. Chạy và kiểm thử trên PC bằng đồng hồ giả **và trên Raspberry Pi 400 thật** (135 test đạt trên Python 3.11, GPIO/evdev thật, e2e 29/29, dây chuyền 3 tiến trình 15/15: xem `docs/PI_TEST_REPORT.md`). Báo cáo: `docs/REPORT.md`. Triển khai Pi: `docs/DEPLOY_PI.md`. Thiết kế dây chuyền/hub và các câu trả lời của chủ sở hữu: `docs/DE_XUAT_DAY_CHUYEN.md` (mục 5b dưới đây).
Quy ước: giao diện tiếng Việt; code, tên biến, comment tiếng Anh; tài liệu tiếng Việt.

## 1. Cấu trúc thư mục

```
TACK_CONTROL/
  ARCHITECTURE.md  CLAUDE.md  pyproject.toml
  config/    config.example.yaml (mọi tham số có mặc định + chú thích)  demo.yaml  demo_line.yaml (dây chuyền thử)  messages.json
  deploy/    windows/ deploy_to_pi.bat (đẩy mã, chạy lệnh trên Pi qua SSH)
             pi/      takt.sh (gom lệnh trên Pi), install_pi.sh (cài thật, /opt), tactmon.service, tactmon-window.desktop
             deploy_to_pi.bat + takt.sh (Windows -> Pi: chép mã, setup, test, verify, mở cửa sổ trên màn hình Pi)
  tools/     pi_verify.py (kiểm thử trên Pi thật: env, gpio, evdev, e2e, perf, line)  line_demo.py (hub + N trạm là các tiến trình riêng)
  docs/      DEPLOY_PI.md  PI_TEST_REPORT.md  REPORT.md  DE_XUAT_DAY_CHUYEN.md  screenshots/  pi_test/
  scripts/   demo_phase1.py  screenshots.py (chụp ảnh từ app thật, dùng DB tạm)
  src/tactmon/
    config.py             # YAML -> Settings; tunables_to_dict/apply_tunables (lớp ghi đè từ DB)
    core/                 # THUẦN: không I/O, không thread, không DB, không UI
      clock.py            #   Instant(mono, utc), SystemClock, FakeClock, ScaledClock (demo)
      breaks.py           #   giờ nghỉ qua nửa đêm, thời gian hiệu dụng
      alerts.py           #   ngưỡng cam/đỏ
      limits.py           #   sàn/trần cycle (% tact), phân loại bất thường
      models.py           #   record phát ra, PositionSnapshot, lỗi có mã
      position.py shift.py#   máy trạng thái IDLE/RUNNING/HOLD + công thức
      summary.py          #   tổng kết ca TÍNH LẠI từ log
      line_report.py      #   báo cáo cả dây chuyền từ các dòng các trạm đã đẩy (điểm nghẽn, WIP, Pareto, OEE)
      encourage.py        #   chọn câu khích lệ theo luật
    storage/              # sqlite3 thuần; schema.py = migration tiến (hiện v4); hộp thư đi sync_log
    signals/              # base, simulated, gpio (gpiozero+lgpio), evdev_source
    service/              # controller (khóa, giao dịch, phục hồi, tunables, đổi công nhân, trạng thái chuyền), auth (scrypt), export (CSV), sync (LineSync: ghép/đẩy/kéo cấu hình)
    hub/                  # chỉ khi trạm này là hub: store (bảng hub_*), auth (tài khoản leader), service (báo cáo), api (/api/v1/hub)
    web/                  # app.py (FastAPI + WebSocket) + static/ (index.html style.css app.js hub.js chart.js sound.js strings.vi.js)
    devsim.py             # công nhân ngẫu nhiên (chỉ dev/demo)
    launcher.py window_client.py __main__.py
  tests/                  # pytest, đồng hồ giả (135 test, ~27 s; test_hub.py dựng nhiều trạm + hub trong một tiến trình)
```

Phụ thuộc một chiều: `core` ← `storage`, `signals` ← `service` ← `web`. `core` không import lớp ngoài.

## 2. Quyết định công nghệ

| Hạng mục | Quyết định | Lý do |
|---|---|---|
| Backend | Python 3.10+ (gói nén cho Pi kèm Python 3.11 riêng), FastAPI + uvicorn, WebSocket đẩy snapshot (≤ 10 msg/s) | Theo đề xuất. `StationController` đồng bộ, mỗi thao tác vài ms |
| DB | `sqlite3` stdlib, WAL, `synchronous=NORMAL`, migration tiến | Không thêm dependency; ít sync xuống thẻ SD |
| Frontend | HTML/CSS/JS thuần, đồ thị canvas tự vẽ, **không CDN**, không bundler | Chạy offline; 1000 điểm vẫn nhẹ |
| Mật khẩu | `hashlib.scrypt` + token phiên phía backend | Không cần argon2; có sẵn trên Python của Pi |
| Cấu hình | YAML (PyYAML) + lớp ghi đè trong SQLite | File cần chú thích; quản lý sửa trên UI nên cần DB |
| Chuỗi UI | 1 file `web/static/strings.vi.js`; backend chỉ trả **mã** | Dễ sửa chữ; backend không dính ngôn ngữ |
| Bíp | WebAudio, suy ra từ mức cảnh báo (mục 7) | Không cần file âm thanh |
| Cửa sổ | pywebview là ưu tiên; dự phòng Chromium `--app` + wmctrl (mục 8) | Theo yêu cầu |

### Phản biện so với đề xuất ban đầu
1. **`undo` là dòng mới (append-only)**, không sửa dòng cũ: bộ thu thập trung tâm đọc theo con trỏ `seq` sẽ không thấy bản sửa.
2. **Tách backend và cửa sổ thành 2 tiến trình**: backend (systemd) vẫn đếm sản phẩm khi cửa sổ bị đóng/treo; cửa sổ chỉ là client. Nút ghim chạy bằng "bắt tay" HTTP (mục 8).
3. **Cấu hình 2 lớp**: file YAML = giá trị mặc định + nối dây; DB = giá trị quản lý sửa trên UI, ghi đè file.

## 3. Mô hình thời gian

* Khoảng thời gian đo bằng **monotonic**; wall-clock UTC đi kèm (`Instant`) để lưu dấu thời gian và xác định giờ nghỉ.
* **Thời gian hiệu dụng** = độ dài monotonic − phần trùng giờ nghỉ. Đoạn được định vị trên trục ngày bằng wall-clock lúc **bắt đầu đoạn**, nên NTP nhảy giờ giữa chu kỳ không làm sai độ dài (có test).
* Engine cộng dồn từng đoạn nhỏ (`_accrue`): kết quả không phụ thuộc tần suất tick (có test).
* Giờ nghỉ theo múi giờ cấu hình, bắt đầu bao gồm / kết thúc không bao gồm; khoảng chồng/giáp nhau được gộp. Hỗ trợ qua nửa đêm.
* Pi không có RTC: số lượng/tact vẫn đúng (monotonic); mốc giờ nghỉ và dấu thời gian phụ thuộc NTP. Khi khởi động, nếu giờ hiện tại < lần cuối thấy hoạt động thì cờ `clock_behind` hiện cảnh báo (mục 6, `DEPLOY_PI.md` mục 5).

## 4. Mô hình dữ liệu (SQLite, schema v4)

| Bảng | Nội dung |
|---|---|
| `products`, `shift_profiles` | danh mục; xóa = `active=0` (lịch sử không mất) |
| `shifts` | uuid, `profile_json` **bản chụp** lúc bắt đầu, open/closed, `end_reason` |
| `runs` | 1 sản phẩm / 1 vị trí / Start→Stop; sao chép mã, tên, tact; `effective_s`, `break_s`, `hold_s`, `abandoned_cycle_s` |
| `gaps` | thời gian không chạy: `changeover` (Stop→Start) hoặc `idle` |
| `holds` | **chế độ chờ**: bắt đầu, kết thúc, thời lượng hiệu dụng, `reason` (mã), `note` |
| `events` | log chỉ-thêm, `seq` AUTOINCREMENT toàn trạm: `normal`/`manual`/`ignored`/`undo`, `tact_s`, `target_tact_s`, `reason`, `flag` (`short`/`long`), `ref_uuid` |
| `checkpoints` | trạng thái cộng dồn ca đang mở + `saved_utc` |
| `workers` | danh sách công nhân **theo vị trí** (mã số + họ tên), leader thêm từng người |
| `shift_workers` | ai làm ở vị trí nào trong ca (bản chụp tên lúc đó) |
| `settings`, `meta` | tunables do leader sửa (JSON); băm mật khẩu; thông tin ghép chuyền (`hub_url`, `hub_token`, `hub_config_version`) |
| `worker_changes` | đổi công nhân giữa ca (vị trí, từ ai, sang ai, lúc nào) |
| `sync_log` | hộp thư đi: bản chụp JSON từng dòng đã đổi, chờ hub xác nhận (chỉ khi đã ghép) |
| `hub_lines`, `hub_stations`, `hub_pairing`, `hub_rows`, `hub_users`, `hub_user_lines` | chỉ dùng ở trạm kiêm hub: dây chuyền + cấu hình (`config_version`), trạm đã ghép, mã ghép, dữ liệu các trạm đẩy lên, tài khoản và phạm vi chuyền |

Các bảng danh mục (`products`, `shift_profiles`, `workers`) có cột `source` (`local`/`line`): dòng `line` do hub phân phối và bị khóa ở trạm.

**Lý lịch sản xuất (schema v3):** mỗi dòng `events` (và `runs`, `holds`) mang đủ `line_name`, `station_name`, `position_name`, `worker_code`, `worker_name`, `product_code`, `product_name` (phi chuẩn hóa có chủ đích: bộ thu thập đọc theo `seq` không cần join; sửa danh sách công nhân/tên sau này **không** ghi lại lịch sử). `shifts` giữ `line_name`/`station_name` lúc mở ca. CSV, tổng kết và API `events` đều có các trường này. Ca đang chạy giữ ngữ cảnh của chính nó; đổi tên dây chuyền/trạm giữa ca chỉ có hiệu lực từ ca sau.

Mọi số liệu báo cáo tính lại được từ log: `core/summary.py` dựng tổng kết **chỉ từ các dòng đã lưu**; test mô phỏng ca 8 giờ ngẫu nhiên so khớp số trên màn hình lúc kết thúc với số tính lại từ log (`tests/test_simulator.py`).

## 5. Máy trạng thái và công thức

```
        start(product)               stop()
 IDLE ──────────────────► RUNNING ───────────────► IDLE
  ▲ (đóng gap, mở run)      │  ▲                   (đóng run, bỏ chu kỳ dở, mở gap)
  │                  hold_start()  hold_end(nguyên nhân bắt buộc)
  │                         ▼  │
  │                        HOLD        end_shift() từ mọi trạng thái → ENDED
```
Giờ nghỉ là **thuộc tính của thời điểm** (không phải trạng thái); `alert = break` khi đang nghỉ.

**Các nhóm thời gian** (mỗi nhóm đã loại giờ nghỉ có kế hoạch; cộng lại = thời gian ca − giờ nghỉ, có test):
`hoạt động` (RUNNING) | `dừng/chờ` (HOLD) | `đổi mã` (Stop→Start) | `trống` (đầu ca→Start đầu, Stop cuối→hết ca). **Chỉ thời gian hoạt động làm tăng mục tiêu.**

* Mục tiêu lũy tiến = `floor(Σ thời_gian_hoạt_động_run / tact_run)` — floor **sau** khi cộng (1,5 + 1,5 = 3).
* Chênh lệch số lượng = thực tế − mục tiêu. Số thực tế cộng dồn qua các lần đổi sản phẩm.

### Lọc nhiễu thông minh (nhiều lớp, rẻ → chắc chắn)
Tín hiệu đến được xét lần lượt: chưa Start → **đang chờ** → giờ nghỉ → **chống nhiễu cứng** (`debounce_s` kể từ tín hiệu được nhận trước hoặc kể từ Start/hết chờ) → **sàn cycle**.

* **Sàn cycle** (`limits.floor_pct`, mặc định 30% tact): tín hiệu đến sớm hơn sàn sau mốc trước bị coi là **nhiễu**: *không đếm* và *không reset đồng hồ chu kỳ*, nên tín hiệu thật tới sau vẫn đo tact đúng từ mốc thật (test: nhiễu 3 s rồi tín hiệu thật → tact 30 s, không phải 27 s). Ghi log `ignored/too_short` và hiện dấu × trên đồ thị cùng bộ đếm "tín hiệu nhiễu đã loại".
* **Ngoại lệ cycle đầu tiên sau Start**: chỉ bị đánh dấu bất thường, không bị loại (sản phẩm có thể đã bắt đầu trước khi bấm Start).
* **Trần cycle** (`ceiling_pct`, mặc định 200%): cycle dài hơn trần (dừng chờ quá lâu mà không khai báo) vẫn được **đếm** nhưng đánh dấu `long`.
* Cycle bất thường (ngắn/dài) **bị loại khỏi "cycle công nhân"** (trung bình trên đoạn chạy hiện tại), vẽ vòng rỗng màu hổ phách trên đồ thị. `short_policy: flag` cho phép đếm cả cycle ngắn nhưng đánh dấu.
* Hai đường sàn/trần (nét đứt hổ phách) vẽ theo từng sản phẩm (bậc thang) cùng đường tact mục tiêu.

### Chế độ chờ (hold)
Nút "Chờ" khi đang chạy: **đồng hồ chu kỳ và mục tiêu đóng băng** (phần chu kỳ dở được giữ), bắt đầu tính **thời gian dừng**; tín hiệu trong lúc chờ bị bỏ (`ignored/on_hold`). Kết thúc chờ **bắt buộc chọn nguyên nhân** (danh sách do quản lý sửa; "Khác" bắt buộc ghi chú); backend từ chối nếu thiếu. Không Dừng/đổi mã khi đang chờ. Cuối ca đang chờ → tự đóng với nguyên nhân `shift_end`. Giờ nghỉ trong lúc chờ không tính vào thời gian dừng. Mất điện khi đang chờ vẫn phục hồi đúng.

### Chỉ số trên màn hình chính
Tên sản phẩm, tact mục tiêu, số lượng mục tiêu, số lượng thực tế, chênh lệch số lượng, chênh lệch tact (= cycle công nhân − mục tiêu), **cycle công nhân**, **thời gian hoạt động** và **thời gian dừng** từ đầu ca; thanh còn lại (hero) và đồ thị. Đồng hồ nội suy phía trình duyệt giữa các lần đẩy nên thanh trôi mượt.

### Dây chuyền, trạm, công nhân (leader)
* `line_name`, `station_name` (cài đặt của leader, mặc định từ YAML) hiện trên thanh trên cùng và ghi vào mọi dữ liệu.
* Công nhân: leader thêm **từng người một** (mã số + họ tên) cho từng vị trí (Cài đặt → Công nhân). Hộp thoại **Bắt đầu ca** buộc mỗi vị trí chọn tên người làm; backend từ chối ca nếu thiếu (`worker_required`) hoặc chọn người ngoài danh sách (`unknown_worker`). Khóa `require_worker: false` chỉ để dev/test.
* Mỗi vị trí gắn một công nhân tại một thời điểm; **đổi người giữa ca** bằng nút công nhân (ghi `worker_changes`, mục 5b).

### Đổi sản phẩm từng vị trí
Các vị trí **độc lập hoàn toàn**: mỗi vị trí có Start/Dừng/Chờ và bộ đếm riêng, nên các trạm đổi sản phẩm vào những thời điểm khác nhau mà không ảnh hưởng nhau (test `test_stations_change_product_at_different_times`, và e2e trên Pi). Nút **Đổi sản phẩm** = Dừng (xác nhận) rồi chọn sản phẩm mới; thời gian giữa hai việc là đổi mã, ghi riêng và không tính vào mục tiêu. Hộp chọn đánh dấu "Vừa chạy"; vị trí đang đổi mã hiện nút "Start sản phẩm mới".

## 5b. Dây chuyền, hub và thu thập dữ liệu (v0.2.0)

Quyết định của chủ sở hữu (trả lời 7 câu hỏi trong `docs/DE_XUAT_DAY_CHUYEN.md`): một leader có thể quản lý **nhiều** dây chuyền; chuyền nối tiếp có **một tact chung** ở mọi trạm; **hub là một trong các trạm**; chưa cần andon, NG/làm lại, lệnh sản xuất; công nhân **có thể đổi trạm/giao ca giữa chừng**.

**Hub = một trạm bật `hub.enabled` (`--hub`)**: cùng tiến trình, cùng file SQLite, thêm các bảng `hub_*` (schema v4) và router `/api/v1/hub/*` (`src/tactmon/hub/`: `store.py` dữ liệu, `auth.py` tài khoản, `service.py` dựng báo cáo, `api.py` REST). Các trạm khác chỉ cần địa chỉ hub trong LAN. Hub tắt thì chỉ mất báo cáo chung và đồng bộ cấu hình; mọi trạm vẫn đếm bình thường.

* **Ghép trạm**: leader hub tạo mã dùng một lần (15 phút) cho một vị trí thứ tự của một dây chuyền; ở trạm nhập địa chỉ hub + mã (Cài đặt → Dây chuyền) và nhận một token riêng (hub chỉ lưu sha256). Hủy ghép ở hai phía.
* **Cài đặt chung của chuyền** (khai báo ở hub bằng tài khoản leader): tên dây chuyền, danh mục sản phẩm + tact, profile ca + giờ nghỉ, danh sách công nhân (phạm vi `*` = dùng ở mọi vị trí), nguyên nhân chờ, ngưỡng cảnh báo, sàn/trần cycle. Kiểu **flow** (nối tiếp, một sản phẩm hiện hành và một takt cho cả chuyền, trạm nhận thông báo và Start chọn sẵn sản phẩm) hoặc **independent**. Mỗi lần sửa tăng `config_version`; trạm kéo cấu hình khi phản hồi đẩy dữ liệu báo phiên bản mới. Ở trạm đã ghép các khóa do chuyền quản lý bị **khóa** (`ManagedByLine` → HTTP 409, giao diện chỉ xem, nhãn nguồn "chuyền"); mất kết nối hub thì trạm chạy tiếp bằng bản cấu hình đã lưu.
* **Thu thập (hộp thư đi)**: khi đã ghép, mỗi bản ghi mới/đổi (`events`, `runs`, `holds`, `gaps`, `shifts`, `shift_workers`, `worker_changes`) được ghi kèm một bản chụp JSON vào `sync_log` **trong cùng transaction** với bản ghi gốc. Mỗi `hub.sync_interval_s` (mặc định 5 s) trạm đẩy cả lô tới `/hub/ingest`; hub upsert theo `(station_id, bảng, khóa)` và trả `ack_seq`, trạm xóa tới mốc đó. Hub chết/mạng đứt: hàng đợi dồn lại, thử lại; không mất và không trùng dữ liệu. Mỗi lần đẩy kèm **trạng thái sống** (vị trí, công nhân, số lượng, bộ cộng dồn hoạt động/dừng của ca đang mở), vì một run chưa đóng chưa có `effective_s` trong log; hub dùng các số này cho ca đang chạy, ca đã đóng tính lại từ các dòng như thường.
* **Đổi công nhân giữa ca** (`POST /positions/{id}/worker`, không cần mật khẩu): ghi `worker_changes`; từ đó mọi `events`/`runs`/`holds` mang công nhân của thời điểm đó, dữ liệu cũ không bị ghi lại. Báo cáo công nhân tính theo từng đoạn người làm.
* **Tài khoản hub**: `admin` (mặc định `admin`, bắt buộc đổi) và **leader** gắn với một hay nhiều dây chuyền; scrypt, sai 5 lần khóa 30 s, hết hạn 120 s, token `X-Hub-Token`; leader chỉ thấy/sửa chuyền được phân.
* **Báo cáo dây chuyền** (`core/line_report.py`, thuần): sản lượng chuyền nối tiếp = sản lượng **trạm cuối**; takt chung; **điểm nghẽn** = trạm có chu kỳ trạm / takt cao nhất; tồn giữa chuyền (WIP) theo thời gian = (đã qua trạm trước) − (đã qua trạm sau), tính từ các sự kiện đếm; Pareto nguyên nhân dừng toàn chuyền; thời gian đổi mã theo cặp sản phẩm; công nhân (dùng để huấn luyện/cân bằng, không xếp hạng); sẵn sàng × hiệu suất = **OEE chưa tính chất lượng** (không có NG). Xuất CSV: `/hub/lines/{id}/report.csv`.
* **Đồng thời**: hub dùng **kết nối SQLite riêng + khóa** (kết nối chung với luồng điều khiển của trạm làm hỏng con trỏ đọc khi COMMIT chồng nhau; lỗi này chỉ lộ ở kiểm thử đa tiến trình, có test hồi quy `test_hub_store_is_safe_against_the_stations_own_threads`).
* **Giao diện**: ở trạm: nút công nhân (đổi người), biểu ngữ dây chuyền/hub, tab Cài đặt → Dây chuyền, mục bị khóa chỉ xem; ở hub: "Quản lý dây chuyền" (đăng nhập leader): Tổng quan, Cấu hình chuyền, Trạm (mã ghép), Báo cáo, Tài khoản (ảnh 31–40 trong `docs/screenshots/`).

## 5c. File cấu hình dây chuyền (.xlsx)

Mục đích: cài một chuyền mới bằng cách sao chép và sửa một file, thay vì nhập tay từng mục. Mã: `src/tactmon/linefile/`.

**Quyết định (chủ dự án, 2026-12-01):**
- Định dạng xlsx, sửa trên PC. Không cài bảng tính lên Pi: đổi nhỏ tại hiện trường làm trên màn hình Cài đặt rồi xuất ra file.
- **Cơ sở dữ liệu là nơi chạy thật.** File chỉ có tác dụng khi nạp; chương trình không đọc file lúc khởi động. Phương án "file là chuẩn duy nhất" bị loại vì đổi tact hay thêm người giữa ca sẽ bất tiện.
- Dùng cho cả chuyền không hub và có hub; nạp trên giao diện hoặc khi triển khai từ PC.

**Sheet:** Chuyền (mã, tên, kiểu, ngưỡng cảnh báo, giới hạn cycle) · Sản phẩm · Ca (tối đa 3 khoảng nghỉ) · Công nhân (mã trạm, mã vị trí có thể trống) · Lý do chờ · Trạm (mã trạm **trong file**, không phải `station_id`) · Vị trí (chân GPIO hoặc phím USB). File không chứa mật khẩu, mã ghép hub, `station_id`.

**Quy tắc nạp:**
- Đọc và kiểm tra cả file trước; lỗi trả về mã ổn định kèm sheet, dòng, cột. Có một lỗi thì không ghi gì.
- `plan.py` (hàm thuần) tính thay đổi; xem trước và áp dụng dùng chung kết quả đó. Áp dụng gửi kèm `digest` của bản xem trước, khác thì từ chối (`line_file_changed`).
- Sheet có dữ liệu thay toàn bộ phần đó (chỉ mục `source='local'`; mục bỏ đi chuyển `active=0`, lịch sử giữ nguyên). Sheet vắng hoặc chỉ có tiêu đề: giữ nguyên, để một sheet trống không xóa sạch danh sách. Công nhân: nếu không dòng nào dành cho trạm này thì danh sách của trạm giữ nguyên.
- Ghi trong một giao dịch (`StationController.apply_line_file`). Từ chối khi đang có ca hoặc ca chờ phục hồi.
- Trạm đã ghép hub: chỉ nạp tên trạm, vị trí, tín hiệu, công nhân ghi rõ mã trạm đó.
- Hub (`hub/linefile.py`) ghi qua `HubStore.create_line`/`update_line`/`set_config` nên trạm kéo về như mọi sửa đổi khác: không có đường đồng bộ thứ ba. Hub chỉ giữ công nhân dùng chung cả chuyền. Tạo chuyền mới từ file: chỉ admin.
- **Một file cho mọi Pi, chọn trạm tại máy (2026-12-01):** nạp không nêu trạm thì chỉ nạp phần chung; cả file được giữ ở `meta.linefile_doc`; cờ `linefile_station_pending` chặn `start_shift` (`StationNotChosen`, banner trên màn hình) cho tới khi chọn trạm. Đổi trạm (`apply_station_change`, `plan_station(scope="station")`) chỉ đụng phần riêng của trạm: tên, vị trí, tín hiệu, danh sách công nhân (thay hết, kể cả rỗng); sản phẩm, ca, ngưỡng không bị ghi lại. Có xem trước và `digest` như nạp file. Nạp lại file mà không nêu trạm thì giữ trạm đang có nếu file còn trạm đó.
- Loại tín hiệu `giữ nguyên`: chỉ đổi vị trí. Trạm giả lập hoặc USB serial xuất ra loại này, để nạp lại không âm thầm đổi dây.
- `openpyxl` chỉ được import khi đọc hoặc ghi file: thiếu thư viện thì trạm vẫn đếm.

**Giới hạn:** file xuất từ một trạm chỉ chứa trạm đó (giữ file gốc của cả chuyền làm bản chính). Trạm lưu tên chuyền nhưng không dùng kiểu chuyền; kiểu chỉ có ý nghĩa ở hub.

## 6. Phục hồi mất điện

Mỗi thao tác ghi record **và** checkpoint trong **một transaction**; `heartbeat()` mỗi 5 s. Khi khởi động thấy ca `open`: hộp thoại **Tiếp tục ca / Kết thúc ca** (chưa đếm tín hiệu cho tới khi chọn). Tiếp tục: dựng lại engine từ checkpoint + log (giữ cả nhãn nhiễu, cycle đã hoàn tác, chế độ chờ đang mở); khoảng gián đoạn **không** tính. Kết thúc: đóng ca tại `last_seen_utc`, vẫn xuất CSV. Mốc monotonic không sống qua khởi động lại nên được đặt lại; chỉ số cộng dồn được giữ.

## 7. Giao diện và âm thanh

* **Hai chế độ cho màn vận hành**: **compact** (mặc định mỗi lần mở app) và **đầy đủ**; nút nhỏ ở thanh trên cùng chuyển qua lại (không lưu lựa chọn: lần mở sau lại compact). Compact chỉ áp dụng cho màn vận hành: màn chưa có ca, bắt đầu ca, kết thúc ca, cài đặt, tổng kết luôn dùng kiểu đầy đủ. Compact giữ **đủ mọi chỉ số** của bản đầy đủ (hero + thanh, 7 chỉ số, đồ thị có trần/sàn/nhiễu) nhưng nhãn ngắn hơn, bố cục dày: mỗi vị trí ~215 px cao ở 820 px rộng (2 vị trí ≈ 820×560), tự xếp 1 cột khi hẹp < 620 px, 2 vị trí cạnh nhau khi cửa sổ ≥ 1500 px. Chữ vẫn ≥ 12 px, nút ≥ 38 px.
* Cửa sổ tự đổi kích thước theo chế độ: UI báo `/api/v1/window/mode`; client cửa sổ (`launcher.py`) nhận trong nhịp tim và gọi `resize` (compact ≈ 820×(64+232×số vị trí), đầy đủ 1280×800).
* Chân hộp thoại (nút hành động) dính đáy, nội dung cuộn.

* Phong cách: mỗi panel **một hero** = thanh thời gian còn lại; thang chữ theo vai trò (sàn 12 px, giá trị lớn hơn nhãn); mỗi màu một nghĩa (xanh lá = đạt, cam = sắp hết giờ, đỏ = trễ/lỗi, xanh dương = tham chiếu/mục tiêu, hổ phách = chờ/bất thường, xanh da trời = giờ nghỉ); nút ≥ 48–56 px, không cần hover; cuộn không bao giờ che chữ; trạng thái viết bằng lời, không in mã thô.
* Thanh: đầy xanh lá → cam (≤ min(20 s, 40% tact)) → đỏ tươi (≤ min(5 s, 15% tact)) → hết giờ chưa có tín hiệu: **đỏ đậm đầy**, số giây **TRỄ** (+12 s) cỡ rất lớn.
* Panel tự ẩn bớt khi thấp (ẩn chú thích → ẩn hàng 2 → ẩn đồ thị) theo thứ tự "lịch sử trước, hero không bao giờ".
* Phím tắt: Space/Enter (Start), F2 (đổi sản phẩm), H (chờ), Tab (đổi vị trí), Esc (đóng); chế độ thử nghiệm: phím 1/2 giả lập tín hiệu.
* **Bíp** (WebAudio): vào cam → 1 bíp nhẹ; đỏ → 3 bíp nhanh lặp mỗi 2 s; trễ → 4 bíp cao lặp mỗi 3 s; im khi nghỉ/chờ/chưa chạy; nút loa tắt/bật (lưu theo trình duyệt). Autoplay: `AudioContext.resume()` ở cú chạm/phím đầu tiên (luôn có); Chromium kiosk thêm `--autoplay-policy=no-user-gesture-required`.

## 8. Cửa sổ always-on-top — kết quả và giới hạn

**Chưa thử trên Pi thật.** Từ tài liệu: Bookworm mặc định **Wayland (labwc)**; `sudo raspi-config → Advanced Options → Wayland → X11` đổi sang Openbox/X11 ([Raspberry Pi blog](https://www.raspberrypi.com/news/a-new-release-of-raspberry-pi-os/), [pimylifeup](https://pimylifeup.com/raspberry-pi-wayland-x11/)). pywebview có `on_top` đặt được lúc chạy ([API](https://sources.debian.org/src/python-pywebview/6.0%2Bdfsg-1/docs/guide/api.md)) nhưng chưa thấy xác nhận cho backend GTK. Theo hiểu biết (chưa kiểm chứng): Wayland cơ bản không cho client tự ghim; `wmctrl` chỉ dùng được trên X11.

**Đã thử trên Pi thật (Wayland/labwc, Chromium 130)**: cửa sổ `--app` hiển thị đúng, ảnh chụp bằng `grim`; không có `wmctrl` và là Wayland nên nút ghim mờ (đúng thiết kế); pywebview chưa thử (thiếu `gir1.2-webkit2-4.1` trên Pi dùng chung).

**Thiết kế**: client cửa sổ (`launcher.py`) mỗi giây gửi `{supported, on_top}` tới `/api/v1/window/client` và áp dụng `desired` trong phản hồi; nút ghim trên UI đặt `desired` qua `/api/v1/window/pin`. Không có client báo "ghim được" (trình duyệt thường, Wayland) → `pin_supported=false`, nút mờ kèm giải thích. Kiểm chứng ở Pi: (1) X11 + pywebview `on_top`, (2) dự phòng Chromium `--app` + `wmctrl`, (3) nếu bắt buộc ở Wayland: không ghim được.

## 9. Bảo mật và cài đặt

* Công nhân **không** cần mật khẩu: chọn sản phẩm, Start/Dừng, chờ, bắt đầu/kết thúc ca.
* Quản lý (`/api/v1/admin/*`, header `X-Admin-Token`): sản phẩm, profile ca (≤ 3 khoảng nghỉ), cảnh báo, sàn/trần, âm thanh, vị trí/kênh/chống nhiễu, nguyên nhân chờ, bố cục, **hoàn tác tín hiệu cuối**, **thêm thủ công**, lịch sử ca + tải CSV, đổi mật khẩu. **Backend kiểm tra token ở mọi lệnh** (test: token giả/thiếu/hết hạn → 401).
* Mật khẩu: scrypt + muối; mặc định `admin` **bắt buộc đổi** (token chỉ gọi được đổi mật khẩu cho tới khi đổi); sai 5 lần khóa 30 s; hết hạn sau 120 s không thao tác.
* Đổi số vị trí/ánh xạ kênh bị chặn khi có ca đang mở. Giá trị sai (sàn ≥ trần, …) bị từ chối và không đổi gì.

## 10. API v1 (cho trạm tập trung)

`/api/v1/...` (thêm `GET workers`, `POST/DELETE admin/workers`, `POST window/mode`), giờ ISO-8601 UTC, có `station_id`: `GET state | config | products | profiles | positions/{id}/chart | shifts/{id}/summary | events?after_seq=N`, `POST shift/start|end`, `recovery/resume|discard`, `positions/{id}/start|stop|hold/start|hold/end`, `window/pin|client`; WebSocket `/ws`. `events` đọc theo con trỏ `seq`. Thêm ở v0.2.0: `GET line/status`, `POST positions/{id}/worker`, `POST admin/line/pair|unpair`; ở hub (`/api/v1/hub/`): `pair`, `ingest`, `config` (cho trạm, header `X-Station-Id`/`X-Station-Token`) và `login`, `logout`, `password`, `me`, `users`, `lines`, `lines/{id}`, `lines/{id}/config`, `lines/{id}/pairing`, `stations/{id}`, `lines/{id}/report(.csv)` (cho leader, header `X-Hub-Token`). `/api/dev/*` chỉ khi `dev_mode`.

## 11. Quyết định thay bạn (trước đây là "câu hỏi mở") và giới hạn

Bạn cho phép tôi tự chọn; các lựa chọn dưới đây có thể đổi sau khi chạy thử:
1. Ca dùng chung cả Pi; múi giờ `Asia/Ho_Chi_Minh` (cấu hình được).
2. **Thêm thủ công** = +1 số lượng, không có tact, **không** reset đồng hồ (có tùy chọn tick "đồng thời đặt lại đồng hồ" trong màn Vận hành).
3. `idle` (đầu ca→Start đầu; Stop cuối→hết ca) tách khỏi `changeover`; tổng kết báo cả hai.
4. **Hoàn tác**: hủy cycle hợp lệ gần nhất; nếu thuộc run đang chạy thì gộp tact của nó vào chu kỳ hiện tại.
5. Chống nhiễu cứng so với tín hiệu **được nhận** gần nhất; Start và kết thúc chờ cũng là mốc.
6. Tín hiệu trong giờ nghỉ / khi chờ **bị bỏ**, không bù. Khi chưa có ca/đang chờ phục hồi: chỉ log hệ thống, không ghi DB.
7. **Chế độ chờ loại khỏi mục tiêu** (như changeover) và hiện riêng ở "thời gian dừng". Nếu muốn mục tiêu vẫn chạy trong lúc chờ để chênh lệch số lượng phản ánh tổn thất, đổi 1 chỗ trong `PositionEngine._accrue`.
8. Ca **không tự kết thúc**; mở quá 14 giờ thì hiện biểu ngữ nhắc.
9. "Chênh lệch tact" dựa trên **cycle công nhân** (đã loại bất thường). `% đạt tact` tính trên mọi cycle có tact, trừ cycle `short`.
10. "Tổng thời gian trễ" = Σ phần vượt tact của các cycle + phần vượt của chu kỳ dở bị bỏ khi Dừng/hết ca.
11. Bàn phím giả lập 1/2 bắt ở **trình duyệt** → `POST /api/dev/signal`.
12. Giao diện chỉ tiếng Việt (theo yêu cầu); chưa làm chế độ tối.
13. Danh sách công nhân là **theo vị trí** ở trạm độc lập (cùng một người ở nhiều vị trí: thêm ở từng vị trí); công nhân do chuyền phân phối dùng được ở mọi vị trí. Đổi người giữa ca không cần mật khẩu (ai cũng bấm được tại trạm; đã ghi lại thời điểm).
14. "Tên trạm" là tên hiển thị của Pi; `station_id` vẫn là mã kỹ thuật ổn định cho bộ thu thập trung tâm. Một trạm có 1–2 vị trí.
15. Compact luôn là mặc định khi mở app và **không** được nhớ qua lần mở sau (theo yêu cầu "mặc định khi mở app").
16. Dây chuyền (v0.2.0): hub là một trạm; sản lượng chuyền nối tiếp = trạm cuối; cấu hình do chuyền quản lý khóa ở trạm đã ghép; hub chỉ phục vụ LAN (không TLS; token ngẫu nhiên, mật khẩu scrypt); OEE **không có chất lượng** vì chưa đếm NG; không có andon và lệnh sản xuất (theo trả lời của chủ sở hữu).

Đã kiểm chứng trên Pi 400 (xem `docs/PI_TEST_REPORT.md`): Python 3.11, cạnh xuống GPIO thật qua lgpio, evdev + uinput + grab độc quyền, cả ứng dụng qua HTTP, hiệu năng, giao diện trên màn hình thật, **dây chuyền 3 trạm là 3 tiến trình trên một Pi** (ghép, khóa cài đặt, tắt/bật hub, báo cáo, đổi công nhân). Dây chuyền thật gồm nhiều Pi nối LAN **chưa thử** (mới thử trên localhost). **Chưa kiểm chứng**: pywebview/wmctrl (cần X11 và gói WebKit), WebAudio ra loa, cảm biến/cáp thật trong nhà máy, tự chạy sau khi khởi động lại Pi.

## 12. Chạy và kiểm thử

```
py -3.14 -m venv .venv && .venv\Scripts\python -m pip install -e .[web,dev]
.venv\Scripts\python -m pytest -q                       # ~25 s, không cần phần cứng
.venv\Scripts\python -m tactmon --config config/demo.yaml --db data/demo.db --sim-speed 30 --sim-start 11:44 --random-sim
.venv\Scripts\python scripts\screenshots.py             # chụp lại docs/screenshots
.venv\Scripts\python tools\line_demo.py --keep           # hub + 3 trạm, mỗi trạm một tiến trình (http://127.0.0.1:8800, admin / hub-admin-demo-1)
deploy\windows\deploy_to_pi.bat setup | test | verify all | verify line   # trên Raspberry Pi thật (xem docs/PI_TEST_REPORT.md)
```
Test bắt buộc theo đề: giờ nghỉ qua nửa đêm, đổi sản phẩm giữa ca, tín hiệu khi nghỉ/chưa Start, tín hiệu trễ, chống nhiễu, phục hồi sau khởi động lại; thêm: nhiễu/sàn/trần, chờ, mật khẩu/khóa/hết hạn, API, phục hồi giữa lúc chờ, ca ngẫu nhiên 8 giờ (số liệu màn hình = số tính lại từ log); dây chuyền: ghép/khóa/quyền, hộp thư đi (hub tắt rồi bật), chế độ flow vs independent, báo cáo khi ca còn mở khớp số của trạm, đổi công nhân, an toàn luồng.
