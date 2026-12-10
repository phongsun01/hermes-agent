// vbdi_nhap_auto.mjs — Nhập văn bản đi bằng CODE (Playwright, Node.js).
// Bản chạy trên máy Windows của người dùng (Node đã có sẵn, Word đã có sẵn).
// Luồng: file Word (.docx) -> PDF (bằng Word, qua docx_to_pdf.ps1)
//   -> mở trang Nhập văn bản dự thảo (tabid 1119) -> chọn Công văn
//   -> điền trích yếu -> tải PDF lên ô "Tệp nội dung dự thảo" -> bấm "Ghi lại".
//
//   node vbdi_nhap_auto.mjs "C:\duong\dan\du-thao.docx" --trich-yeu "V/v ..." --headed
//
// ĐĂNG NHẬP: script KHÔNG cầm mật khẩu, KHÔNG có file mật khẩu nào.
// Đăng nhập là bước tay 1 lần: chạy với --headed, script mở trang đăng nhập
// và chờ (mặc định 10 phút) để người dùng tự đăng nhập trong cửa sổ đó,
// hồ sơ trình duyệt (profile) sẽ nhớ phiên cho các lần sau.
//
// AN TOÀN — NÚT GHI LẠI: mặc định script DỪNG Ở BẢN XEM TRƯỚC, không bấm
// "Ghi lại". Chỉ khi chạy với --save thì mới bấm đúng 1 lần, rồi chờ
// thông báo "Thêm mới thành công" và báo lại.
//
// Cài đặt 1 lần trong thư mục chứa file này:
//   npm install
//   npx playwright install chromium
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import path from "node:path";
import fs from "node:fs";
import { chromium } from "playwright";

const execFileAsync = promisify(execFile);
const BASE = "https://congchuc.quangninh.gov.vn";
const TRANG_CHU = `${BASE}/Default.aspx?tabid=56`;
const NHAP_DU_THAO = `${BASE}/Default.aspx?tabid=1119`;
const LOGIN_URL = `${BASE}/sso/Login.aspx`;
const DON_VI = "Bệnh viện Sản nhi Quảng Ninh";
const __dirname = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));

function layThamSo(argv) {
  const a = { trichYeu: "", outDir: "", profileDir: "", headed: false, loginWait: 600, save: false, docx: "" };
  for (let i = 2; i < argv.length; i++) {
    const x = argv[i];
    if (x === "--trich-yeu") a.trichYeu = argv[++i] ?? "";
    else if (x === "--out-dir") a.outDir = argv[++i] ?? "";
    else if (x === "--profile-dir") a.profileDir = argv[++i] ?? "";
    else if (x === "--headed") a.headed = true;
    else if (x === "--login-wait") a.loginWait = Number(argv[++i] ?? 600);
    else if (x === "--save") a.save = true;
    else if (!x.startsWith("--") && !a.docx) a.docx = x;
  }
  return a;
}

async function chuanBiPdf(docx, outDir) {
  const ps1 = path.join(__dirname, "docx_to_pdf.ps1");
  console.log(`[..] Chuyển ${path.basename(docx)} sang PDF bằng Word`);
  const { stdout } = await execFileAsync("powershell", [
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1,
    "-Docx", docx, "-OutDir", outDir,
  ], { timeout: 300000 });
  const info = JSON.parse(stdout.trim().split("\n").pop());
  console.log(`[ok] PDF: ${info.pdf} (${info.pages} trang)`);
  return info;
}

async function daDangNhap(page) {
  try { return await page.locator("text=Thoát").first.isVisible({ timeout: 3000 }); }
  catch { return false; }
}

async function choDangNhap(page, loginWait) {
  await page.goto(LOGIN_URL);
  console.log("[!!] Chưa đăng nhập. Hãy đăng nhập bằng tài khoản của anh trong cửa sổ trình duyệt vừa mở, script đang chờ...");
  console.log(`     Chờ tối đa ${loginWait} giây (script không nhập mật khẩu hộ).`);
  const het = Date.now() + loginWait * 1000;
  while (Date.now() < het) {
    if (await daDangNhap(page)) { console.log("[ok] Đã đăng nhập."); return true; }
    await new Promise((r) => setTimeout(r, 5000));
    await page.reload({ waitUntil: "domcontentloaded" }).catch(() => {});
  }
  return false;
}

async function chonDonVi(page) {
  await page.goto(TRANG_CHU);
  await page.waitForTimeout(1500);
  for (const sel of await page.locator("select").all()) {
    let opts = [];
    try { opts = await sel.locator("option").allTextContents(); } catch { continue; }
    if (opts.some((o) => o.includes(DON_VI))) {
      if (await sel.isDisabled()) { console.log(`[ok] Đơn vị đã là ${DON_VI} (ô bị khóa).`); return; }
      await sel.selectOption({ label: DON_VI });
      await page.waitForTimeout(1500);
      console.log(`[ok] Đã chọn đơn vị ${DON_VI}.`);
      return;
    }
  }
  console.log("[!!] Không thấy ô chọn đơn vị ở trang chủ — kiểm tra lại đơn vị trước khi ghi.");
}

