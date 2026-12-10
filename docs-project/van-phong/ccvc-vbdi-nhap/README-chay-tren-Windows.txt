NHẬP VĂN BẢN ĐI BẰNG CODE — CHẠY TRÊN MÁY WINDOWS
=====================================================
Thư mục này chứa code nhập văn bản đi lên cổng công chức
(đã kiểm chứng trên máy Muse là code KHÔNG chạy được ở đó vì
trình duyệt của code không ra được mạng — phải chạy trên máy
Windows này, nơi có mạng trực tiếp, Node và Word sẵn).

File trong thư mục:
- vbdi_nhap_auto.mjs .... code chính (Node.js + Playwright)
- docx_to_pdf.ps1 ....... chuyển Word sang PDF bằng Word có sẵn
- vbdi_nhap_auto.py ..... bản Python (để tham khảo; máy này chưa
                          có Python nên chưa chạy được bản này)
- vbdi_nhap.py .......... script chuẩn bị file bản Python (tham khảo)
- package.json .......... khai báo thư viện playwright (đã cài sẵn
                          nếu thấy thư mục node_modules)

CÀI ĐẶT 1 LẦN (đã làm sẵn phần lớn, chỉ kiểm tra lại):
1. Mở PowerShell trong thư mục này.
2. Chạy:  npm install
   Rồi:   npx playwright install chromium

CHẠY THỬ — KHÔNG GHI GÌ CẢ (nên chạy lần này trước):
  Mở PowerShell TRỰC TIẾP trên màn hình máy tính (không chạy qua SSH
  hay cửa sổ lệnh ẩn — bước chuyển Word sang PDF cần Word mở được
  file, mà qua phiên ẩn Word không mở được file).
  node vbdi_nhap_auto.mjs "C:\duong\dan\du-thao.docx" --trich-yeu "V/v ..." --headed
- Đóng file Word đó trước khi chạy.
- Lần đầu: cửa sổ trình duyệt mở ra, anh tự đăng nhập cổng công chức
  trong cửa sổ đó (code không cầm mật khẩu). Code chờ tối đa 10 phút.
- Code sẽ: chọn đơn vị Bệnh viện Sản nhi Quảng Ninh, mở trang Nhập
  văn bản dự thảo, chọn Công văn, điền trích yếu, tải file PDF lên,
  rồi DỪNG ở bản xem trước để anh kiểm tra. Chưa bấm Ghi lại.

CHẠY THẬT — BẤM GHI LẠI:
  Thêm cờ --save vào cuối lệnh trên. Code chỉ bấm "Ghi lại" 1 lần,
  rồi chờ thông báo "Thêm mới thành công" và báo lại mã tài liệu.

LƯU Ý:
- Mã tài liệu và ngày tháng văn bản là trang tự điền sẵn — code giữ
  nguyên, không tự sửa.
- Sau khi đăng nhập lại, ô đơn vị hay mặc định về "Sở Y tế" — code
  sẽ tự chọn lại Bệnh viện Sản nhi Quảng Ninh, nhưng anh vẫn nên
  nhìn lại ô đơn vị trước khi chạy với --save.
- Nếu gặp lỗi, copy toàn bộ chữ trong cửa sổ PowerShell gửi cho Muse.
