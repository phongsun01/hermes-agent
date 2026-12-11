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
from datetime import date, datetime, timezone
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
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
DOC_TYPE_TITLES: tuple[tuple[str, str], ...] = (
    ("QUYẾT ĐỊNH", "Quyết định"),
    ("TỜ TRÌNH", "Tờ trình"),
    ("BÁO CÁO", "Báo cáo"),
    ("THÔNG BÁO", "Thông báo"),
    ("KẾ HOẠCH", "Kế hoạch"),
    ("GIẤY MỜI", "Giấy mời"),
)
ROLE_ONCLICK_KEYS: dict[str, tuple[str, int, str]] = {
    "chutri": ("ChuTri", 0, "Chủ trì"),
    "phoihop": ("PhoiHop", 1, "Phối hợp"),
    "thongbao": ("ThongBao", 2, "Thông báo"),
}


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


def _read_docx_lines(docx_path: Path) -> list[str]:
    """Đọc các đoạn văn không rỗng từ file .docx; trả [] nếu thiếu python-docx."""
    try:
        from docx import Document
    except ImportError:
        return []
    doc = Document(str(docx_path))
    return [p.text.strip() for p in doc.paragraphs if p.text.strip()]


def _read_docx_all_lines(docx_path: Path) -> list[str]:
    """Đọc cả đoạn văn và ô bảng (header NĐ30 thường đặt trong bảng) từ .docx."""
    try:
        from docx import Document
    except ImportError:
        return []
    doc = Document(str(docx_path))
    lines = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in getattr(doc, "tables", []) or []:
        for row in getattr(table, "rows", []) or []:
            for cell in getattr(row, "cells", []) or []:
                for raw in (getattr(cell, "text", "") or "").splitlines():
                    txt = raw.strip()
                    if txt:
                        lines.append(txt)
    return lines


def _parse_int_or_none(token: str | None) -> int | None:
    if not token:
        return None
    digits = re.sub(r"\D", "", token)
    return int(digits) if digits else None


def extract_doc_date(docx_path: Path) -> dict:
    """Trích xuất ngày, tháng, năm từ dòng 'ngày ... tháng ... năm ...' trong .docx."""
    lines = _read_docx_all_lines(docx_path)
    pat_vn = re.compile(
        r"ngày\s*(?P<day>\d{1,2}|[.\u2026_\s]*)\s*tháng\s*(?P<month>\d{1,2}|[.\u2026_\s]*)\s*năm\s*(?P<year>\d{4}|[.\u2026_\s]*)",
        re.IGNORECASE,
    )
    pat_slash = re.compile(r"ngày\s*(?P<day>\d{1,2})[/-](?P<month>\d{1,2})[/-](?P<year>\d{4})", re.IGNORECASE)

    for line in lines[:30]:
        m = pat_vn.search(line) or pat_slash.search(line)
        if not m:
            continue
        day = _parse_int_or_none(m.group("day"))
        month = _parse_int_or_none(m.group("month"))
        year = _parse_int_or_none(m.group("year"))
        if day is not None and not (1 <= day <= 31):
            day = None
        if month is not None and not (1 <= month <= 12):
            month = None
        if year is not None and not (1900 <= year <= 2100):
            year = None
        return {"day": day, "month": month, "year": year, "raw": m.group(0).strip()}
    return {"day": None, "month": None, "year": None, "raw": ""}


def _parse_ddmmyyyy(text: str) -> date | None:
    m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*", text or "")
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def resolve_doc_date(
    parsed_date: dict | None,
    *,
    override_date: str = "",
    default_page_date: str = "",
    today: date | None = None,
) -> tuple[str, str]:
    """Chốt ngày tháng văn bản (dd/mm/yyyy) và lý do cho bản xem trước."""
    if override_date.strip():
        parsed_ov = _parse_ddmmyyyy(override_date)
        if not parsed_ov:
            raise ValueError(f"Ngày --ngay không hợp lệ (cần dd/mm/yyyy): {override_date}")
        return parsed_ov.strftime("%d/%m/%Y"), "theo --ngay"

    ref = _parse_ddmmyyyy(default_page_date) or today or date.today()
    ref_str = ref.strftime("%d/%m/%Y")
    parsed = parsed_date or {}
    d, m, y = parsed.get("day"), parsed.get("month"), parsed.get("year")

    if d is not None and m is not None and y is not None:
        try:
            return date(y, m, d).strftime("%d/%m/%Y"), "trích từ văn bản dự thảo"
        except ValueError:
            return ref_str, f"ngày trong dự thảo không hợp lệ ({d}/{m}/{y}) — giữ mặc định {ref_str}"

    if d is None and m is None and y is None:
        return ref_str, "dự thảo trống ngày/tháng/năm — giữ mặc định của trang"

    missing = []
    if d is None:
        missing.append("ngày")
    if m is None:
        missing.append("tháng")
    if y is None:
        missing.append("năm")

    final_d = d if d is not None else ref.day
    final_m = m if m is not None else ref.month
    final_y = y if y is not None else ref.year
    try:
        resolved = date(final_y, final_m, final_d).strftime("%d/%m/%Y")
    except ValueError:
        return ref_str, f"dự thảo trống {', '.join(missing)} và ngày ghép không hợp lệ — giữ mặc định {ref_str}"

    return resolved, f"dự thảo trống {', '.join(missing)} — bù từ ngày mặc định/hiện tại"


def detect_doc_type(docx_path: Path) -> str:
    """Tự nhận diện loại văn bản từ tiêu đề đầu .docx (mặc định 'Công văn')."""
    lines = _read_docx_lines(docx_path)
    title_map = dict(DOC_TYPE_TITLES)
    for line in lines[:15]:
        normalized = " ".join(line.split())
        if normalized in title_map:
            return title_map[normalized]
    return DEFAULT_DOC_TYPE


