# Hướng dẫn & Nhật ký Vận hành Hermes Desktop trên Windows

> **Tài liệu tổng hợp:** Ghi chép chi tiết toàn bộ quá trình sao lưu, cập nhật upstream, cài đặt ứng dụng Hermes Desktop từ source, kết nối 9router, khắc phục lỗi xác thực 401 và đồng bộ dữ liệu (Skills, Plugins, Cron) từ môi trường Docker sang Desktop.

---

## 📌 1. Kiến trúc lưu trữ: Docker vs Desktop

Hermes Agent trên Windows quản lý 2 phân vùng dữ liệu khác nhau tùy theo môi trường chạy:

| Môi trường | Thư mục Home (`HERMES_HOME`) | Mục đích |
|---|---|---|
| **Hermes Docker** | `C:\Users\<User>\.hermes\` | Ánh xạ vào volume `/opt/data` trong container. Chứa sessions, `.env`, config của Docker bot (Zalo, Telegram, Cron...). |
| **Hermes Desktop** | `C:\Users\<User>\AppData\Local\hermes\` | Thư mục chuẩn của ứng dụng Desktop native và CLI host. Lưu trữ sessions và cấu hình của Desktop app. |
| **Source Code** | `D:\Antigravity\Hermes\` | Mã nguồn git, repo Hermes Agent, client desktop Electron/React (`apps/desktop`). |
| **Thư mục Backup** | `D:\Antigravity\Hermes-backup\<YYYY-MM-DD>\` | Nơi lưu trữ các bản snapshot dữ liệu trước các đợt nâng cấp lớn. |

---

## 💾 2. Quy trình Backup & Update Hermes Agent

### Bước 2.1: Sao lưu toàn diện (Full Backup)
Trước khi nâng cấp, toàn bộ dữ liệu được đóng gói vào `D:\Antigravity\Hermes-backup\<YYYY-MM-DD>\`:
* **`hermes-userdata.tar.gz` (~188–195 MB):** Chứa `.env`, `config.yaml`, cơ sở dữ liệu SQLite (`state.db`, `response_store.db`, `kanban.db`), custom skills, memories, plans (loại trừ các thư mục cache, temp và socket lock).
* **`hermes-repo.bundle` (~1.01 GB):** Toàn bộ lịch sử commit, tất cả các nhánh và mã nguồn của repo Hermes dưới dạng git bundle hoàn chỉnh.

### Bước 2.2: Đồng bộ bản cập nhật mới nhất từ Upstream
1. Lưu tạm các chỉnh sửa đang dở dang bằng `git stash`.
2. Kéo code mới nhất từ `upstream/main` (`NousResearch/hermes-agent`):
   ```bash
   git fetch upstream main
   git merge upstream/main
   ```
3. Xử lý xung đột tại [Dockerfile](file:///d:/Antigravity/Hermes/Dockerfile): Giữ nguyên đường dẫn `/command` cần thiết cho Docker trên Windows song song với các biến môi trường PATH mới của upstream.
4. Khôi phục lại các file đang làm việc dở dang bằng `git stash pop`.
5. Build lại image (nếu cần) và khởi động lại hệ thống Docker container:
   ```powershell
   docker compose build
   docker compose up -d
   ```

---

## 🖥️ 3. Cài đặt & Build Hermes Desktop từ Source

### 3.1. Yêu cầu & Dự toán dung lượng
* **Yêu cầu môi trường:** `. .\activate.ps1` (tự động cấp Node.js `v26.12.1` và `pnpm 12.15.0`), PowerShell.
* **Dung lượng tiêu tốn:**
  * Node modules (`pnpm` store) & build cache: ~800 MB – 1.2 GB.
  * Electron binary (v44.10.2): ~250 MB.
  * Bản build hoàn chỉnh: ~300 MB.
  * **Tổng cộng:** Khoảng **1.5 GB – 2 GB**.

### 3.2. Quá trình Cài đặt & Build
1. **Kích hoạt môi trường PM và cài đặt thư viện ở thư mục gốc:**
   *(Lưu ý: Bản mới của upstream yêu cầu dùng `pnpm 12.15.0` thông qua `activate.ps1`, không dùng `npm install` trực tiếp)*
   ```powershell
   cd D:\Antigravity\Hermes
   . .\activate.ps1
   pnpm install --frozen-lockfile
   ```
2. **Biên dịch Desktop Renderer & Electron Main:**
   ```powershell
   cd D:\Antigravity\Hermes\apps\desktop
   pnpm run build
   node scripts/bundle-electron-main.mjs --dev
   ```
3. **Shortcut khởi chạy Desktop:**
   Đã tạo shortcut **`Hermes Desktop`** ngoài màn hình máy tính (`Desktop`). Lệnh chạy ngầm chuẩn xác (trỏ tới `electron.exe` trong `.pnpm` store):
   ```cmd
   cmd.exe /c "start "" /d "D:\Antigravity\Hermes\apps\desktop" "D:\Antigravity\Hermes\node_modules\.pnpm\electron@44.10.2_supports-color@10.2.2\node_modules\electron\dist\electron.exe" "D:\Antigravity\Hermes\apps\desktop""
   ```

---

## 🔌 4. Cấu hình Kết nối 9router & Sửa lỗi 401

### 4.1. Thông số kết nối 9router trên Host Windows
* **Port 9router:** `20128` (chạy qua tiến trình Node.js trên máy).
* **API Key:** `sk-52322c0dd90d1c8a-2iry8g-ebb67c15` (Key `hermes-key` cấu hình trong `AppData\Roaming\9router\db.json`).
* **Endpoint Base URL:** `http://127.0.0.1:20128/v1` *(Lưu ý: Không dùng `host.docker.internal` vì Desktop chạy trực tiếp trên Windows, không phải bên trong container)*.
* **Model khuyến nghị:** `9router-combo`, `hermes-combo`, hoặc `claude-opus-4-6`.

