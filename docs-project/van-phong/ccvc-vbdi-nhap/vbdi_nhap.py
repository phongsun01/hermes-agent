#!/usr/bin/env python3
"""Chuẩn bị file cho /cc vbdi-nhap: Word (.docx) -> PDF để nhập văn bản đi.

Luồng (khảo sát thật trang tabid 1119 ngày 09/12/2026):
  - Trang "Nhập văn bản dự thảo" chỉ có MỘT ô "Tệp nội dung dự thảo",
    không có ô riêng đánh dấu "văn bản chính" — file PDF tải lên ô đó
    chính là nội dung dự thảo.
  - Các ô bắt buộc: Mã tài liệu (*, trang tự điền sẵn, vd 1421/DT-SNQN),
    Ngày tháng văn bản (*, mặc định ngày hiện tại),
    Tên loại văn bản (*, "Công văn" là lựa chọn 1/78),
    Trích yếu (*, trống — phải điền).
  - "Chọn nơi nhận", "Độ khẩn", "Người ký" không có dấu *, để trống
    được; hỏi người dùng nếu cần điền.

Script này CHỈ làm bước chuẩn bị file, KHÔNG chạm vào cổng:
  1. Đọc .docx, gợi ý trích yếu (dòng chứa "V/v" nếu có, nếu không thì
     dòng nội dung đầu tiên sau phần quốc hiệu/tiêu đề).
  2. Convert sang PDF bằng LibreOffice (soffice --headless).
  3. Kiểm tra PDF tạo ra (tồn tại, >0 byte, số trang qua pdfinfo).

Cách dùng:
  python3 vbdi_nhap.py <du-thao.docx> [--trich-yeu "..."] [--out-dir DIR]

In ra JSON: {"docx": ..., "pdf": ..., "pages": N, "trich_yeu_goi_y": ...}
Trích yếu cuối cùng vẫn do người dùng chốt trước khi bấm "Ghi lại".
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SKIP_PREFIXES = ("CỘNG HÒA", "Độc lập", "BỆNH VIỆN", "SỞ Y TẾ", "Số:", "QUẢNG NINH")


def goi_y_trich_yeu(docx_path: Path) -> str:
    """Gợi ý trích yếu từ nội dung .docx. Không bịa: chỉ lấy dòng có sẵn."""
    try:
        from docx import Document
    except ImportError:
        return ""
    doc = Document(str(docx_path))
    lines = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for line in lines:
        if "V/v" in line or "V/v " in line:
            return line
    for line in lines:
        if line.startswith(SKIP_PREFIXES):
            continue
        if len(line) < 200:
            return line
    return lines[0] if lines else ""


def pdf_pages(pdf_path: Path) -> int:
    try:
        out = subprocess.run(["pdfinfo", str(pdf_path)],
                             capture_output=True, text=True, timeout=30)
        m = re.search(r"^Pages:\s+(\d+)", out.stdout, re.M)
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Word -> PDF cho vbdi-nhap")
    ap.add_argument("docx", help="File Word dự thảo (.docx)")
    ap.add_argument("--trich-yeu", default="", help="Trích yếu do người dùng chốt")
    ap.add_argument("--out-dir", default="", help="Thư mục chứa PDF (mặc định: cùng thư mục docx)")
    args = ap.parse_args()

    docx = Path(args.docx)
    if not docx.is_file():
        print(f"Lỗi: không thấy file {docx}", file=sys.stderr)
        return 1
    if docx.suffix.lower() != ".docx":
        print("Lỗi: chỉ nhận file .docx (Word mới). File .doc cũ nhờ chuyển sang .docx trước.",
              file=sys.stderr)
        return 1

    out_dir = Path(args.out_dir) if args.out_dir else docx.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf = out_dir / (docx.stem + ".pdf")

    r = subprocess.run(["soffice", "--headless", "--convert-to", "pdf",
                        "--outdir", str(out_dir), str(docx)],
                       capture_output=True, text=True, timeout=300)
    if not pdf.is_file() or pdf.stat().st_size == 0:
        print("Lỗi: LibreOffice không tạo được PDF.", file=sys.stderr)
        print(r.stdout[-2000:], file=sys.stderr)
        print(r.stderr[-2000:], file=sys.stderr)
        return 1

    trich_yeu = args.trich_yeu.strip() or goi_y_trich_yeu(docx)
    print(json.dumps({
        "docx": str(docx),
        "pdf": str(pdf),
        "pdf_bytes": pdf.stat().st_size,
        "pages": pdf_pages(pdf),
        "trich_yeu_goi_y": trich_yeu,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
