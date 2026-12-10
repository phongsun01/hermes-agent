#!/usr/bin/env python3
"""Nhập văn bản đi bằng CODE (Playwright) — phương án 1 của /cc vbdi-nhap.

Luồng: file Word (.docx) -> PDF -> mở trang Nhập văn bản dự thảo
(tabid 1119) -> chọn loại Công văn -> điền trích yếu -> tải PDF lên ô
"Tệp nội dung dự thảo" -> bấm "Ghi lại".

    python3 vbdi_nhap_auto.py <du-thao.docx> --trich-yeu "..." [--save]

QUAN TRỌNG — ĐĂNG NHẬP:
  Script KHÔNG cầm mật khẩu, KHÔNG đọc file .env, KHÔNG có tham số
  mật khẩu. Đăng nhập là bước thủ công duy nhất, làm 1 lần rồi hồ sơ
  trình duyệt (profile) sẽ nhớ phiên cho các lần sau:
    * Chạy lần đầu với --headed trên máy có màn hình, script mở trang
      đăng nhập và chờ (mặc định 10 phút) để người dùng tự đăng nhập
      trong cửa sổ đó, rồi script làm tiếp.
    * GIỚI HẠN ĐÃ KIỂM CHỨNG trên máy Muse (09/12/2026): Chromium của
      Playwright KHÔNG ra được internet qua proxy của máy Muse —
      curl thì mở được example.com (200) và congchuc (302), còn
      Chromium báo ERR_TUNNEL_CONNECTION_FAILED với cả example.com
      lẫn congchuc, thử cả headless-shell lẫn Chromium đầy đủ, cả
      có và không có auth proxy. Vì vậy script này KHÔNG chạy được
      trên máy Muse; cách chạy thật là trên máy Windows của người
      dùng (pip install playwright; playwright install chromium;
      chạy với --headed, đăng nhập tay 1 lần, hồ sơ profile sẽ nhớ
      phiên). Xem vbdi-nhap.md mục "Phương án code".
  Kiểm tra đã đăng nhập bằng cách tìm chữ "Thoát" + tên
  "Nguyễn Huy Phong" trên trang.

AN TOÀN — NÚT GHI LẠI:
  Mặc định script DỪNG TRƯỚC khi bấm "Ghi lại": in bản xem trước
  (đơn vị, mã tài liệu, ngày, loại, trích yếu, tên file PDF) rồi thoát.
  Chỉ khi chạy với cờ --save thì script mới bấm "Ghi lại" đúng 1 lần.
  Sau khi bấm, script chờ thông báo "Thêm mới thành công" và báo lại.

Cài đặt (máy Muse đã làm sẵn 09/12/2026):
    python3 -m venv ~/workspace/tools/playwright/.venv
    ~/workspace/tools/playwright/.venv/bin/pip install playwright
    ~/workspace/tools/playwright/.venv/bin/python -m playwright install chromium
  Chạy bằng python của venv đó (xem ví dụ ở trên), không phải python3 hệ thống.

Các ô trên form được tìm theo NHÃN hiển thị (không theo id cứng, vì
trang DNN/Telerik hay đổi id). Đã khảo sát thật tabid 1119 ngày
09/12/2026: ô bắt buộc là Mã tài liệu (tự điền sẵn, giữ nguyên),
Ngày tháng văn bản (giữ nguyên), Tên loại văn bản, Trích yếu.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
BASE = "https://congchuc.quangninh.gov.vn"
TRANG_CHU = f"{BASE}/Default.aspx?tabid=56"
NHAP_DU_THAO = f"{BASE}/Default.aspx?tabid=1119"
LOGIN_URL = f"{BASE}/sso/Login.aspx"
DON_VI = "Bệnh viện Sản nhi Quảng Ninh"
TRICH_YEU_MAC_DINH = ""


def chay_lenh(cmd, mo_ta):
    print(f"[..] {mo_ta}")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        print(r.stdout[-1500:], file=sys.stderr)
        print(r.stderr[-1500:], file=sys.stderr)
        raise SystemExit(f"Lỗi ở bước: {mo_ta}")
    return r.stdout


def proxy_cua_may():
    """Proxy mạng của máy Muse (biến HTTPS_PROXY) — Chromium của Playwright
    không tự đọc biến này nên phải truyền tường minh, nếu không sẽ báo
    ERR_TUNNEL_CONNECTION_FAILED. Không in giá trị proxy ra màn hình."""
    raw = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or ""
    if not raw:
        return None
    u = urlparse(raw)
    if not u.hostname or not u.port:
        return None
    p = {"server": f"http://{u.hostname}:{u.port}"}
    if u.username:
        p["username"] = u.username
    if u.password:
        p["password"] = u.password
    return p


def chuan_bi_pdf(docx: Path, trich_yeu: str, out_dir: Path) -> dict:
    """Bước 1: dùng lại vbdi_nhap.py (Word -> PDF + gợi ý trích yếu)."""
    cmd = ["python3", str(HERE / "vbdi_nhap.py"), str(docx),
           "--out-dir", str(out_dir)]
    if trich_yeu:
        cmd += ["--trich-yeu", trich_yeu]
    out = chay_lenh(cmd, f"Chuyển {docx.name} sang PDF")
    info = json.loads(out)
    print(f"[ok] PDF: {info['pdf']} ({info['pages']} trang)")
    return info


def da_dang_nhap(page) -> bool:
    try:
        return page.locator("text=Thoát").first.is_visible(timeout=3000)
    except Exception:
        return False


def cho_dang_nhap(page, login_wait: int) -> bool:
    """Chờ người dùng tự đăng nhập trong cửa sổ trình duyệt của script."""
    page.goto(LOGIN_URL)
    print("[!!] Chưa đăng nhập. Hãy đăng nhập bằng tài khoản của anh "
          "trong cửa sổ trình duyệt vừa mở, rồi để script tự làm tiếp.")
    print(f"     Script chờ tối đa {login_wait} giây (không nhập mật khẩu hộ).")
    het = time.time() + login_wait
    while time.time() < het:
        if da_dang_nhap(page):
            print("[ok] Đã đăng nhập.")
            return True
        time.sleep(5)
        page.reload(wait_until="domcontentloaded")
    return False


def chon_don_vi(page):
    """Về trang chủ, chọn đơn vị BVSN (trang 1119 khóa ô chọn đơn vị)."""
    page.goto(TRANG_CHU)
    page.wait_for_timeout(1500)
    for sel in page.locator("select").all():
        try:
            opts = sel.locator("option").all_text_contents()
        except Exception:
            continue
        if any(DON_VI in o for o in opts):
            if sel.is_disabled():
                print(f"[ok] Đơn vị đã là {DON_VI} (ô bị khóa, không đổi được).")
                return
            sel.select_option(label=DON_VI)
            page.wait_for_timeout(1500)
            print(f"[ok] Đã chọn đơn vị {DON_VI}.")
            return
    print("[!!] Không tìm thấy ô chọn đơn vị ở trang chủ — "
          "kiểm tra lại đơn vị đang hiển thị trước khi ghi.")


def dien_o_theo_nhan(page, nhan: str, gia_tri: str, loai="text"):
    """Điền ô có nhãn `nhan` (dùng nhãn hiển thị, không dùng id cứng)."""
    if loai == "textarea":
        o = page.get_by_label(nhan, exact=False).first
        if not o.count():
            o = page.locator(f"xpath=//*[contains(normalize-space(),'{nhan}')]"
                             "/following::textarea[1]")
        o.fill(gia_tri)
    else:
        o = page.get_by_label(nhan, exact=False).first
        if not o.count():
            o = page.locator(f"xpath=//*[contains(normalize-space(),'{nhan}')]"
                             "/following::input[1]")
        o.fill(gia_tri)


def chon_loai_cong_van(page):
    """Chọn 'Công văn' trong ô 'Tên loại văn bản' (Telerik combobox)."""
    # Cách 1: ô select thật (nếu có).
    for sel in page.locator("select").all():
        try:
            if any("Công văn" in o for o in sel.locator("option").all_text_contents()):
                sel.select_option(label="Công văn")
                print("[ok] Loại văn bản: Công văn (qua ô select).")
                return
        except Exception:
            pass
    # Cách 2: combobox Telerik — ô input + gõ + chọn trong danh sách xổ xuống.
    # Tìm ô input nằm sau nhãn "Tên loại văn bản".
    o = page.locator("xpath=//*[contains(normalize-space(),'Tên loại văn bản')]"
                     "/following::input[1]")
    o.click()
    o.fill("Công văn")
    page.wait_for_timeout(1000)
    muc = page.locator("text=Công văn").last
    muc.click()
    page.wait_for_timeout(800)
    print("[ok] Loại văn bản: Công văn (qua combobox).")


def doc_gia_tri_o(page, nhan: str) -> str:
    try:
        o = page.get_by_label(nhan, exact=False).first
        return (o.input_value() or "").strip()
    except Exception:
        return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="Nhap van ban di bang Playwright")
    ap.add_argument("docx", help="File Word dự thảo (.docx)")
    ap.add_argument("--trich-yeu", default="", help="Trích yếu (bắt buộc trước khi ghi)")
    ap.add_argument("--out-dir", default="", help="Thư mục chứa PDF")
    ap.add_argument("--profile-dir", default="",
                    help="Hồ sơ trình duyệt lưu phiên (mặc định ~/.cache/ccvc-playwright)")
    ap.add_argument("--headed", action="store_true", help="Mở cửa sổ trình duyệt thấy được")
    ap.add_argument("--login-wait", type=int, default=600,
                    help="Giây chờ đăng nhập thủ công (mặc định 600)")
    ap.add_argument("--save", action="store_true",
                    help="BẤM 'Ghi lại' thật. Không có cờ này thì chỉ dừng ở bản xem trước.")
    args = ap.parse_args()

    docx = Path(args.docx)
    if not docx.is_file():
        print(f"Lỗi: không thấy file {docx}", file=sys.stderr)
        return 1
    out_dir = Path(args.out_dir) if args.out_dir else Path.cwd()
    out_dir.mkdir(parents=True, exist_ok=True)
    info = chuan_bi_pdf(docx, args.trich_yeu, out_dir)
    trich_yeu = args.trich_yeu.strip() or info.get("trich_yeu_goi_y", "")
    if not trich_yeu:
        print("Lỗi: chưa có trích yếu — chạy lại với --trich-yeu \"V/v ...\".",
              file=sys.stderr)
        return 1
    pdf = Path(info["pdf"])

    profile = Path(args.profile_dir) if args.profile_dir else \
        Path.home() / ".cache" / "ccvc-playwright"
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(profile), headless=not args.headed,
            proxy=proxy_cua_may(),
            args=["--no-sandbox"])
        page = ctx.new_page() if not ctx.pages else ctx.pages[0]
        try:
            try:
                page.goto(TRANG_CHU)
            except Exception as e:
                print(f"Lỗi: không mở được cổng công chức ({e}). "
                      "Kiểm tra mạng/proxy rồi chạy lại.", file=sys.stderr)
                return 4
            page.wait_for_timeout(2000)
            if not da_dang_nhap(page):
                if not cho_dang_nhap(page, args.login_wait):
                    print("[!!] Hết giờ chờ đăng nhập — dừng, chưa ghi gì cả.",
                          file=sys.stderr)
                    return 2
            chon_don_vi(page)
            page.goto(NHAP_DU_THAO)
            page.wait_for_timeout(2000)
            ma_tai_lieu = doc_gia_tri_o(page, "Mã tài liệu")
            ngay = doc_gia_tri_o(page, "Ngày tháng văn bản")
            chon_loai_cong_van(page)
            dien_o_theo_nhan(page, "Trích yếu", trich_yeu, loai="textarea")
            # Tải PDF lên ô "Tệp nội dung dự thảo" (ô chọn file đầu tiên trên trang).
            file_inputs = page.locator("input[type=file]").all()
            if not file_inputs:
                print("Lỗi: không thấy ô chọn file trên trang.", file=sys.stderr)
                return 1
            file_inputs[0].set_input_files(str(pdf))
            page.wait_for_timeout(3000)
            print("[ok] Đã tải file lên, trang ghi nhận đính kèm.")
            print("\n===== BẢN XEM TRƯỚC (chưa ghi) =====")
            print(f"Đơn vị: {DON_VI}")
            print(f"Mã tài liệu: {ma_tai_lieu or '(trang tự điền)'}")
            print(f"Ngày tháng văn bản: {ngay or '(trang tự điền)'}")
            print(f"Loại văn bản: Công văn")
            print(f"Trích yếu: {trich_yeu}")
            print(f"File PDF: {pdf.name} ({info['pages']} trang)")
            if not args.save:
                print("\n[!!] DỪNG TRƯỚC GHI LẠI. Chạy lại với --save để bấm "
                      "'Ghi lại' thật.")
                return 0
            page.get_by_role("button", name="Ghi lại").first.click()
            page.wait_for_timeout(4000)
            if page.locator("text=Thêm mới thành công").first.count():
                print("\n[ok] Thêm mới thành công!!")
                print(f"Mã tài liệu: {ma_tai_lieu or '(xem trên trang)'}")
                print("Lưu ý: Mã tài liệu không phải số/ký hiệu văn bản đi; "
                      "số văn bản đi (nếu có) xem ở sổ văn bản đi tabid 1121.")
                return 0
            print("[!!] Không thấy thông báo thành công — kiểm tra lại trên "
                  "trang, chưa chắc đã ghi xong.", file=sys.stderr)
            return 3
        finally:
            ctx.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