def goi_y_trich_yeu(docx_path: Path) -> str:
    """Gợi ý trích yếu từ nội dung .docx (ưu tiên dòng 'V/v' hoặc 'Về việc')."""
    lines = _read_docx_lines(docx_path)
    if not lines:
        return ""
    for line in lines:
        if "V/v" in line or line.startswith("Về việc"):
            return line
    doc_titles = {title for title, _ in DOC_TYPE_TITLES}
    for line in lines:
        normalized = " ".join(line.split())
        if normalized in doc_titles or line.startswith(SKIP_PREFIXES):
            continue
        if len(line) < 200:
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
        suggested_doc_type = DEFAULT_DOC_TYPE
        date_parts = {"day": None, "month": None, "year": None, "raw": ""}
    else:
        pdf_path = convert_docx_to_pdf(input_path, target_dir)
        suggested = trich_yeu.strip() or goi_y_trich_yeu(input_path)
        suggested_doc_type = detect_doc_type(input_path)
        date_parts = extract_doc_date(input_path)

    return {
        "input": str(input_path),
        "docx": str(input_path) if suffix == ".docx" else "",
        "pdf": str(pdf_path),
        "pdf_bytes": pdf_path.stat().st_size,
        "pages": pdf_pages(pdf_path),
        "trich_yeu_goi_y": suggested,
        "loai_van_ban_goi_y": suggested_doc_type,
        "ngay_van_ban_parts": date_parts,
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


def _select_telerik_combobox(page, input_selector: str, value: str, label: str, fallback_xpath: str = "") -> None:
    """Chọn giá trị trong Telerik RadComboBox theo input selector."""
    combo_input = page.locator(input_selector).first
    if not combo_input.count() and fallback_xpath:
        combo_input = page.locator(fallback_xpath).first
    combo_input.click()
    combo_input.fill(value)
    page.wait_for_timeout(800)
    rcb_item = page.locator("li.rcbItem", has_text=value).first
    if rcb_item.count():
        rcb_item.click()
    else:
        page.locator(f"text={value}").last.click()
    page.wait_for_timeout(500)
    print(f"[ok] {label}: {value} (qua combobox).")


def select_doc_type(page, doc_type: str = DEFAULT_DOC_TYPE) -> None:
    """Chọn loại văn bản trên trang Nhập văn bản dự thảo (select hoặc Telerik combobox)."""
    needle = doc_type.strip().lower()
    for sel in page.locator("select").all():
        try:
            opts = sel.locator("option").all_text_contents()
            matched = next((opt for opt in opts if needle in opt.lower()), None)
            if matched is not None:
                sel.select_option(label=matched)
                print(f"[ok] Loại văn bản: {matched.strip()} (qua ô select).")
                return
        except Exception:
            pass

    _select_telerik_combobox(
        page,
        "input[id$='ddlLoaiVanBan_Input']",
        doc_type,
        "Loại văn bản",
        fallback_xpath="xpath=//*[contains(normalize-space(),'Tên loại văn bản')]/following::input[1]",
    )


def link_van_ban_den(page, so_vb: str) -> None:
    """Liên kết văn bản đến vào dự thảo (AutoLienKetVanBan + nút Thêm)."""
    auto_input = page.locator("input[id$='AutoLienKetVanBan_Input']").first
    if not auto_input.count():
        print("[!!] Không thấy ô Văn bản liên kết (AutoLienKetVanBan_Input).", file=sys.stderr)
        return
    auto_input.click()
    auto_input.fill(so_vb)
    page.wait_for_timeout(1000)
    item = page.locator("li.racItem, li.rcbItem", has_text=so_vb).first
    if item.count():
        item.click()
        page.wait_for_timeout(500)
    add_btn = page.locator("[id$='addDSVanBanLienKet_input'], [id*='addDSVanBanLienKet']").first
    if add_btn.count():
        add_btn.click()
        page.wait_for_timeout(1000)
    print(f"[ok] Đã liên kết văn bản đến: {so_vb}.")


def fill_field_by_label(
    page, label: str, value: str, field_type: str = "text", fallback_selector: str = ""
) -> None:
    """Điền ô nhập liệu theo nhãn hiển thị (không phụ thuộc id cứng)."""
    target = page.get_by_label(label, exact=False).first
    if not target.count() and fallback_selector:
        target = page.locator(fallback_selector).first
    if not target.count():
        tag = "textarea" if field_type == "textarea" else "input"
        target = page.locator(f"xpath=//*[contains(normalize-space(),'{label}')]/following::{tag}[1]").first
    target.fill(value)


def read_field_value(page, label: str, fallback_selector: str = "") -> str:
    """Đọc giá trị hiện tại của ô theo nhãn hiển thị."""
    try:
        target = page.get_by_label(label, exact=False).first
        if target.count():
            return (target.input_value() or "").strip()
        if fallback_selector:
            fb = page.locator(fallback_selector).first
            if fb.count():
                return (fb.input_value() or "").strip()
    except Exception:
        pass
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


def set_doc_date(page, date_str: str) -> None:
    """Điền Ngày tháng văn bản (dd/mm/yyyy) vào Telerik RadDatePicker (dtpNgaySoan)."""
    parsed = _parse_ddmmyyyy(date_str)
    if not parsed:
        return
    ddmmyyyy = parsed.strftime("%d/%m/%Y")
    yyyymmdd = parsed.strftime("%Y-%m-%d")

    updated = page.evaluate(
        """([ddmmyyyy, yyyymmdd, y, m, d]) => {
            var di = document.querySelector("[id$='dtpNgaySoan_dateInput']");
            if (!di) return false;
            var baseId = di.id.replace(/_dateInput$/, "");
            if (typeof $find === "function") {
                var picker = $find(baseId);
                if (picker && typeof picker.set_selectedDate === "function") {
                    picker.set_selectedDate(new Date(y, m - 1, d));
                    return true;
                }
            }
            di.value = ddmmyyyy;
            di.dispatchEvent(new Event("change", { bubbles: true }));
            var hidden = document.getElementById(baseId);
            if (hidden) hidden.value = yyyymmdd;
            return true;
        }""",
        [ddmmyyyy, yyyymmdd, parsed.year, parsed.month, parsed.day],
    )
    if updated:
        print(f"[ok] Đã cập nhật Ngày tháng văn bản: {ddmmyyyy}.")


def submit_draft(
    page,
    *,
    base_url: str,
    pdf_path: Path,
    pages: int,
    trich_yeu: str,
    doc_type: str = DEFAULT_DOC_TYPE,
    unit: str = DEFAULT_DON_VI,
    date_parts: dict | None = None,
    ngay_override: str = "",
    do_khan: str = "",
    nguoi_ky: str = "",
    lien_ket: str = "",
    phieu_trinh_path: Path | None = None,
    save: bool = False,
) -> int:
    """Điền form tabid=1119, in bản xem trước và chỉ bấm 'Ghi lại' khi save=True."""
    nhap_url = f"{base_url}/Default.aspx?tabid=1119"
    page.goto(nhap_url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(2000)

    ma_tai_lieu = read_field_value(page, "Mã tài liệu", fallback_selector="[id$='txtMaTaiLieu']")
    default_ngay = read_field_value(page, "Ngày tháng văn bản", fallback_selector="[id$='dtpNgaySoan_dateInput']")
    ngay, ngay_note = resolve_doc_date(
        date_parts,
        override_date=ngay_override,
        default_page_date=default_ngay,
    )
    if ngay and ngay != default_ngay:
        set_doc_date(page, ngay)

    select_doc_type(page, doc_type)
    if do_khan:
        _select_telerik_combobox(page, "input[id$='ddlDoKhan_Input']", do_khan, "Độ khẩn")
    if nguoi_ky:
        _select_telerik_combobox(page, "input[id$='ddlNguoiKy_Input']", nguoi_ky, "Người ký")
    if lien_ket:
        link_van_ban_den(page, lien_ket)

    fill_field_by_label(page, "Trích yếu", trich_yeu, field_type="textarea", fallback_selector="[id$='txtTrichYeu']")

    upload_input = page.locator("input[id$='radAsyncUploadfile0'], input.ruFileInput").first
    if upload_input.count():
        upload_input.set_input_files(str(pdf_path))
    else:
        file_inputs = page.locator("input[type=file]").all()
        if not file_inputs:
            print("Lỗi: không thấy ô chọn file trên trang.", file=sys.stderr)
            return 1
        file_inputs[0].set_input_files(str(pdf_path))
    page.wait_for_timeout(4000)
    print("[ok] Đã tải file lên, trang ghi nhận đính kèm.")

    if phieu_trinh_path is not None:
        pt_input = page.locator("input[id$='radAsyncUploadPTfile0']").first
        if not pt_input.count():
            print("Lỗi: không thấy ô tải Tệp nội dung phiếu trình.", file=sys.stderr)
            return 1
        pt_input.set_input_files(str(phieu_trinh_path))
        page.wait_for_timeout(3000)
        print(f"[ok] Đã tải tệp phiếu trình: {phieu_trinh_path.name}.")

    print("\n===== BẢN XEM TRƯỚC (chưa ghi) =====")
    print(f"Đơn vị: {unit}")
    print(f"Mã tài liệu: {ma_tai_lieu or '(trang tự điền)'}")
    print(f"Ngày tháng văn bản: {ngay or '(trang tự điền)'} ({ngay_note})")
    print(f"Loại văn bản: {doc_type}")
    if do_khan:
        print(f"Độ khẩn: {do_khan}")
    if nguoi_ky:
        print(f"Người ký: {nguoi_ky}")
    if lien_ket:
        print(f"Văn bản liên kết: {lien_ket}")
    print(f"Trích yếu: {trich_yeu}")
    print(f"File PDF: {pdf_path.name} ({pages} trang)")
    if phieu_trinh_path is not None:
        print(f"Phiếu trình: {phieu_trinh_path.name}")

    if not save:
        print("\n[!!] DỪNG TRƯỚC GHI LẠI. Chạy lại với --save để bấm 'Ghi lại' thật.")
        return 0

    had_chuyen_before = bool(page.locator("[id$='btnChuyen']").first.count())
    save_btn = page.locator("[id$='btnSave']").first
    if not save_btn.count():
        save_btn = page.get_by_role("button", name="Ghi lại").first
    save_btn.click()
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(3000)
    success_msgs = ("Thêm mới thành công", "Cập nhật thành công", "Ghi lại thành công", "Lưu thành công")
    has_msg = any(page.locator(f"text={msg}").first.count() for msg in success_msgs)
    new_ma_tai_lieu = read_field_value(page, "Mã tài liệu", fallback_selector="[id$='txtMaTaiLieu']")
    ma_incremented = bool(ma_tai_lieu and new_ma_tai_lieu and new_ma_tai_lieu != ma_tai_lieu)
    chuyen_appeared = bool(not had_chuyen_before and page.locator("[id$='btnChuyen']").first.count())
    if has_msg or ma_incremented or chuyen_appeared:
        print("\n[ok] Thêm mới thành công!!")
        print(f"Mã tài liệu: {ma_tai_lieu or '(xem trên trang)'}")
        print(
            "Lưu ý: Mã tài liệu không phải số/ký hiệu văn bản đi; "
            "số văn bản đi (nếu có) xem ở sổ văn bản đi tabid 1121."
        )
        return 0

    print("[!!] Không thấy thông báo thành công — kiểm tra lại trên trang, chưa chắc đã ghi xong.", file=sys.stderr)
    return 3


def click_chuyen_and_confirm(page) -> bool:
    """Bấm nút Chuyển ([id$='btnChuyen']) và xác nhận hộp thoại 'Bạn có chắc chắn muốn chuyển không?'."""
    chuyen_btn = page.locator("[id$='btnChuyen']").first
    if not chuyen_btn.count():
        print("Lỗi: không thấy nút Chuyển ([id$='btnChuyen']) trên trang.", file=sys.stderr)
        return False

    def _accept_dialog(dialog):
        try:
            dialog.accept()
        except Exception:
            pass

    page.on("dialog", _accept_dialog)
    chuyen_btn.click()
    page.wait_for_timeout(1500)

    rw = page.locator(".rwDialogPopup, .rwDialog")
    if rw.count():
        ok_btn = page.locator(".rwDialogPopup a.rwPopupButton, .rwDialog button, .rwDialog input[type=button]").filter(
            has_text="OK"
        ).first
        if not ok_btn.count():
            ok_btn = page.locator(".rwPopupButton").first
        if ok_btn.count():
            try:
                with page.expect_navigation(wait_until="domcontentloaded", timeout=30000):
                    ok_btn.click()
            except Exception:
                ok_btn.click()
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            page.wait_for_timeout(1500)
    print("[ok] Đã bấm Chuyển và xác nhận OK.")
    return True


def open_draft_from_1307(page, base_url: str, ma_tai_lieu: str = "") -> str:
    """Mở Sổ văn bản cá nhân (tabid=1307) và chọn văn bản dự thảo theo mã tài liệu."""
    url_1307 = f"{base_url}/Default.aspx?tabid=1307"
    page.goto(url_1307, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(2000)

    if ma_tai_lieu:
        link = page.locator("a[id*='lbMaTaiLieu']", has_text=ma_tai_lieu).first
    else:
        link = page.locator("a[id*='lbMaTaiLieu']").first

    if not link.count():
        raise RuntimeError(f"Không tìm thấy văn bản dự thảo trên tabid=1307 (mã: {ma_tai_lieu or 'đầu tiên'}).")

    chosen_ma = (link.inner_text() or "").strip()
    try:
        with page.expect_navigation(wait_until="domcontentloaded", timeout=30000):
            link.click()
    except Exception:
        link.click()
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(1000)
    print(f"[ok] Đã mở văn bản dự thảo {chosen_ma} từ tabid=1307.")
    return chosen_ma


def get_recipients_cache_path(hermes_home: str) -> Path:
    """Đường dẫn file cache phòng ban + người nhận theo từng đơn vị."""
    return Path(hermes_home) / "cron" / "cong-van-den" / "recipients_cache.json"


def load_recipients_cache(cache_path: Path) -> dict:
    """Đọc toàn bộ cache phòng ban/người nhận từ JSON; trả {} nếu chưa có hoặc lỗi."""
    if not cache_path.is_file():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_recipients_cache(cache_path: Path, data: dict) -> None:
    """Ghi cache phòng ban/người nhận ra file JSON."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def update_unit_recipients_cache(
    cache_path: Path,
    unit: str,
    phong_ban: list[str],
    nguoi_dung: dict[str, list[str]],
) -> dict:
    """Cập nhật danh sách phòng ban + nhân sự cho 1 đơn vị trong recipients_cache.json."""
    cache = load_recipients_cache(cache_path)
    entry = {
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "phong_ban": phong_ban,
        "nguoi_dung": nguoi_dung,
    }
    cache[str(unit)] = entry
    save_recipients_cache(cache_path, cache)
    return entry


def _strip_accents(text: str) -> str:
    """Chuẩn hóa tiếng Việt không dấu, chữ thường để khớp gần đúng."""
    cleaned = text.replace("\xa0", " ").replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", cleaned)
    without_marks = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return " ".join(without_marks.lower().split())


def resolve_recipient_from_cache(
    unit_data: dict,
    phong_ban_query: str = "",
    nguoi_nhan_query: str = "",
) -> tuple[str, str]:
    """Khớp phòng ban và người nhận từ cache (bỏ dấu, không phân biệt hoa thường)."""
    if not unit_data:
        return phong_ban_query.strip(), nguoi_nhan_query.strip()

    nguoi_dung: dict[str, list[str]] = unit_data.get("nguoi_dung") or {}
    all_depts = list(dict.fromkeys([*(unit_data.get("phong_ban") or []), *nguoi_dung.keys()]))
    resolved_dept = phong_ban_query.strip()

    if resolved_dept and all_depts:
        q_dept = _strip_accents(resolved_dept)
        exact = [d for d in all_depts if _strip_accents(d) == q_dept]
        matches = exact or [d for d in all_depts if q_dept in _strip_accents(d)]
        if len(matches) == 1:
            resolved_dept = matches[0]
        elif len(matches) > 1:
            raise ValueError(
                f"Có {len(matches)} phòng ban khớp '{phong_ban_query}': {', '.join(matches)}. Vui lòng ghi rõ hơn."
            )

    resolved_person = nguoi_nhan_query.strip()
    if resolved_person and nguoi_dung:
        q_person = _strip_accents(resolved_person)
        search_depts = [resolved_dept] if resolved_dept in nguoi_dung else list(nguoi_dung.keys())
        candidates: list[tuple[str, str]] = []
        exact_candidates: list[tuple[str, str]] = []
        for dept in search_depts:
            for person in nguoi_dung.get(dept, []):
                norm_p = _strip_accents(person)
                if norm_p == q_person or norm_p.replace(" ", "") == q_person.replace(" ", ""):
                    exact_candidates.append((dept, person))
                elif q_person in norm_p or q_person.replace(" ", "") in norm_p.replace(" ", ""):
                    candidates.append((dept, person))

        picked = exact_candidates or candidates
        if len(picked) == 1:
            resolved_dept, resolved_person = picked[0]
        elif len(picked) > 1:
            choices = ", ".join(f"{p} ({d})" for d, p in picked)
            raise ValueError(f"Có {len(picked)} người nhận khớp '{nguoi_nhan_query}': {choices}. Vui lòng ghi rõ hơn.")

    return resolved_dept, resolved_person


def scrape_recipients_on_chuyen_page(page) -> tuple[list[str], dict[str, list[str]]]:
    """Quét toàn bộ phòng ban (grdPhongBan) và nhân sự (grdNguoiDung) trên trang Chuyển."""
    tab = page.locator("a.rtsLink", has_text="Người nhận").first
    if tab.count():
        tab.click()
        page.wait_for_timeout(1000)

    phong_ban: list[str] = []
    for row in page.locator("[id*='grdPhongBan'] tr.rgRow, [id*='grdPhongBan'] tr.rgAltRow").all():
        cells = row.locator("td").all()
        if len(cells) >= 2:
            name = " ".join((cells[1].inner_text() or "").split())
            if name and name not in phong_ban:
                phong_ban.append(name)

    # Mở rộng toàn bộ nhóm phòng ban còn đóng để đọc danh sách nhân sự.
    while True:
        expand_btn = page.locator("[id*='grdNguoiDung'] tr.rgGroupHeader input.rgExpand").first
        if not expand_btn.count():
            break
        expand_btn.click()
        page.wait_for_timeout(800)

    nguoi_dung: dict[str, list[str]] = {}
    current_dept = ""
    for row in page.locator("[id*='grdNguoiDung'] tbody > tr").all():
        cls = row.get_attribute("class") or ""
        if "rgGroupHeader" in cls:
            raw_hdr = " ".join((row.inner_text() or "").replace("\xa0", " ").split())
            current_dept = re.sub(r"^Phòng\s*ban:\s*", "", raw_hdr, flags=re.IGNORECASE).strip()
            if current_dept and current_dept not in nguoi_dung:
                nguoi_dung[current_dept] = []
        elif ("rgRow" in cls or "rgAltRow" in cls) and current_dept:
            cells = row.locator("td").all()
            if len(cells) >= 2:
                person = " ".join((cells[1].inner_text() or "").split())
                if person and person not in nguoi_dung[current_dept]:
                    nguoi_dung[current_dept].append(person)

    return phong_ban, nguoi_dung


def list_drafts_1307(page, base_url: str, tab_name: str = "Chưa xử lý") -> list[dict]:
    """Liệt kê văn bản dự thảo trên Sổ văn bản cá nhân (tabid=1307)."""
    url_1307 = f"{base_url}/Default.aspx?tabid=1307"
    page.goto(url_1307, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(1500)

    if tab_name and tab_name != "Chưa xử lý":
        tab = page.locator("a.rtsLink", has_text=tab_name).first
        if tab.count():
            tab.click()
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            page.wait_for_timeout(1500)

    drafts: list[dict] = []
    for row in page.locator("tr.rgRow, tr.rgAltRow").all():
        try:
            if not row.is_visible():
                continue
        except Exception:
            pass
        cells = [" ".join((td.inner_text() or "").split()) for td in row.locator("td").all()]
        non_empty = [c for c in cells if c]
        if not non_empty:
            continue
        ma_link = row.locator("a[id*='lbMaTaiLieu']").first
        ma = " ".join((ma_link.inner_text() or "").split()) if ma_link.count() else (non_empty[1] if len(non_empty) > 1 else "")
        drafts.append(
            {
                "stt": non_empty[0] if non_empty else "",
                "ma_tai_lieu": ma,
                "nguoi_soan": non_empty[2] if len(non_empty) > 2 else "",
                "don_vi_soan": non_empty[3] if len(non_empty) > 3 else "",
                "trich_yeu": non_empty[4] if len(non_empty) > 4 else "",
                "ngay_van_ban": non_empty[5] if len(non_empty) > 5 else "",
            }
        )
    return drafts


def view_quy_trinh_1307(page, base_url: str, ma_tai_lieu: str = "", tab_name: str = "Chưa xử lý") -> list[str]:
    """Mở popup quá trình xử lý (btnQuyTrinh) của văn bản trên tabid=1307."""
    url_1307 = f"{base_url}/Default.aspx?tabid=1307"
    page.goto(url_1307, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(1500)

    if tab_name and tab_name != "Chưa xử lý":
        tab = page.locator("a.rtsLink", has_text=tab_name).first
        if tab.count():
            tab.click()
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            page.wait_for_timeout(1500)

    target_row = (
        page.locator("tr.rgRow, tr.rgAltRow").filter(has_text=ma_tai_lieu).first
        if ma_tai_lieu
        else page.locator("tr.rgRow, tr.rgAltRow").first
    )
    if not target_row.count():
        raise RuntimeError(f"Không tìm thấy văn bản '{ma_tai_lieu or 'đầu tiên'}' trên tabid=1307 ({tab_name}).")

    qt_btn = target_row.locator("input[id*='btnQuyTrinh']").first
    if not qt_btn.count():
        raise RuntimeError("Không thấy nút Xem quá trình (btnQuyTrinh) trên dòng văn bản.")

    qt_btn.click()
    page.wait_for_timeout(2000)

    lines: list[str] = []
    for frame in getattr(page, "frames", [])[1:]:
        try:
            body_text = (frame.locator("body").inner_text() or "").strip()
            if body_text:
                lines.extend([ln.strip() for ln in body_text.splitlines() if ln.strip()])
        except Exception:
            pass
    if not lines:
        rw = page.locator(".RadWindow, .rwWindowContent").first
        if rw.count():
            txt = (rw.inner_text() or "").strip()
            lines.extend([ln.strip() for ln in txt.splitlines() if ln.strip()])
    return lines


def update_draft_1307(
    page,
    *,
    base_url: str,
    ma_tai_lieu: str,
    pdf_path: Path,
    pages: int,
    trich_yeu: str,
    doc_type: str = DEFAULT_DOC_TYPE,
    date_parts: dict | None = None,
    ngay_override: str = "",
    save: bool = False,
) -> int:
    """Mở dự thảo đã lưu từ tabid=1307, cập nhật nội dung/file và chỉ bấm Ghi lại khi save=True."""
    chosen_ma = open_draft_from_1307(page, base_url, ma_tai_lieu)
    default_ngay = read_field_value(page, "Ngày tháng văn bản", fallback_selector="[id$='dtpNgaySoan_dateInput']")
    ngay, ngay_note = resolve_doc_date(date_parts, override_date=ngay_override, default_page_date=default_ngay)
    if ngay and ngay != default_ngay:
        set_doc_date(page, ngay)

    if doc_type:
        select_doc_type(page, doc_type)
    if trich_yeu:
        fill_field_by_label(page, "Trích yếu", trich_yeu, field_type="textarea", fallback_selector="[id$='txtTrichYeu']")

    upload_input = page.locator("input[id$='radAsyncUploadfile0'], input.ruFileInput").first
    if upload_input.count():
        upload_input.set_input_files(str(pdf_path))
    else:
        file_inputs = page.locator("input[type=file]").all()
        if not file_inputs:
            print("Lỗi: không thấy ô chọn file trên trang.", file=sys.stderr)
            return 1
        file_inputs[0].set_input_files(str(pdf_path))
    page.wait_for_timeout(3000)

    print("\n===== BẢN XEM TRƯỚC CẬP NHẬT (chưa ghi) =====")
    print(f"Mã tài liệu: {chosen_ma}")
    print(f"Ngày tháng văn bản: {ngay} ({ngay_note})")
    print(f"Loại văn bản: {doc_type}")
    print(f"Trích yếu: {trich_yeu}")
    print(f"File PDF: {pdf_path.name} ({pages} trang)")

    if not save:
        print("\n[!!] DỪNG TRƯỚC GHI LẠI. Chạy lại với --save để cập nhật thật.")
        return 0

    save_btn = page.locator("[id$='btnSave']").first
    if not save_btn.count():
        save_btn = page.get_by_role("button", name="Ghi lại").first
    save_btn.click()
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(2000)
    print(f"[ok] Đã cập nhật dự thảo {chosen_ma}!")
    return 0


def cancel_draft_1307(page, base_url: str, ma_tai_lieu: str = "", *, confirm_cancel: bool = False) -> int:
    """Mở dự thảo từ tabid=1307 và hủy (btnHuy) khi có --confirm-cancel."""
    chosen_ma = open_draft_from_1307(page, base_url, ma_tai_lieu)
    trich_yeu = read_field_value(page, "Trích yếu", fallback_selector="[id$='txtTrichYeu']")
    print("\n===== XEM TRƯỚC HỦY DỰ THẢO =====")
    print(f"Mã tài liệu: {chosen_ma}")
    print(f"Trích yếu: {trich_yeu or '(không rõ)'}")

    if not confirm_cancel:
        print("\n[!!] DỪNG TRƯỚC KHI HỦY. Chạy lại với --confirm-cancel để bấm 'Huỷ' thật.")
        return 0

    cancel_btn = page.locator("[id$='btnHuy']").first
    if not cancel_btn.count():
        print("Lỗi: không thấy nút Huỷ ([id$='btnHuy']) trên trang.", file=sys.stderr)
        return 3

    def _accept_dialog(dialog):
        try:
            dialog.accept()
        except Exception:
            pass

    page.on("dialog", _accept_dialog)
    cancel_btn.click()
    page.wait_for_timeout(1500)

    rw = page.locator(".rwDialogPopup, .rwDialog")
    if rw.count():
        ok_btn = page.locator(".rwDialogPopup a.rwPopupButton, .rwDialog button, .rwDialog input[type=button]").filter(
            has_text="OK"
        ).first
        if not ok_btn.count():
            ok_btn = page.locator(".rwPopupButton").first
        if ok_btn.count():
            try:
                with page.expect_navigation(wait_until="domcontentloaded", timeout=30000):
                    ok_btn.click()
            except Exception:
                ok_btn.click()
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            page.wait_for_timeout(1500)

    print(f"[ok] Đã hủy dự thảo {chosen_ma}!")
    return 0


def click_final_chuyen(page) -> bool:
    """Bấm nút 'Chuyển' cuối cùng trên trang VBDen_Chuyen."""
    final_btn = page.locator("[id$='btnChuyen']").first
    if not final_btn.count():
        print("Lỗi: không thấy nút 'Chuyển' cuối cùng ([id$='btnChuyen']).", file=sys.stderr)
        return False

    def _accept(dialog):
        try:
            dialog.accept()
        except Exception:
            pass

    page.on("dialog", _accept)
    final_btn.click()
    page.wait_for_timeout(2500)
    try:
        page.wait_for_load_state("networkidle", timeout=10000)
    except Exception:
        pass
    print(f"[ok] Đã ấn nút 'Chuyển' cuối cùng! (URL: {page.url})")
    return True


def _fill_row_but_phe(row, but_phe: str) -> None:
    """Điền cột Bút phê xử lý trên dòng người nhận/phòng ban nếu có."""
    if not but_phe:
        return
    note_input = row.locator("input[type=text], textarea").first
    if note_input.count():
        note_input.fill(but_phe)


def _check_role_on_row(row, role_key: str, label: str, but_phe: str = "") -> bool:
    """Tích checkbox đúng vai trò trên 1 dòng và điền bút phê nếu có."""
    onclick_token, cb_index, role_label = ROLE_ONCLICK_KEYS[role_key]
    cb = row.locator(f"input[type=checkbox][onclick*='{onclick_token}']").first
    if not cb.count():
        cb = row.locator("input[type=checkbox]").nth(cb_index)
    if not cb.count():
        print(f"Lỗi: không thấy ô tích {role_label} cho '{label}'.", file=sys.stderr)
        return False
    if not cb.is_checked():
        cb.check()
    _fill_row_but_phe(row, but_phe)
    return bool(cb.is_checked())


def select_multiple_recipients(
    page,
    recipients: list[tuple[str, str, str]],
    *,
    but_phe: str = "",
    confirm_chuyen: bool = False,
) -> bool:
    """Chọn nhiều người/phòng ban với nhiều vai trò + Bút phê trên trang VBDen_Chuyen."""
    tab = page.locator("a.rtsLink", has_text="Người nhận").first
    if not tab.count():
        print("Lỗi: không thấy tab 'Người nhận' trên trang Chuyển.", file=sys.stderr)
        return False
    tab.click()
    page.wait_for_timeout(1000)

    expanded_depts: set[str] = set()
    summary_lines: list[str] = []

    for phong_ban, nguoi_nhan, vai_tro in recipients:
        role_key = vai_tro.strip().lower()
        if role_key not in ROLE_ONCLICK_KEYS:
            raise ValueError(f"Vai trò không hợp lệ: {vai_tro} (chọn: chutri, phoihop, thongbao)")
        _, _, role_label = ROLE_ONCLICK_KEYS[role_key]

        if not nguoi_nhan:
            if not phong_ban:
                print("Lỗi: cần truyền ít nhất phòng ban hoặc người nhận.", file=sys.stderr)
                return False
            dept_row = page.locator("[id*='grdPhongBan'] tr.rgRow, [id*='grdPhongBan'] tr.rgAltRow").filter(
                has_text=phong_ban
            ).first
            if not dept_row.count():
                print(f"Lỗi: không thấy phòng ban '{phong_ban}' trong grdPhongBan.", file=sys.stderr)
                return False
            if not _check_role_on_row(dept_row, role_key, phong_ban, but_phe):
                return False
            summary_lines.append(f"Phòng ban ({role_label}): {phong_ban} (checked=True)")
            continue

        if phong_ban and phong_ban not in expanded_depts:
            group_row = page.locator("tr.rgGroupHeader", has_text=phong_ban).first
            if not group_row.count():
                print(f"Lỗi: không thấy phòng ban '{phong_ban}' trong danh sách Người nhận.", file=sys.stderr)
                return False
            expand_btn = group_row.locator("input.rgExpand").first
            if expand_btn.count():
                expand_btn.click()
                page.wait_for_timeout(1200)
            expanded_depts.add(phong_ban)

        person_row = page.locator("[id*='grdNguoiDung'] tr.rgRow, [id*='grdNguoiDung'] tr.rgAltRow").filter(
            has_text=nguoi_nhan
        ).first
        if not person_row.count():
            person_row = page.locator("tr.rgRow, tr.rgAltRow").filter(has_text=nguoi_nhan).first
        if not person_row.count():
            print(f"Lỗi: không thấy người nhận '{nguoi_nhan}' sau khi mở rộng phòng ban.", file=sys.stderr)
            return False

        if not _check_role_on_row(person_row, role_key, nguoi_nhan, but_phe):
            return False
        summary_lines.append(f"{role_label}: {nguoi_nhan} ({phong_ban or 'không lọc phòng'}) (checked=True)")

    print("\n===== TRẠNG THÁI CHUYỂN =====")
    print("Tab: Người nhận")
    for line in summary_lines:
        print(line)
    if but_phe:
        print(f"Bút phê: {but_phe}")

    if not confirm_chuyen:
        print("[!!] DỪNG Ở TRANG CHỌN NGƯỜI NHẬN — chưa ấn nút 'Chuyển' cuối cùng.")
        return True
    return click_final_chuyen(page)


def select_nguoi_nhan(
    page,
    phong_ban: str = "",
    nguoi_nhan: str = "",
    vai_tro: str = "chutri",
    but_phe: str = "",
    confirm_chuyen: bool = False,
) -> bool:
    """Chọn 1 người nhận hoặc phòng ban trên trang Chuyển."""
    return select_multiple_recipients(
        page,
        [(phong_ban, nguoi_nhan, vai_tro)],
        but_phe=but_phe,
        confirm_chuyen=confirm_chuyen,
    )


def select_nguoi_nhan_chu_tri(page, phong_ban: str, nguoi_nhan: str) -> bool:
    """Wrapper tương thích ngược: tích Chủ trì cho người nhận."""
    return select_nguoi_nhan(page, phong_ban=phong_ban, nguoi_nhan=nguoi_nhan, vai_tro="chutri")


def _run_authenticated_session(pw, cfg: dict, args: argparse.Namespace, work_fn):
    """Khởi chạy Playwright với khóa phiên, xác thực (.env hoặc thủ công) và chạy work_fn(page, home_url, unit)."""
    base_url = cfg["base_url"]
    home_url = f"{base_url}/Default.aspx?tabid=56"
    login_url = f"{base_url}/SSO/Login.aspx"
    unit = args.unit or cfg["default_unit"]
    proxy = proxy_from_env()
    launch_args = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
    launch_kwargs = {}
    try:
        from lock_playwright import resolve_chromium_executable
        exe = resolve_chromium_executable()
        if exe:
            launch_kwargs["executable_path"] = exe
    except Exception:
        pass

    use_manual = args.manual_login or not (cfg["username"] and cfg["password"])
    if use_manual:
        profile = Path(args.profile_dir) if args.profile_dir else Path.home() / ".cache" / "ccvc-playwright"
        ctx = pw.chromium.launch_persistent_context(
            str(profile),
            headless=not args.headed,
            proxy=proxy,
            args=launch_args,
            **launch_kwargs,
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto(home_url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(2000)
            if not is_logged_in(page) and not wait_manual_login(page, login_url, args.login_wait):
                print("[!!] Hết giờ chờ đăng nhập — dừng, chưa ghi gì cả.", file=sys.stderr)
                return 2
            ensure_unit(page, home_url, unit)
            return work_fn(page, base_url, unit)
        finally:
            ctx.close()

    storage_file = Path(cfg["hermes_home"]) / "cron" / "cong-van-den" / ".playwright_storage.json"
    browser = pw.chromium.launch(headless=not args.headed, proxy=proxy, args=launch_args, **launch_kwargs)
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
        return work_fn(page, base_url, unit)
    finally:
        if ctx:
            ctx.close()
        browser.close()


def _build_recipient_specs(args: argparse.Namespace, unit_entry: dict) -> list[tuple[str, str, str]]:
    """Tổng hợp danh sách (phòng ban, người nhận, vai trò) từ --nguoi-nhan, --phoihop, --thongbao."""
    specs: list[tuple[str, str, str]] = []
    if args.phong_ban or args.nguoi_nhan:
        pb, nn = resolve_recipient_from_cache(unit_entry, args.phong_ban, args.nguoi_nhan)
        specs.append((pb, nn, args.vai_tro))

    for role_name, raw_items in (("phoihop", args.phoihop), ("thongbao", args.thongbao)):
        for item in raw_items or []:
            for part in item.split(","):
                name = part.strip()
                if name:
                    pb, nn = resolve_recipient_from_cache(unit_entry, args.phong_ban, name)
                    specs.append((pb, nn, role_name))
    return specs


def run_playwright_flow(args: argparse.Namespace, info: dict, trich_yeu: str, cfg: dict) -> int:
    """Khởi chạy Playwright, xác thực phiên, chọn đơn vị và nhập/chuyển văn bản dự thảo."""
    from playwright.sync_api import sync_playwright

    doc_type = (args.doc_type or info.get("loai_van_ban_goi_y") or DEFAULT_DOC_TYPE).strip()
    cache_path = get_recipients_cache_path(cfg["hermes_home"])

    def _work(page, base_url: str, unit: str) -> int:
        cache_data = load_recipients_cache(cache_path)
        unit_entry = cache_data.get(str(unit), {})
        specs = _build_recipient_specs(args, unit_entry)

        if args.list_recipients or args.refresh_recipients:
            if args.refresh_recipients or not unit_entry:
                open_draft_from_1307(page, base_url, args.ma_tai_lieu)
                if not click_chuyen_and_confirm(page):
                    return 3
                depts, users = scrape_recipients_on_chuyen_page(page)
                unit_entry = update_unit_recipients_cache(cache_path, unit, depts, users)
                specs = _build_recipient_specs(args, unit_entry)
            if args.list_recipients and not (args.chuyen_from_1307 or args.save):
                print(json.dumps({"unit": unit, **unit_entry}, ensure_ascii=False, indent=2))
                return 0

        if args.list_drafts:
            drafts = list_drafts_1307(page, base_url, args.tab)
            print(json.dumps({"unit": unit, "tab": args.tab, "drafts": drafts}, ensure_ascii=False, indent=2))
            return 0

        if args.quy_trinh:
            steps = view_quy_trinh_1307(page, base_url, args.ma_tai_lieu, args.tab)
            print(json.dumps({"unit": unit, "ma_tai_lieu": args.ma_tai_lieu, "steps": steps}, ensure_ascii=False, indent=2))
            return 0

        if args.cancel_draft:
            return cancel_draft_1307(page, base_url, args.ma_tai_lieu, confirm_cancel=args.confirm_cancel)

        if args.update_draft:
            return update_draft_1307(
                page,
                base_url=base_url,
                ma_tai_lieu=args.ma_tai_lieu,
                pdf_path=Path(info["pdf"]),
                pages=info["pages"],
                trich_yeu=trich_yeu,
                doc_type=doc_type,
                date_parts=info.get("ngay_van_ban_parts"),
                ngay_override=args.ngay,
                save=args.save,
            )

        if args.chuyen_from_1307:
            open_draft_from_1307(page, base_url, args.ma_tai_lieu)
            if not click_chuyen_and_confirm(page):
                return 3
            if not unit_entry:
                depts, users = scrape_recipients_on_chuyen_page(page)
                unit_entry = update_unit_recipients_cache(cache_path, unit, depts, users)
                specs = _build_recipient_specs(args, unit_entry)
            if specs:
                return 0 if select_multiple_recipients(
                    page, specs, but_phe=args.but_phe, confirm_chuyen=args.confirm_chuyen
                ) else 3
            return 0

        pt_path = Path(args.phieu_trinh) if args.phieu_trinh else None
        rc = submit_draft(
            page,
            base_url=base_url,
            pdf_path=Path(info["pdf"]),
            pages=info["pages"],
            trich_yeu=trich_yeu,
            doc_type=doc_type,
            unit=unit,
            date_parts=info.get("ngay_van_ban_parts"),
            ngay_override=args.ngay,
            do_khan=args.do_khan,
            nguoi_ky=args.nguoi_ky,
            lien_ket=args.lien_ket,
            phieu_trinh_path=pt_path,
            save=args.save,
        )
        if rc == 0 and args.save and (args.chuyen or specs):
            if not click_chuyen_and_confirm(page):
                return 3
            if not unit_entry:
                depts, users = scrape_recipients_on_chuyen_page(page)
                unit_entry = update_unit_recipients_cache(cache_path, unit, depts, users)
                specs = _build_recipient_specs(args, unit_entry)
            if specs:
                return 0 if select_multiple_recipients(
                    page, specs, but_phe=args.but_phe, confirm_chuyen=args.confirm_chuyen
                ) else 3
        return rc

    with _browser_lock_if_available(), sync_playwright() as pw:
        return _run_authenticated_session(pw, cfg, args, _work)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Nhập văn bản dự thảo (VB đi) lên cổng công chức")
    ap.add_argument("file", nargs="?", default="", help="File dự thảo (.docx hoặc .pdf)")
    ap.add_argument("--trich-yeu", default="", help="Trích yếu văn bản (bắt buộc trước khi ghi)")
    ap.add_argument(
        "--ngay",
        default="",
        help="Ngày tháng văn bản dd/mm/yyyy (mặc định trích từ dự thảo; nếu trống thì giữ mặc định trang hoặc bù phần thiếu)",
    )
    ap.add_argument(
        "--doc-type",
        default="",
        help=f"Tên loại văn bản (mặc định tự nhận diện từ .docx, nếu không khớp thì dùng {DEFAULT_DOC_TYPE})",
    )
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
    ap.add_argument("--chuyen", action="store_true", help="Sau khi --save ở tabid=1119, bấm Chuyển sang trang chọn người nhận")
    ap.add_argument(
        "--chuyen-from-1307",
        action="store_true",
        help="Mở Sổ văn bản cá nhân (tabid=1307), chọn dự thảo và bấm Chuyển sang trang chọn người nhận",
    )
    ap.add_argument("--ma-tai-lieu", default="", help="Mã tài liệu cần chọn khi dùng --chuyen-from-1307 (vd: 1430/DT-SNQN)")
    ap.add_argument("--phong-ban", default="", help="Phòng ban cần mở rộng ở tab Người nhận (vd: Phòng Tổ chức hành chính)")
    ap.add_argument("--nguoi-nhan", default="", help="Tên người nhận chính (hỗ trợ khớp gần đúng/không dấu từ cache)")
    ap.add_argument(
        "--vai-tro",
        choices=["chutri", "phoihop", "thongbao"],
        default="chutri",
        help="Vai trò của --nguoi-nhan (mặc định: chutri)",
    )
    ap.add_argument("--phoihop", action="append", default=[], help="Thêm người Phối hợp (lặp cờ hoặc cách nhau bằng dấu phẩy)")
    ap.add_argument("--thongbao", action="append", default=[], help="Thêm người nhận Thông báo (lặp cờ hoặc cách nhau bằng dấu phẩy)")
    ap.add_argument("--but-phe", default="", help="Nội dung Bút phê xử lý khi chuyển")
    ap.add_argument("--do-khan", default="", help="Độ khẩn (tùy chọn, vd: Thường, Khẩn)")
    ap.add_argument("--nguoi-ky", default="", help="Người ký văn bản (tùy chọn)")
    ap.add_argument("--lien-ket", default="", help="Số văn bản đến liên kết trả lời (tùy chọn)")
    ap.add_argument("--phieu-trinh", default="", help="Đường dẫn file Tệp nội dung phiếu trình (tùy chọn)")
    ap.add_argument(
        "--confirm-chuyen",
        action="store_true",
        help="BẤM nút 'Chuyển' cuối cùng sau khi đã tích người nhận (mặc định dừng lại, không bấm)",
    )
    ap.add_argument("--list-recipients", action="store_true", help="In danh sách phòng ban/người nhận theo đơn vị (JSON)")
    ap.add_argument(
        "--refresh-recipients",
        action="store_true",
        help="Quét lại phòng ban/người nhận từ cổng và cập nhật recipients_cache.json",
    )
    ap.add_argument("--list-drafts", action="store_true", help="Liệt kê văn bản dự thảo trên Sổ văn bản cá nhân (tabid=1307)")
    ap.add_argument("--tab", default="Chưa xử lý", help="Tab trên tabid=1307 (Chưa xử lý | Đã xử lý | Đã phát hành)")
    ap.add_argument("--quy-trinh", action="store_true", help="Xem quá trình xử lý của văn bản trên tabid=1307")
    ap.add_argument("--update-draft", action="store_true", help="Cập nhật dự thảo đã lưu trên tabid=1307 (cần file + --ma-tai-lieu)")
    ap.add_argument("--cancel-draft", action="store_true", help="Hủy dự thảo nháp trên tabid=1307 (mặc định xem trước)")
    ap.add_argument(
        "--confirm-cancel",
        action="store_true",
        help="BẤM nút 'Huỷ' thật khi dùng --cancel-draft (mặc định dừng lại, không hủy)",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    cfg = load_hermes_env()

    if args.list_recipients and not (args.refresh_recipients or args.chuyen_from_1307 or args.file):
        unit = args.unit or cfg["default_unit"]
        cache_path = get_recipients_cache_path(cfg["hermes_home"])
        entry = load_recipients_cache(cache_path).get(str(unit))
        if entry:
            print(json.dumps({"unit": unit, **entry}, ensure_ascii=False, indent=2))
            return 0

    if (
        args.chuyen_from_1307
        or args.list_recipients
        or args.refresh_recipients
        or args.list_drafts
        or args.quy_trinh
        or args.cancel_draft
    ):
        try:
            return run_playwright_flow(args, {"pdf": "", "pages": 0}, "", cfg)
        except Exception as exc:
            print(f"Lỗi: {exc}", file=sys.stderr)
            return 4

    if not args.file:
        print("Lỗi: cần truyền đường dẫn file (.docx hoặc .pdf) hoặc dùng --chuyen-from-1307.", file=sys.stderr)
        return 1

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
