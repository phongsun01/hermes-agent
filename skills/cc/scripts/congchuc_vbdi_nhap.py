#!/usr/bin/env python3
"""Tự động nhập văn bản dự thảo (Văn bản đi) lên cổng congchuc.quangninh.gov.vn.

Luồng mặc định:
  1. Chuẩn bị file: .docx -> .pdf (LibreOffice `soffice` hoặc Word COM trên Windows)
     + gợi ý trích yếu từ nội dung .docx (hoặc dùng trực tiếp file .pdf).
  2. Đăng nhập cổng công chức (tái sử dụng `.playwright_storage.json` + `.env`
     `CONGVAN_USER`/`CONGVAN_PASS`, hoặc chờ đăng nhập tay với `--manual-login` /
     khi chưa cấu hình tài khoản).
  3. Chọn đơn vị (mặc định `CONGVAN_UNIT` hoặc "Bệnh viện Sản nhi Quảng Ninh").
  4. Mở trang Nhập văn bản dự thảo (`Default.aspx?tabid=1119`), chọn loại văn bản
     (mặc định "Công văn"), điền Trích yếu, tải PDF lên ô "Tệp nội dung dự thảo".
  5. AN TOÀN: mặc định DỪNG ở bản xem trước (`BẢN XEM TRƯỚC (chưa ghi)`).
     Chỉ khi truyền `--save` mới bấm nút "Ghi lại" đúng 1 lần và chờ thông báo
     "Thêm mới thành công".
"""

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

DEFAULT_BASE_URL = "https://congchuc.quangninh.gov.vn"
DEFAULT_DON_VI = "Bệnh viện Sản nhi Quảng Ninh"
DEFAULT_DOC_TYPE = "Công văn"
SKIP_PREFIXES = ("CỘNG HÒA", "Độc lập", "BỆNH VIỆN", "SỞ Y TẾ", "Số:", "QUẢNG NINH")


def load_hermes_env() -> dict[str, str]:
    """Đọc cấu hình từ HERMES_HOME/.env (hoặc /opt/data/.env) nếu có."""
    hermes_home = os.environ.get("HERMES_HOME", os.path.expanduser("~/.hermes"))
    env_path = Path(hermes_home) / ".env"
    if not env_path.is_file() and Path("/opt/data/.env").is_file():
        env_path = Path("/opt/data/.env")
    if env_path.is_file():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip())

    raw_url = os.environ.get("CONGVAN_URL", DEFAULT_BASE_URL).strip()
    base_url = raw_url.split("/Default.aspx")[0] if "/Default.aspx" in raw_url else raw_url.rstrip("/")
    unit_raw = os.environ.get("CONGVAN_UNIT", "").strip()
    units = [u.strip() for u in unit_raw.split(",") if u.strip()]
    return {
        "hermes_home": hermes_home,
        "base_url": base_url or DEFAULT_BASE_URL,
        "username": os.environ.get("CONGVAN_USER", ""),
        "password": os.environ.get("CONGVAN_PASS", ""),
        "default_unit": units[0] if units else DEFAULT_DON_VI,
    }


def proxy_from_env() -> dict[str, str] | None:
    """Chuyển HTTPS_PROXY/https_proxy sang dict proxy cho Playwright."""
    raw = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or ""
    if not raw:
        return None
    parsed = urlparse(raw)
    if not parsed.hostname or not parsed.port:
        return None
    proxy: dict[str, str] = {"server": f"http://{parsed.hostname}:{parsed.port}"}
    if parsed.username:
        proxy["username"] = parsed.username
    if parsed.password:
        proxy["password"] = parsed.password
    return proxy


def goi_y_trich_yeu(docx_path: Path) -> str:
    """Gợi ý trích yếu từ nội dung .docx (ưu tiên dòng chứa 'V/v')."""
    try:
        from docx import Document
    except ImportError:
        return ""

    doc = Document(str(docx_path))
    lines = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    if not lines:
        return ""
    for line in lines:
        if "V/v" in line:
            return line
    for line in lines:
        if not line.startswith(SKIP_PREFIXES) and len(line) < 200:
            return line
    return lines[0]


