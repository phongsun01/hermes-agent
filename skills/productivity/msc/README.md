# MSC — Vietnamese Public Procurement (Mua Sắm Công)

Bộ công cụ & Skill AI độc lập phục vụ tra cứu dữ liệu Hệ thống Mạng đấu thầu Quốc gia (Mua Sắm Công - [muasamcong.mof.gov.vn](https://muasamcong.mof.gov.vn)).

> [!NOTE]
> Kỹ năng này hoạt động **hoàn toàn độc lập**, không có phụ thuộc vào bất kỳ hệ thống hay skill công chức nào khác.

---

## ✨ Tính năng chính

- 🔍 **Tra cứu Thông báo mời thầu (TBMT):** Theo tên đơn vị hoặc theo mã số thông báo `IB...`.
- 📋 **Tra cứu Kế hoạch lựa chọn nhà thầu (KHLCNT):** Theo đơn vị hoặc theo mã kế hoạch `PL...`.
- 🏷️ **Tra cứu Giá dự thầu & Danh mục hàng hóa:** Theo từ khóa hoặc batch nhiều từ khóa (`hanghoa`, `thietbi`, `generic`, `bietduoc`, `thuocduoclieu`, `duoclieu`, `vithuoc`).
- 📁 **Xuất Báo cáo Markdown tự động:** Batch export chi tiết gói thầu kèm bảng phân tích.
- 📌 **Theo dõi Đơn vị (Watchlist):** Quản lý danh sách đơn vị quan tâm, tự động prefetch và đồng bộ thông báo mới nhất.
- 🔑 **Tự động trích xuất Token / Cookie:** Công cụ headless Playwright và dịch vụ token FastAPI để cấp token cho Docker / Background jobs.
- 📱 **Hỗ trợ Menu Trực quan:** Render inline buttons cho Telegram bot, Zalo bot và CLI.

---

## 🚀 Cài đặt & Chuẩn bị môi trường

### 1. Yêu cầu hệ thống
- Python 3.10+
- Google Chrome (dành cho bước lấy profile phiên lần đầu)
- Cài đặt thư viện:
```bash
pip install playwright fastapi uvicorn requests
playwright install chromium
```

### 2. Cấu hình biến môi trường
Tạo file `.env` từ `.env.example`:
```env
MSC_SESSION_TOKEN=03AFcWeA...
MSC_COOKIE=JSESSIONID=...; COOKIE_SUPPORT=true; GUEST_LANGUAGE_ID=vi_VN
```
> Chi tiết cách lấy token và cookie: xem tài liệu [`token_cookie_guide.md`](./token_cookie_guide.md).

---

## 🔑 Quản lý Phiên & Token Độc Lập

1. **Đăng nhập Chrome lần đầu để tạo Profile:**
   ```bash
   python scripts/msc_login_setup.py
   ```
   *(Trình duyệt Chrome sẽ mở ra, bạn đăng nhập tài khoản Mua Sắm Công rồi nhấn Enter tại terminal để lưu profile bền vững vào `~/.hermes/msc_profile`).*

2. **Trích xuất Token tự động (Headless):**
   ```bash
   python scripts/msc_get_tokens.py --raw
   ```

3. **Khởi chạy Dịch vụ Token Service (FastAPI):**
   ```bash
   python -m uvicorn scripts.msc_token_service:app --host 0.0.0.0 --port 8789
   ```

---

## 💻 Cách sử dụng

### Chạy qua router
```bash
# Kiểm tra trạng thái token & kết nối
python lib/msc_mvp_router.py "/msc_status"

# Tra cứu thông báo mời thầu
python lib/msc_mvp_router.py "msc tbmt 5 Bệnh viện Bạch Mai"

# Tra cứu mã thông báo mời thầu cụ thể
python lib/msc_mvp_router.py "msc tbmt IB2500281578"

# Tra cứu kế hoạch lựa chọn nhà thầu
python lib/msc_mvp_router.py "msc kh 3 Bệnh viện"

# Tra cứu danh mục hàng hóa / thiết bị y tế
python lib/msc_mvp_router.py "msc thietbi máy siêu âm"

# Xuất báo cáo Markdown
python lib/msc_mvp_router.py "msc exp IB2500281578 PL2500012345"
```

### Quản lý Watchlist
```bash
python scripts/watchlist/msc_watchlist_skill_bridge.py "/fl list"
python scripts/watchlist/msc_watchlist_skill_bridge.py "/fl add <mã_đơn_vị> [tên_đơn_vị]"
python scripts/watchlist/msc_watchlist_skill_bridge.py "/fl latest 10"
```

---

## 📂 Cấu trúc Repository

```text
.
├── README.md                         # Hướng dẫn tổng quan
├── SKILL.md                          # Đặc tả skill theo chuẩn Hermes Agent
├── manifest.json.ref                 # Manifest tham chiếu
├── token_cookie_guide.md             # Kỹ thuật trích xuất token & cookie
├── .env.example                      # File mẫu biến môi trường
├── data/
│   └── msc.sqlite3                   # Database cache & watchlist
├── lib/
│   ├── inline_menu_payload.py        # Cấu trúc menu nút bấm
│   ├── msc_mvp_router.py             # Router chính điều phối lệnh
│   └── msc_tool/                     # Package điều phối, render và schema
├── references/
│   └── token_cookie_guide.md
└── scripts/
    ├── msc_login_setup.py            # [Setup] Đăng nhập lưu Chrome profile
    ├── msc_get_tokens.py             # [Token] Trích xuất token tự động
    ├── msc_token_service.py          # [Service] FastAPI server cấp token
    ├── msc_bid_pricing_search.py     # Tra cứu giá dự thầu theo danh mục
    ├── msc_tbmt_precise.py           # Tra cứu TBMT
    ├── msc_tbmt_detail.py            # Chi tiết TBMT
    ├── msc_tbmt_md.py                # Render TBMT sang Markdown
    ├── msc_kh_precise.py             # Tra cứu KHLCNT
    ├── msc_khlcnt_detail.py          # Chi tiết KHLCNT
    ├── msc_khlcnt_md.py              # Render KHLCNT sang Markdown
    ├── msc_ib_lookup.py              # Tra cứu mã IB
    ├── msc_pl_lookup.py              # Tra cứu mã PL
    ├── msc_unit_resolve.py           # Phân giải đơn vị mời thầu
    ├── msc_hidden_api_counts.py      # Thống kê số lượng thông báo
    ├── msc_hidden_api_daily_report.py
    ├── msc_hidden_api_list.py
    ├── msc_exp_unified.py            # Batch export KHLCNT/TBMT
    ├── msc_follow.py                 # Module theo dõi đơn vị
    ├── telegram_menu_bridge.py       # Cầu nối Telegram
    └── watchlist/                    # Quản lý Watchlist
```

---

## 📄 License
MIT License.