### 4.2. Khắc phục lỗi "HTTP 401: Invalid API key"
* **Nguyên nhân:** Trong file `C:\Users\Desktop\AppData\Local\hermes\config.yaml`, mục `custom_providers` trước đó bị cấu hình nhầm giá trị của `api_key` thành chuỗi URL (`api_key: http://localhost:20128/v1`), dẫn đến header `Authorization` gửi sang 9router không hợp lệ.
* **Cách khắc phục:**
  1. Cập nhật lại giá trị key chính xác vào `config.yaml`:
     ```yaml
     model:
       default: 9router-combo
       provider: custom
       base_url: http://127.0.0.1:20128/v1
       api_mode: chat_completions
       api_key: sk-52322c0dd90d1c8a-2iry8g-ebb67c15

     custom_providers:
       - name: Local (localhost:20128)
         base_url: http://127.0.0.1:20128/v1
         api_key: sk-52322c0dd90d1c8a-2iry8g-ebb67c15
         model: 9router-combo
     ```
  2. Bổ sung `CUSTOM_API_KEY=sk-52322c0dd90d1c8a-2iry8g-ebb67c15` vào `C:\Users\Desktop\AppData\Local\hermes\.env`.
  3. Khởi động lại gateway:
     ```powershell
     hermes gateway restart
     ```

---

## 🔄 5. Đồng bộ Skills, Plugins & Cron từ Docker sang Desktop

Vì Docker dùng thư mục `C:\Users\Desktop\.hermes\` còn Desktop dùng `C:\Users\Desktop\AppData\Local\hermes\`, cần đồng bộ các thư mục chức năng:

### 5.1. Lệnh đồng bộ tự động (PowerShell)
```powershell
# 1. Đồng bộ Skills (cc, vietlott, news, xs, tvpl...)
robocopy "C:\Users\Desktop\.hermes\skills" "C:\Users\Desktop\AppData\Local\hermes\skills" /E /XC /XN /XO /NP /R:1 /W:1 /XD .git

# 2. Đồng bộ Plugins (zalo-platform, xsmb, kanban, memory, 40+ model providers...)
robocopy "C:\Users\Desktop\.hermes\plugins" "C:\Users\Desktop\AppData\Local\hermes\plugins" /E /XC /XN /XO /NP /R:1 /W:1 /XD .git __pycache__
```

### 5.2. Kết quả kiểm tra
* Lệnh `hermes skills list` trên Desktop nhận diện đầy đủ **85 skills** ở trạng thái `enabled`.
* Lệnh `hermes plugins list` nhận diện đầy đủ tất cả plugin tích hợp (`zalo-platform`, `xsmb`, `kanban`...).

### 5.3. Đồng bộ toàn bộ Cron Jobs & Tác vụ Lịch trình
Ngoài Skills và Plugins, Hermes lưu trữ tác vụ lập lịch (`cron`) tại `cron/jobs.json`, các kịch bản chạy tại `scripts/`, file mẫu báo cáo và file đính kèm công văn tại `cron/`:

#### Lệnh đồng bộ tự động sang Desktop:
```powershell
# 1. Đồng bộ kịch bản thực thi cron (scripts)
robocopy "C:\Users\Desktop\.hermes\scripts" "C:\Users\Desktop\AppData\Local\hermes\scripts" /E /XC /XN /XO /NP /R:1 /W:1 /XD .git __pycache__

# 2. Đồng bộ đính kèm công văn và thư mục output của cron
robocopy "C:\Users\Desktop\.hermes\cron\cong-van-den" "C:\Users\Desktop\AppData\Local\hermes\cron\cong-van-den" /E /XC /XN /XO /NP /R:1 /W:1
robocopy "C:\Users\Desktop\.hermes\cron\cong-van-di" "C:\Users\Desktop\AppData\Local\hermes\cron\cong-van-di" /E /XC /XN /XO /NP /R:1 /W:1
robocopy "C:\Users\Desktop\.hermes\cron\output" "C:\Users\Desktop\AppData\Local\hermes\cron\output" /E /XC /XN /XO /NP /R:1 /W:1

# 3. Đồng bộ template báo cáo
Copy-Item "C:\Users\Desktop\.hermes\cron\CRON_REPORT_TEMPLATE.md" "C:\Users\Desktop\AppData\Local\hermes\cron\CRON_REPORT_TEMPLATE.md" -Force
```

Sau khi đồng bộ, lệnh `hermes cron list` trên Desktop hiển thị đầy đủ tất cả các tác vụ:
* **Công văn:** Quét công văn đến/đi, Báo cáo tuần/tháng, Kiểm tra quá hạn, Dự thảo văn bản F9.
* **Đời sống & Tin tức:** Giá xăng vàng tỷ giá sáng, Thời khóa biểu sáng/tối (TKB), Postcard tối Bi Bống.
* **Xổ số:** XSMB hôm nay (kết quả & dự đoán LSTM/Pascal), KQ Vietlott Mega 6/45.
* **Bản tin AI:** Tin AI hot 7h/8h30 sáng, Bản tin sáng Zalo.

---

## 🚀 6. Hướng dẫn khởi động hàng ngày

1. Đảm bảo **9router** đang chạy tại cổng `20128`.
2. Mở ứng dụng **Hermes Desktop** bằng cách nhấp đúp vào biểu tượng trên Desktop (hoặc chạy từ PowerShell / CMD).
3. Chat bình thường trực tiếp trên giao diện cửa sổ trực quan. Mọi tin nhắn sẽ được gateway local xử lý và gửi sang 9router với đầy đủ reasoning stream.
