---
name: msc
description: "Vietnamese public procurement (Mua Sắm Công): search, tender announcements, procurement plans via MSC API"
version: 1.1.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
prerequisites:
  env_vars: [MSC_SESSION_TOKEN]
  commands: [python3, curl]
metadata:
  hermes:
    tags: [MSC, Procurement, Vietnam, Government, Bidding, API]
    homepage: https://muasamcong.mof.gov.vn
---

# MSC — Vietnamese Public Procurement (Mua Sắm Công)

> [!NOTE]
> **Độc lập hoàn toàn:** Skill `msc` (/msc) là kỹ năng độc lập chuyên biệt phục vụ tra cứu Hệ thống Mạng đấu thầu Quốc gia (Mua Sắm Công - `https://muasamcong.mof.gov.vn`), **hoàn toàn không có liên quan hay phụ thuộc vào skill công chức (/cc)**.

## Mục tiêu
Chuẩn hóa bộ công cụ tra cứu thông tin đấu thầu công tại Việt Nam: parse lệnh slash command `/msc`, điều phối qua `msc_mvp_router.py`, trả kết quả JSON/Markdown chính xác, trích xuất token/cookie tự động và fail-fast khi phiên đăng nhập hết hạn.

---

## 1. Khi nào dùng
- Chạy lệnh menu trực quan: `/mscmenu` hoặc `/menu msc` (hỗ trợ inline keyboard Telegram/Zalo).
- Tra cứu danh mục hàng hóa / gói thầu: `msc <tab> <từ khóa>` (tab: `hanghoa`, `thietbi`, `generic`, `bietduoc`, `thuocduoclieu`, `duoclieu`, `vithuoc`).
- Tra cứu batch nhiều từ khóa: `msc <tab> "hàng hóa 1", "hàng hóa 2"; "hàng hóa 3"`.
- Tra cứu thông báo mời thầu (TBMT):
  - Theo đơn vị: `msc tbmt <n> <tên/mã đơn vị>` (ví dụ: `msc tbmt 5 bệnh viện`)
  - Theo mã TBMT: `msc tbmt <mã_IB>` (ví dụ: `msc tbmt IB2500281578`)
- Tra cứu kế hoạch lựa chọn nhà thầu (KHLCNT):
  - Theo đơn vị: `msc kh <n> <tên/mã đơn vị>`
  - Theo mã KHLCNT: `msc kh <mã_PL>` (ví dụ: `msc kh PL2500012345`)
- Quản lý danh sách theo dõi (Watchlist): `msc fl <action>` (`list`, `add`, `remove`, `latest`, `export`).
- Xuất báo cáo Markdown chi tiết: `msc exp <PL...|IB...> [PL...|IB...]` (thêm `--skip-invalid` nếu cần).
- Kiểm tra trạng thái token & kết nối: `msc status` hoặc `/msc_status`.

---

## 2. Quản lý Phiên & Token Độc Lập

API Mua Sắm Công yêu cầu xác thực bằng `MSC_SESSION_TOKEN` (reCAPTCHA Enterprise / Session Token) và `MSC_COOKIE`. Toàn bộ công cụ quản lý token nằm ngay trong thư mục `scripts/`:

### 2.1 Các script xác thực:
1. **`scripts/msc_login_setup.py`** (Chạy 1 lần ban đầu):
   - Mở trình duyệt Chrome giao diện thật (headful) để đăng nhập tài khoản Mua Sắm Công.
   - Lưu trữ phiên đăng nhập bền vững vào thư mục profile: `~/.hermes/msc_profile`.
   ```bash
   py scripts/msc_login_setup.py
   ```

2. **`scripts/msc_get_tokens.py`**:
   - Khởi động Playwright chế độ headless tái sử dụng profile đã đăng nhập, tự động kích hoạt Keycloak SSO re-auth và trích xuất 3 token: `bearer_token`, `jsessionid`, `csrf_token`.
   ```bash
   py scripts/msc_get_tokens.py --raw
   ```