async function chonLoaiCongVan(page) {
  for (const sel of await page.locator("select").all()) {
    try {
      const opts = await sel.locator("option").allTextContents();
      if (opts.some((o) => o.includes("Công văn"))) {
        await sel.selectOption({ label: "Công văn" });
        console.log("[ok] Loại văn bản: Công văn (qua ô select).");
        return;
      }
    } catch { /* thử cách khác */ }
  }
  const o = page.locator("xpath=//*[contains(normalize-space(),'Tên loại văn bản')]/following::input[1]");
  await o.click();
  await o.fill("Công văn");
  await page.waitForTimeout(1000);
  await page.locator("text=Công văn").last.click();
  await page.waitForTimeout(800);
  console.log("[ok] Loại văn bản: Công văn (qua combobox).");
}

async function docGiaTri(page, nhan) {
  try { return (await page.getByLabel(nhan, { exact: false }).first.inputValue())?.trim() ?? ""; }
  catch { return ""; }
}

async function main() {
  const a = layThamSo(process.argv);
  if (!a.docx || !fs.existsSync(a.docx)) { console.error(`Lỗi: không thấy file ${a.docx}`); process.exit(1); }
  const outDir = a.outDir || process.cwd();
  fs.mkdirSync(outDir, { recursive: true });
  const info = await chuanBiPdf(path.resolve(a.docx), path.resolve(outDir));
  const trichYeu = (a.trichYeu || info.trich_yeu_goi_y || "").trim();
  if (!trichYeu) { console.error('Lỗi: chưa có trích yếu — chạy lại với --trich-yeu "V/v ...".'); process.exit(1); }

  const profile = a.profileDir || path.join(process.env.LOCALAPPDATA || ".", "ccvc-playwright");
  const ctx = await chromium.launchPersistentContext(profile, { headless: !a.headed, args: ["--no-sandbox"] });
  const page = ctx.pages()[0] ?? (await ctx.newPage());
  try {
    await page.goto(TRANG_CHU);
    await page.waitForTimeout(2000);
    if (!(await daDangNhap(page))) {
      if (!(await choDangNhap(page, a.loginWait))) {
        console.error("[!!] Hết giờ chờ đăng nhập — dừng, chưa ghi gì cả.");
        process.exit(2);
      }
    }
    await chonDonVi(page);
    await page.goto(NHAP_DU_THAO);
    await page.waitForTimeout(2000);
    const maTaiLieu = await docGiaTri(page, "Mã tài liệu");
    const ngay = await docGiaTri(page, "Ngày tháng văn bản");
    await chonLoaiCongVan(page);
    const oTrichYeu = page.getByLabel("Trích yếu", { exact: false }).first();
    if (await oTrichYeu.count()) await oTrichYeu.fill(trichYeu);
    else await page.locator("xpath=//*[contains(normalize-space(),'Trích yếu')]/following::textarea[1]").fill(trichYeu);
    const fileInputs = await page.locator("input[type=file]").all();
    if (!fileInputs.length) { console.error("Lỗi: không thấy ô chọn file trên trang."); process.exit(1); }
    await fileInputs[0].setInputFiles(info.pdf);
    await page.waitForTimeout(3000);
    console.log("[ok] Đã tải file lên, trang ghi nhận đính kèm.");
    console.log("\n===== BẢN XEM TRƯỚC (chưa ghi) =====");
    console.log(`Đơn vị: ${DON_VI}`);
    console.log(`Mã tài liệu: ${maTaiLieu || "(trang tự điền)"}`);
    console.log(`Ngày tháng văn bản: ${ngay || "(trang tự điền)"}`);
    console.log("Loại văn bản: Công văn");
    console.log(`Trích yếu: ${trichYeu}`);
    console.log(`File PDF: ${path.basename(info.pdf)} (${info.pages} trang)`);
    if (!a.save) {
      console.log('\n[!!] DỪNG TRƯỚC GHI LẠI. Chạy lại với --save để bấm "Ghi lại" thật.');
      process.exit(0);
    }
    await page.getByRole("button", { name: "Ghi lại" }).first.click();
    await page.waitForTimeout(4000);
    if (await page.locator("text=Thêm mới thành công").first.count()) {
      console.log("\n[ok] Thêm mới thành công!!");
      console.log(`Mã tài liệu: ${maTaiLieu || "(xem trên trang)"}`);
      console.log("Lưu ý: Mã tài liệu không phải số/ký hiệu văn bản đi; số văn bản đi (nếu có) xem ở sổ văn bản đi tabid 1121.");
      process.exit(0);
    }
    console.error("[!!] Không thấy thông báo thành công — kiểm tra lại trên trang, chưa chắc đã ghi xong.");
    process.exit(3);
  } finally {
    await ctx.close();
  }
}

main().catch((e) => { console.error("Lỗi:", e.message); process.exit(1); });
