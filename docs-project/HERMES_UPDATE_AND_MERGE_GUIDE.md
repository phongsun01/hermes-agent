# Hướng dẫn Update Hermes Agent từ Upstream & Merge Phần Custom

> **Mục đích:** Ghi chép quy trình chuẩn để cập nhật `hermes-agent` lên phiên bản mới nhất từ `upstream/main` (`NousResearch/hermes-agent`), hợp nhất (merge) an toàn với các phần custom trên máy, rebuild Docker trên Windows và kiểm tra vận hành.

---

## 📌 1. Tổng quan các thành phần Custom cần bảo vệ khi Merge

Khi đồng bộ từ `upstream/main` về nhánh `main` local, cần chú ý giữ nguyên các phần đã tùy biến trên máy:

| Thành phần / File | Nội dung Custom trên máy | Lưu ý khi Merge |
|---|---|---|
| `docker-compose.yml` | Cấu hình port `8642`, `API_SERVER_HOST/KEY`, `TZ=Asia/Ho_Chi_Minh`, các biến môi trường `ZALO_*` | Giữ nguyên cấu hình dịch vụ đang chạy, chỉ gộp thêm các biến/chú thích mới của upstream (như `GOOGLE_CHAT_*`). |
| `Dockerfile` | Giữ `/command` trong `ENV PATH` cho s6-overlay trên Docker Windows | Nếu conflict `ENV PATH`, giữ `/command:` ở đầu và giữ các lệnh `COPY` mới của upstream. |
| `tools/toolsets.py` *(trước đây là `toolsets.py`)* | Thêm 3 custom core tools: `"get_xsmb"`, `"predict_xsmb"`, `"get_tkb"` trong `_HERMES_CORE_TOOLS` | Upstream đã chuyển `toolsets.py` thành file shim và dời code chính sang `tools/toolsets.py`. Cần nhận shim của upstream cho `toolsets.py` (`git checkout --theirs toolsets.py`) và thêm 3 tool trên vào `tools/toolsets.py`. |
| `plugins/platforms/telegram/adapter.py` | Tích hợp menu inline Vietlott (`"v1|vl|"`, `_handle_vietlott_callback`, `_intercept_vietlott_command`) | Chú ý format tuple callback mới của upstream có thêm cờ `needs_card`: `("v1|vl|", self._handle_vietlott_callback, False)`. |
| `skills/` & `docs-project/` | Các skill nội bộ (`cc`, `msc`, `vietlott`, `xs`...) và tài liệu dự án | Nên `git stash` trước khi merge và `git stash pop` lại sau khi merge xong. |

---

## 💾 2. Bước 1: Backup Full Hermes trước khi Update

Thực hiện theo [HERMES_BACKUP_AND_RESTORE_GUIDE.md](file:///D:/Antigravity/Hermes/docs-project/HERMES_BACKUP_AND_RESTORE_GUIDE.md) (sử dụng `tar` và `git bundle` trên Windows để tránh lỗi đường dẫn dài của `Compress-Archive`):

```powershell
# 1. Dừng các container để đảm bảo SQLite DB nhất quán
cd D:\Antigravity\Hermes
docker compose down

# 2. Tạo thư mục backup theo ngày & nhánh git dự phòng
$Date = Get-Date -Format "yyyy-MM-dd"
$BackupDir = "D:\Antigravity\Hermes-backup\$Date"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
git branch "backup-before-update-$Date" -f

# 3. Xóa socket cũ nếu còn sót lại và nén .hermes userdata (loại trừ cache/temp)
Remove-Item "$env:USERPROFILE\.hermes\gateway.sock" -Force -ErrorAction SilentlyContinue
tar -czf "$BackupDir/hermes-userdata.tar.gz" -C "$env:USERPROFILE" `
  --exclude=".cache" --exclude="cache" --exclude="home" --exclude="backups" `
  --exclude="installs" --exclude="audio_cache" --exclude="image_cache" `
  --exclude="runtime" --exclude="sandboxes" --exclude="*.sock" --exclude="*.lock" ".hermes"

# 4. Đóng gói toàn bộ repo git & lịch sử commit
git bundle create "$BackupDir\hermes-repo.bundle" --all
```

---

## 🔄 3. Bước 2: Fetch & Merge từ Upstream

### 3.1. Lưu tạm thay đổi đang làm dở (WIP) và kéo upstream
```powershell
git stash push -m "WIP before upstream merge"
git fetch upstream main
git merge upstream/main -m "Merge upstream/main into main"
```

### 3.2. Xử lý xung đột (Merge Conflicts)
Nếu có conflict (thường gặp tại `docker-compose.yml`, `toolsets.py`, `plugins/platforms/telegram/adapter.py`):
1. Kiểm tra danh sách file conflict:
   ```powershell
   git diff --name-only --diff-filter=U
   ```
2. Xử lý từng file theo bảng ở **Mục 1** (đối với `toolsets.py`, chạy `git checkout --theirs toolsets.py` rồi bổ sung `"get_xsmb", "predict_xsmb", "get_tkb"` vào `_HERMES_CORE_TOOLS` trong `tools/toolsets.py`).
3. Đánh dấu đã xử lý xong:
   ```powershell
   git add <các_file_đã_sửa>
   ```

### 3.3. Hoàn tất Merge Commit & Khôi phục WIP
> [!NOTE]
> Trên Windows, hook `pre-commit` của `lefthook` có thể báo lỗi cú pháp shell (`-u: -c: line 2: unexpected EOF...`). Nếu gặp lỗi này khi commit merge, dùng cờ `--no-verify` để hoàn tất merge commit, sau đó mới `git stash pop`.

```powershell
git commit --no-verify -m "Merge upstream/main: resolve conflicts and keep local customizations"
git stash pop
```

---

## 🐳 4. Bước 3: Rebuild & Khởi động lại Docker

```powershell
cd D:\Antigravity\Hermes
docker compose build
docker compose up -d
```

> [!TIP]
> Nếu gặp lỗi trong quá trình build hoặc chạy container trên Windows (lỗi CRLF `entrypoint.sh: No such file or directory`, lỗi mạng `unexpected EOF`, lỗi Dashboard `localhost:9119`), xem hướng dẫn xử lý chi tiết tại [docker-windows-setup-fixes.md](file:///D:/Antigravity/Hermes/docs-project/docker-windows-setup-fixes.md).

---

## ✅ 5. Bước 4: Kiểm tra sau Nâng cấp

```powershell
# Kiểm tra các container đang Up
docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

# Kiểm tra phiên bản Python & SDK mới trong container
docker exec hermes hermes --version

# Kiểm tra log khởi động gateway không có lỗi
docker logs hermes --tail 20
```

### Nhật ký lần nâng cấp gần nhất (`2026-12-09`)
* **Backup:** `D:\Antigravity\Hermes-backup\2026-12-09\` (`hermes-userdata.tar.gz` ~194.5 MB, `hermes-repo.bundle` ~1.02 GB) và nhánh git `backup-before-update-2026-12-09`.
* **Merge:** Từ `upstream/main` (`84447581ed`) vào `main` (`4d45beaf0e`); đã xử lý xung đột `docker-compose.yml`, `toolsets.py` → `tools/toolsets.py`, `plugins/platforms/telegram/adapter.py` và khôi phục nguyên vẹn phần WIP `skills/productivity/msc/`.
* **Docker Build & Runtime:** Build thành công không lỗi (`Image hermes-agent Built`), cả 3 container (`hermes`, `hermes-dashboard`, `lightrag`) khởi động `Up` ổn định với Python `3.14.9` và OpenAI SDK `2.54.0`.
