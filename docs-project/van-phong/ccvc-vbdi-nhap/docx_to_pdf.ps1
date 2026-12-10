# docx_to_pdf.ps1 — Chuyển Word (.docx) sang PDF bằng Microsoft Word có sẵn
# trên máy Windows (không cần LibreOffice), đồng thời gợi ý trích yếu.
# Cách dùng:
#   powershell -NoProfile -ExecutionPolicy Bypass -File docx_to_pdf.ps1 `
#     -Docx "C:\duong\dan\file.docx" -OutDir "C:\duong\dan\thu-muc-dich"
# In ra 1 dòng JSON: {"pdf": "...", "pages": 12, "trich_yeu_goi_y": "V/v ..."}
# Lưu ý: đóng file Word đó trước khi chạy (file đang mở trong Word sẽ lỗi).
param(
    [Parameter(Mandatory = $true)][string]$Docx,
    [Parameter(Mandatory = $true)][string]$OutDir
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path $Docx)) { throw "Không thấy file: $Docx" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$pdf = Join-Path $OutDir ([IO.Path]::ChangeExtension([IO.Path]::GetFileName($Docx), ".pdf"))

$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
    $doc = $word.Documents.Open($Docx, $false, $true)  # chỉ đọc
    if (-not $doc) {
        throw "Word không mở được file. Thường gặp khi chạy qua SSH/phiên ẩn — hãy chạy script này trực tiếp trong PowerShell trên màn hình máy tính (không qua SSH), và đóng file Word đó trước khi chạy."
    }
    $pages = $doc.ComputeStatistics(2)  # 2 = wdStatisticPages
    # Gợi ý trích yếu: dòng chứa "V/v" đầu tiên, nếu không có thì lấy dòng
    # nội dung đầu tiên (bỏ qua quốc hiệu, tên đơn vị, số văn bản).
    $lines = @()
    foreach ($p in $doc.Paragraphs) {
        $t = $p.Range.Text.Trim()
        if ($t) { $lines += $t }
    }
    $goiY = ""
    foreach ($t in $lines) {
        if ($t -match "V/v") { $goiY = $t; break }
    }
    if (-not $goiY) {
        foreach ($t in $lines) {
            if ($t -notmatch "^(CỘNG HÒA|Độc lập|BỆNH VIỆN|SỞ Y TẾ|Số:|Quảng Ninh, ngày)") {
                $goiY = $t; break
            }
        }
    }
    $doc.ExportAsFixedFormat($pdf, 17)  # 17 = wdExportFormatPDF
    $doc.Close($false)
}
finally {
    $word.Quit()
}
if (-not (Test-Path $pdf)) { throw "Word không tạo được PDF." }
$bytes = (Get-Item $pdf).Length
@{ pdf = $pdf; pages = [int]$pages; pdf_bytes = [long]$bytes; trich_yeu_goi_y = $goiY } |
    ConvertTo-Json -Compress