def pdf_pages(pdf_path: Path) -> int:
    """Đếm số trang PDF qua pdfinfo hoặc PyMuPDF; trả 0 nếu không xác định được."""
    try:
        proc = subprocess.run(["pdfinfo", str(pdf_path)], capture_output=True, text=True, timeout=30)
        if proc.returncode == 0:
            match = re.search(r"^Pages:\s+(\d+)", proc.stdout, re.M)
            if match:
                return int(match.group(1))
    except Exception:
        pass
    try:
        import fitz

        with fitz.open(str(pdf_path)) as doc:
            return len(doc)
    except Exception:
        return 0


def convert_docx_to_pdf(docx_path: Path, out_dir: Path) -> Path:
    """Chuyển .docx sang .pdf bằng LibreOffice (hoặc Word COM trên Windows)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = out_dir / f"{docx_path.stem}.pdf"

    soffice = shutil.which("soffice")
    if soffice or sys.platform != "win32":
        cmd = [soffice or "soffice", "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(docx_path)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if proc.returncode == 0 and pdf_path.is_file() and pdf_path.stat().st_size > 0:
            return pdf_path
        detail = (proc.stderr or proc.stdout or "")[-1500:]
        raise RuntimeError(f"LibreOffice không tạo được PDF: {detail}".strip())

    # Fallback trên Windows khi không cài LibreOffice: dùng Word COM nếu có.
    ps_script = (
        "$ErrorActionPreference='Stop';"
        "$w=New-Object -ComObject Word.Application;$w.Visible=$false;$w.DisplayAlerts=0;"
        f"try{{$d=$w.Documents.Open('{str(docx_path)}',$false,$true);"
        f"$d.ExportAsFixedFormat('{str(pdf_path)}',17);$d.Close($false)}}"
        "finally{$w.Quit()}"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=300,
    )
    if proc.returncode == 0 and pdf_path.is_file() and pdf_path.stat().st_size > 0:
        return pdf_path
    detail = (proc.stderr or proc.stdout or "")[-1500:]
    raise RuntimeError(f"Không chuyển được .docx sang PDF: {detail}".strip())


def prepare_document(input_path: Path, trich_yeu: str = "", out_dir: Path | None = None) -> dict:
    """Chuẩn bị file PDF và trích yếu từ .docx hoặc .pdf đầu vào."""
    if not input_path.is_file():
        raise FileNotFoundError(f"Không thấy file: {input_path}")

    suffix = input_path.suffix.lower()
    if suffix == ".doc":
        raise ValueError("Chỉ nhận file .docx hoặc .pdf. File .doc cũ cần chuyển sang .docx trước.")
    if suffix not in {".docx", ".pdf"}:
        raise ValueError(f"Định dạng không hỗ trợ ({suffix}). Chỉ nhận .docx hoặc .pdf.")

    target_dir = out_dir or input_path.parent
    target_dir.mkdir(parents=True, exist_ok=True)

    if suffix == ".pdf":
        if input_path.stat().st_size == 0:
            raise ValueError(f"File PDF rỗng: {input_path}")
        pdf_path = input_path
        suggested = trich_yeu.strip()
    else:
        pdf_path = convert_docx_to_pdf(input_path, target_dir)
        suggested = trich_yeu.strip() or goi_y_trich_yeu(input_path)

    return {
        "input": str(input_path),
        "docx": str(input_path) if suffix == ".docx" else "",
        "pdf": str(pdf_path),
        "pdf_bytes": pdf_path.stat().st_size,
        "pages": pdf_pages(pdf_path),
        "trich_yeu_goi_y": suggested,
    }


def is_logged_in(page) -> bool:
    """Kiểm tra phiên đã đăng nhập trên cổng công chức."""
    try:
        if "Login.aspx" in (page.url or ""):
            return False
        if page.query_selector("#IDToken1"):
            return False
        return bool(page.locator("text=Thoát").first.is_visible(timeout=3000))
    except Exception:
        return False


def wait_manual_login(page, login_url: str, wait_seconds: int) -> bool:
    """Mở trang đăng nhập và chờ người dùng tự đăng nhập trong cửa sổ trình duyệt."""
    page.goto(login_url, wait_until="domcontentloaded", timeout=45000)
    print("[!!] Chưa đăng nhập. Hãy tự đăng nhập trong cửa sổ trình duyệt vừa mở...")
    print(f"     Chờ tối đa {wait_seconds} giây (script không tự nhập mật khẩu).")
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if is_logged_in(page):
            print("[ok] Đã đăng nhập.")
            return True
        time.sleep(5)
        try:
            page.reload(wait_until="domcontentloaded")
        except Exception:
            pass
    return False


def auto_login(page, login_url: str, username: str, password: str) -> None:
    """Đăng nhập tự động bằng tài khoản trong .env (theo chuẩn congchuc_action.py)."""
    page.goto(login_url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(1500)
    page.fill("#IDToken1", username)
    page.fill("#IDToken2", password)
    page.click("#btnLogin")
    page.wait_for_timeout(3000)
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass

    btn_continue = page.query_selector('#btnContinue, [id*="btnContinue"], input[value*="Tiếp tục"]')
    if "CanhBaoMatKhau" in page.url or "PasswordWarning" in page.url or btn_continue:
        btn = btn_continue or page.query_selector("input[type=submit], button")
        if btn:
            btn.click()
            page.wait_for_timeout(3000)

    if "Login.aspx" in page.url or page.query_selector("#IDToken1"):
        raise RuntimeError("Đăng nhập thất bại — kiểm tra CONGVAN_USER/CONGVAN_PASS trong .env.")


def ensure_unit(page, home_url: str, unit: str) -> None:
    """Đảm bảo phiên đứng đúng đơn vị (theo mã unit hoặc tên đơn vị)."""
    page.goto(home_url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(1500)

    ddl = page.query_selector("select[id$=ddlChonDonVi]")
    if ddl:
        if ddl.input_value() == str(unit):
            return
        try:
            if str(unit).isdigit():
                ddl.select_option(str(unit))
            else:
                ddl.select_option(label=unit)
            page.wait_for_timeout(1500)
            print(f"[ok] Đã chọn đơn vị: {unit}.")
            return
        except Exception:
            pass

    for sel in page.locator("select").all():
        try:
            opts = sel.locator("option").all_text_contents()
        except Exception:
            continue
        if any(unit in o for o in opts):
            if sel.is_disabled():
                print(f"[ok] Đơn vị đã là {unit} (ô bị khóa).")
                return
            sel.select_option(label=unit)
            page.wait_for_timeout(1500)
            print(f"[ok] Đã chọn đơn vị {unit}.")
            return

    print("[!!] Không tìm thấy ô chọn đơn vị ở trang chủ — kiểm tra lại đơn vị trước khi ghi.")


def select_doc_type(page, doc_type: str = DEFAULT_DOC_TYPE) -> None:
    """Chọn loại văn bản trên trang Nhập văn bản dự thảo (select hoặc Telerik combobox)."""
    for sel in page.locator("select").all():
        try:
            opts = sel.locator("option").all_text_contents()
            if any(doc_type in o for o in opts):
                sel.select_option(label=doc_type)
                print(f"[ok] Loại văn bản: {doc_type} (qua ô select).")
                return
        except Exception:
            pass

    combo_input = page.locator("xpath=//*[contains(normalize-space(),'Tên loại văn bản')]/following::input[1]")
    combo_input.click()
    combo_input.fill(doc_type)
    page.wait_for_timeout(1000)
    page.locator(f"text={doc_type}").last.click()
    page.wait_for_timeout(800)
    print(f"[ok] Loại văn bản: {doc_type} (qua combobox).")


def fill_field_by_label(page, label: str, value: str, field_type: str = "text") -> None:
    """Điền ô nhập liệu theo nhãn hiển thị (không phụ thuộc id cứng)."""
    target = page.get_by_label(label, exact=False).first
    if not target.count():
        tag = "textarea" if field_type == "textarea" else "input"
        target = page.locator(f"xpath=//*[contains(normalize-space(),'{label}')]/following::{tag}[1]")
    target.fill(value)


def read_field_value(page, label: str) -> str:
    """Đọc giá trị hiện tại của ô theo nhãn hiển thị."""
    try:
        target = page.get_by_label(label, exact=False).first
        return (target.input_value() or "").strip()
    except Exception:
        return ""


@contextlib.contextmanager
def _browser_lock_if_available():
    """Dùng lock_playwright trên Linux/Docker để tránh xung đột phiên Playwright."""
    try:
        from lock_playwright import lock_playwright_session

        with lock_playwright_session(timeout=60):
            yield
    except ImportError:
        yield


def submit_draft(
    page,
    *,
    base_url: str,
    pdf_path: Path,
    pages: int,
    trich_yeu: str,
    doc_type: str = DEFAULT_DOC_TYPE,
    unit: str = DEFAULT_DON_VI,
    save: bool = False,
) -> int:
    """Điền form tabid=1119, in bản xem trước và chỉ bấm 'Ghi lại' khi save=True."""
    nhap_url = f"{base_url}/Default.aspx?tabid=1119"
    page.goto(nhap_url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(2000)

    ma_tai_lieu = read_field_value(page, "Mã tài liệu")
    ngay = read_field_value(page, "Ngày tháng văn bản")
    select_doc_type(page, doc_type)
    fill_field_by_label(page, "Trích yếu", trich_yeu, field_type="textarea")

    file_inputs = page.locator("input[type=file]").all()
    if not file_inputs:
        print("Lỗi: không thấy ô chọn file trên trang.", file=sys.stderr)
        return 1

    file_inputs[0].set_input_files(str(pdf_path))
    page.wait_for_timeout(3000)
    print("[ok] Đã tải file lên, trang ghi nhận đính kèm.")

    print("\n===== BẢN XEM TRƯỚC (chưa ghi) =====")
    print(f"Đơn vị: {unit}")
    print(f"Mã tài liệu: {ma_tai_lieu or '(trang tự điền)'}")
    print(f"Ngày tháng văn bản: {ngay or '(trang tự điền)'}")
    print(f"Loại văn bản: {doc_type}")
    print(f"Trích yếu: {trich_yeu}")
    print(f"File PDF: {pdf_path.name} ({pages} trang)")

    if not save:
        print("\n[!!] DỪNG TRƯỚC GHI LẠI. Chạy lại với --save để bấm 'Ghi lại' thật.")
        return 0

    page.get_by_role("button", name="Ghi lại").first.click()
    page.wait_for_timeout(4000)
    if page.locator("text=Thêm mới thành công").first.count():
        print("\n[ok] Thêm mới thành công!!")
        print(f"Mã tài liệu: {ma_tai_lieu or '(xem trên trang)'}")
        print(
            "Lưu ý: Mã tài liệu không phải số/ký hiệu văn bản đi; "
            "số văn bản đi (nếu có) xem ở sổ văn bản đi tabid 1121."
        )
        return 0

    print("[!!] Không thấy thông báo thành công — kiểm tra lại trên trang, chưa chắc đã ghi xong.", file=sys.stderr)
    return 3


def run_playwright_flow(args: argparse.Namespace, info: dict, trich_yeu: str, cfg: dict) -> int:
    """Khởi chạy Playwright, xác thực phiên, chọn đơn vị và nhập văn bản dự thảo."""
    from playwright.sync_api import sync_playwright

    base_url = cfg["base_url"]
    home_url = f"{base_url}/Default.aspx?tabid=56"
    login_url = f"{base_url}/SSO/Login.aspx"
    unit = args.unit or cfg["default_unit"]
    proxy = proxy_from_env()
    launch_args = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]

    with _browser_lock_if_available(), sync_playwright() as pw:
        use_manual = args.manual_login or not (cfg["username"] and cfg["password"])
        if use_manual:
            profile = Path(args.profile_dir) if args.profile_dir else Path.home() / ".cache" / "ccvc-playwright"
            ctx = pw.chromium.launch_persistent_context(
                str(profile),
                headless=not args.headed,
                proxy=proxy,
                args=launch_args,
            )
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            try:
                page.goto(home_url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2000)
                if not is_logged_in(page) and not wait_manual_login(page, login_url, args.login_wait):
                    print("[!!] Hết giờ chờ đăng nhập — dừng, chưa ghi gì cả.", file=sys.stderr)
                    return 2
                ensure_unit(page, home_url, unit)
                return submit_draft(
                    page,
                    base_url=base_url,
                    pdf_path=Path(info["pdf"]),
                    pages=info["pages"],
                    trich_yeu=trich_yeu,
                    doc_type=args.doc_type,
                    unit=unit,
                    save=args.save,
                )
            finally:
                ctx.close()

        # Chế độ tự động: dùng storage_state + tài khoản .env giống congchuc_action.py
        storage_file = Path(cfg["hermes_home"]) / "cron" / "cong-van-den" / ".playwright_storage.json"
        browser = pw.chromium.launch(headless=not args.headed, proxy=proxy, args=launch_args)
        ctx = None
        try:
            if storage_file.is_file():
                try:
                    ctx = browser.new_context(storage_state=str(storage_file))
                    page = ctx.new_page()
                    page.set_default_timeout(60000)
                    page.goto(home_url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(1500)
                    if not is_logged_in(page):
                        ctx.close()
                        ctx = None
                except Exception:
                    if ctx:
                        ctx.close()
                    ctx = None

            if ctx is None:
                ctx = browser.new_context()
                page = ctx.new_page()
                page.set_default_timeout(60000)
                auto_login(page, login_url, cfg["username"], cfg["password"])
                storage_file.parent.mkdir(parents=True, exist_ok=True)
                ctx.storage_state(path=str(storage_file))

            ensure_unit(page, home_url, unit)
            return submit_draft(
                page,
                base_url=base_url,
                pdf_path=Path(info["pdf"]),
                pages=info["pages"],
                trich_yeu=trich_yeu,
                doc_type=args.doc_type,
                unit=unit,
                save=args.save,
            )
        finally:
            if ctx:
                ctx.close()
            browser.close()


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Nhập văn bản dự thảo (VB đi) lên cổng công chức")
    ap.add_argument("file", help="File dự thảo (.docx hoặc .pdf)")
    ap.add_argument("--trich-yeu", default="", help="Trích yếu văn bản (bắt buộc trước khi ghi)")
    ap.add_argument("--doc-type", default=DEFAULT_DOC_TYPE, help=f"Tên loại văn bản (mặc định: {DEFAULT_DOC_TYPE})")
    ap.add_argument("--unit", default="", help="Đơn vị soạn thảo (mặc định theo CONGVAN_UNIT)")
    ap.add_argument("--out-dir", default="", help="Thư mục lưu PDF (mặc định: cùng thư mục file nguồn)")
    ap.add_argument("--profile-dir", default="", help="Thư mục profile trình duyệt khi dùng --manual-login")
    ap.add_argument("--headed", action="store_true", help="Mở cửa sổ trình duyệt thấy được")
    ap.add_argument("--manual-login", action="store_true", help="Chờ người dùng tự đăng nhập tay thay vì dùng .env")
    ap.add_argument("--login-wait", type=int, default=600, help="Giây chờ đăng nhập tay (mặc định 600)")
    ap.add_argument("--prep-only", action="store_true", help="Chỉ chuẩn bị PDF và gợi ý trích yếu, không mở cổng")
    ap.add_argument(
        "--save",
        action="store_true",
        help="BẤM 'Ghi lại' thật. Không có cờ này thì chỉ dừng ở bản xem trước.",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    cfg = load_hermes_env()

    input_path = Path(args.file)
    out_dir = Path(args.out_dir) if args.out_dir else input_path.parent
    try:
        info = prepare_document(input_path, args.trich_yeu, out_dir)
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 1

    if args.prep_only:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    trich_yeu = args.trich_yeu.strip() or info.get("trich_yeu_goi_y", "")
    if not trich_yeu:
        print('Lỗi: chưa có trích yếu — chạy lại với --trich-yeu "V/v ...".', file=sys.stderr)
        return 1

    try:
        return run_playwright_flow(args, info, trich_yeu, cfg)
    except Exception as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