3. **`scripts/msc_token_service.py`**:
   - Dịch vụ FastAPI (cổng 8789) chạy nền trên host Windows/Linux.
   - Cung cấp endpoint `GET /msc/tokens` cho Docker containers hoặc các agent khác gọi lấy token định kỳ mà không lo xung đột lock trình duyệt.
   ```bash
   py -m uvicorn scripts.msc_token_service:app --host 0.0.0.0 --port 8789
   ```

4. **Tài liệu chi tiết:**
   - Xem tài liệu hướng dẫn đầy đủ tại [`references/token_cookie_guide.md`](file:///d:/Antigravity/Hermes/skills/productivity/msc/references/token_cookie_guide.md).

---

## 3. Cách chạy Lệnh

```bash
# Chạy từ thư mục skill (skills/productivity/msc/)
py lib/msc_mvp_router.py "/msc_status"
py lib/msc_mvp_router.py "msc tbmt 5 Bệnh viện Bạch Mai"

# Chạy từ root hermes-agent
py skills/productivity/msc/lib/msc_mvp_router.py "msc kh 3 Bệnh viện"
```

---

## 4. Cấu trúc Thư mục

```text
msc/
├── SKILL.md                          # Tài liệu & định nghĩa skill
├── manifest.json.ref                 # Manifest tham chiếu
├── token_cookie_guide.md             # Hướng dẫn chi tiết token & cookie
├── data/
│   └── msc.sqlite3                   # Database cache & watchlist
├── lib/
│   ├── inline_menu_payload.py        # Cấu trúc inline buttons cho Telegram/Zalo
│   ├── msc_mvp_router.py             # Router chính xử lý query & slash commands
│   └── msc_tool/                     # Package dispatcher, renderer, schema
│       ├── dispatcher.py
│       ├── renderer.py
│       ├── router.py
│       └── schema.py
├── references/
│   └── token_cookie_guide.md         # Bản sao tài liệu kỹ thuật
└── scripts/
    ├── msc_login_setup.py            # [Setup] Đăng nhập lưu Chrome profile
    ├── msc_get_tokens.py             # [Token] Trích xuất tự động headless token
    ├── msc_token_service.py          # [Service] FastAPI server cấp token
    ├── msc_bid_pricing_search.py     # Tra cứu giá dự thầu theo tab
    ├── msc_tbmt_precise.py           # Tra cứu thông báo mời thầu (TBMT)
    ├── msc_tbmt_detail.py            # Chi tiết thông báo mời thầu
    ├── msc_tbmt_md.py                # Render TBMT ra Markdown
    ├── msc_kh_precise.py             # Tra cứu kế hoạch lựa chọn nhà thầu (KHLCNT)
    ├── msc_khlcnt_detail.py          # Chi tiết kế hoạch lựa chọn nhà thầu
    ├── msc_khlcnt_md.py              # Render KHLCNT ra Markdown
    ├── msc_ib_lookup.py              # Lookup mã thông báo (IB)
    ├── msc_pl_lookup.py              # Lookup mã kế hoạch (PL)
    ├── msc_unit_resolve.py           # Phân giải tên đơn vị ra mã bên mời thầu
    ├── msc_hidden_api_counts.py      # Đếm số lượng thông báo trong ngày
    ├── msc_hidden_api_daily_report.py
    ├── msc_hidden_api_list.py
    ├── msc_exp_unified.py            # Batch export KHLCNT/TBMT ra file
    ├── msc_follow.py                 # Điều khiển theo dõi đơn vị
    ├── telegram_menu_bridge.py       # Cầu nối menu Telegram
    └── watchlist/                    # Quản lý watchlist đơn vị
        ├── msc_watchlist_manage.py
        ├── msc_watchlist_latest_tbmt.py
        ├── msc_watchlist_export.py
        ├── msc_watchlist_prefetch.py
        ├── msc_watchlist_publish_telegram.py
        ├── msc_watchlist_publish_zalo.py
        └── msc_watchlist_skill_bridge.py
```

---

## 5. Quy tắc An toàn
- Không can thiệp trái phép vào hệ thống Mua Sắm Công.
- Chỉ đọc các dữ liệu công khai trên cổng theo quy định của pháp luật.
- Bảo mật thông tin token và cookie phiên, không ghi token raw vào file log chung.
