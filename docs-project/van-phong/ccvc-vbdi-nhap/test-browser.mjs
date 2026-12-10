// Kiểm tra nhanh: trình duyệt Playwright trên máy Windows có mở được cổng không.
import { chromium } from "playwright";
const b = await chromium.launch({ headless: true });
const p = await b.newPage();
await p.goto("https://congchuc.quangninh.gov.vn/Default.aspx?tabid=56", { timeout: 30000 });
console.log("TITLE:", await p.title());
console.log("URL:", p.url());
await b.close();
console.log("BROWSER OK");
