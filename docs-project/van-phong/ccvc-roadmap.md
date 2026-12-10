# Lộ trình phát triển Skill Công chức (`/cc`)

Tài liệu theo dõi tiến độ các nghiệp vụ tự động hóa trên `congchuc.quangninh.gov.vn`.

## Đã hoàn thành
- [x] Văn bản đến (`tabid=1126`): `list`, `list web`, `end`, `end all` (Native Bulk End), `tai`, `tomtat`
- [x] Soạn thảo & hiệu đính chuẩn NĐ30: `duthao`, `hieudinh`, `sualoi`
- [x] Văn bản đi (`tabid=1121`): `vbdi`, `theodoi`
- [x] Nhập văn bản dự thảo tự động (`tabid=1119`): chuyển `.docx` → `.pdf`, tự nhận diện loại văn bản (`Công văn`, `Quyết định`, ...), trích xuất `Ngày tháng văn bản` (đủ / thiếu một phần / trống), gợi ý `Trích yếu`, tải PDF lên `RadAsyncUpload`, chốt an toàn `--save`
- [x] Chuyển văn bản dự thảo (`tabid=1119` & `tabid=1307` → `VBDen_Chuyen`): xác nhận `radconfirm`, chọn tab `Người nhận`, cache phòng ban/nhân sự theo từng đơn vị (`recipients_cache.json`), khớp tên không dấu, chọn vai trò (`chutri`, `phoihop`, `thongbao`), chốt an toàn `--confirm-chuyen`

---

## Nhóm 1 — Quản lý & theo dõi dự thảo ở `tabid=1307` (Sổ văn bản cá nhân)
- [x] Liệt kê dự thảo đang xử lý (`--list-drafts`): quét bảng `grdChuaXuLy` trên `tabid=1307` (mã tài liệu, người soạn, đơn vị, trích yếu, ngày văn bản)
- [x] Xem quá trình xử lý (`--quy-trinh --ma-tai-lieu "..."`): đọc lịch sử luân chuyển / người đang giữ văn bản từ `btnQuyTrinh` trên `tabid=1307`
- [x] Sửa dự thảo nháp (`--update-draft <file> --ma-tai-lieu "..."`): cập nhật lại file PDF / trích yếu / ngày tháng / loại văn bản trên `tabid=1307` và bấm `Ghi lại` (`--save`)
- [x] Hủy dự thảo nháp (`--cancel-draft --ma-tai-lieu "..."`): mở dự thảo trên `tabid=1307`, bấm `Huỷ` (`btnHuy`) kèm chốt an toàn `--confirm-cancel`
- [x] Viết unit test cho Nhóm 1 trong `tests/skills/test_cc_skill.py` và kiểm thử thực tế trên cổng

---

## Nhóm 2 — Nâng cấp bước `Chuyển` & `Nhập dự thảo`
- [x] Hỗ trợ chuyển nhiều người / nhiều vai trò cùng lúc (`--phoihop` nhiều người, `--thongbao` nhiều người) trên `VBDen_Chuyen`
- [x] Hỗ trợ điền cột `Bút phê xử lý` (`--but-phe "..."`) khi chuyển văn bản dự thảo
- [x] Liên kết văn bản đến (`AutoLienKetVanBan_Input`, `addDSVanBanLienKet`) khi dự thảo trả lời công văn đến
- [x] Tùy chọn điền `Người ký` (`ddlNguoiKy_Input`), `Độ khẩn` (`ddlDoKhan_Input`), và đính kèm `Tệp nội dung phiếu trình` (`radAsyncUploadPTfile0`)

---

## Nhóm 3 — Chuẩn hóa `/cc chuyen` cho Văn bản đến
- [x] Mở lệnh `/cc chuyen <số> ...` chính thức trong `SKILL.md` và `congchuc_action.py`
- [x] Dùng chung `recipients_cache.json` và hàm khớp tên không dấu với `congchuc_vbdi_nhap.py`

---

## Nhóm 4 — Thống kê & Báo cáo Văn bản đi
- [ ] Khảo sát và tích hợp `Báo cáo văn bản đi` (`tabid=1117`)
- [ ] Khảo sát và tích hợp `Thống kê văn bản đi` (`tabid=1122`) vào `congchuc_report.py`
