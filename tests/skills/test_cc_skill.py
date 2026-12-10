"""Tests for the /cc skill's automated draft submission (congchuc_vbdi_nhap)."""

import importlib.util
import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO / "skills" / "cc" / "scripts" / "congchuc_vbdi_nhap.py"
SKILL_MD = REPO / "skills" / "cc" / "SKILL.md"


def _load_module():
    spec = importlib.util.spec_from_file_location("congchuc_vbdi_nhap", SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def mod():
    return _load_module()


def _make_fake_docx_module(paragraphs: list[str]) -> types.ModuleType:
    fake_docx = types.ModuleType("docx")

    class _FakeDoc:
        def __init__(self, _path):
            self.paragraphs = [types.SimpleNamespace(text=t) for t in paragraphs]

    fake_docx.Document = _FakeDoc
    return fake_docx


def _make_mock_locator(count: int = 1, text_value: str = "", visible: bool = True, all_items=None):
    loc = MagicMock()
    loc.first = loc
    loc.last = loc
    loc.count.return_value = count
    loc.input_value.return_value = text_value
    loc.is_visible.return_value = visible
    loc.all.return_value = all_items if all_items is not None else []
    return loc


def _make_mock_page(*, saved_ok: bool = True, has_file_input: bool = True, has_select: bool = True):
    page = MagicMock()
    page.url = "https://congchuc.quangninh.gov.vn/Default.aspx?tabid=1119"
    page.query_selector.return_value = None

    file_input = MagicMock()
    file_loc = _make_mock_locator(all_items=[file_input] if has_file_input else [])

    select_opt_loc = MagicMock()
    select_opt_loc.all_text_contents.return_value = ["Công văn", "Thông báo"]
    select_item = MagicMock()
    select_item.locator.return_value = select_opt_loc
    select_item.is_disabled.return_value = False
    select_loc = _make_mock_locator(all_items=[select_item] if has_select else [])

    success_loc = _make_mock_locator(count=1 if saved_ok else 0)
    thoat_loc = _make_mock_locator(count=1, visible=True)

    def _locator(selector):
        if selector == "input[type=file]":
            return file_loc
        if selector == "select":
            return select_loc
        if selector == "text=Thêm mới thành công":
            return success_loc
        if selector == "text=Thoát":
            return thoat_loc
        return _make_mock_locator(count=1)

    page.locator.side_effect = _locator

    label_map = {
        "Mã tài liệu": _make_mock_locator(text_value="1421/DT-SNQN"),
        "Ngày tháng văn bản": _make_mock_locator(text_value="10/12/2026"),
        "Trích yếu": _make_mock_locator(count=1),
    }
    page.get_by_label.side_effect = lambda lbl, exact=False: label_map.get(lbl, _make_mock_locator(count=0))

    save_btn = _make_mock_locator(count=1)
    page.get_by_role.return_value = save_btn
    return page, save_btn, file_input, label_map["Trích yếu"]


def test_goi_y_trich_yeu_prefers_vv_and_skips_headers(mod, monkeypatch, tmp_path):
    docx_file = tmp_path / "draft.docx"
    docx_file.write_bytes(b"fake")

    monkeypatch.setitem(
        sys.modules,
        "docx",
        _make_fake_docx_module([
            "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM",
            "BỆNH VIỆN SẢN NHI QUẢNG NINH",
            "Số: 123/BVSN-HC",
            "V/v cử cán bộ tham gia tập huấn",
            "Kính gửi: Sở Y tế",
        ]),
    )
    assert mod.goi_y_trich_yeu(docx_file) == "V/v cử cán bộ tham gia tập huấn"

    monkeypatch.setitem(
        sys.modules,
        "docx",
        _make_fake_docx_module([
            "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM",
            "Độc lập - Tự do - Hạnh phúc",
            "Báo cáo kết quả kiểm tra quý IV",
        ]),
    )
    assert mod.goi_y_trich_yeu(docx_file) == "Báo cáo kết quả kiểm tra quý IV"


def test_prepare_document_rejects_missing_and_legacy_doc(mod, tmp_path):
    with pytest.raises(FileNotFoundError):
        mod.prepare_document(tmp_path / "missing.docx")

    old_doc = tmp_path / "legacy.doc"
    old_doc.write_bytes(b"legacy")
    with pytest.raises(ValueError, match=r"\.doc"):
        mod.prepare_document(old_doc)


def test_prepare_document_converts_docx_via_soffice(mod, monkeypatch, tmp_path):
    docx_file = tmp_path / "du-thao.docx"
    docx_file.write_bytes(b"fake-docx")
    out_dir = tmp_path / "out"

    monkeypatch.setitem(sys.modules, "docx", _make_fake_docx_module(["V/v báo cáo tháng 12"]))
    monkeypatch.setattr(mod.shutil, "which", lambda name: "/usr/bin/soffice" if name == "soffice" else None)

    def _fake_run(cmd, **_kwargs):
        if cmd[0].endswith("soffice"):
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "du-thao.pdf").write_bytes(b"%PDF-1.4\ncontent\n")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        if cmd[0] == "pdfinfo":
            return types.SimpleNamespace(returncode=0, stdout="Pages:          3\n", stderr="")
        raise AssertionError(f"Unexpected subprocess: {cmd}")

    monkeypatch.setattr(mod.subprocess, "run", _fake_run)
    info = mod.prepare_document(docx_file, out_dir=out_dir)

    assert Path(info["pdf"]).name == "du-thao.pdf"
    assert info["pdf_bytes"] > 0
    assert info["pages"] == 3
    assert info["trich_yeu_goi_y"] == "V/v báo cáo tháng 12"


def test_prepare_document_accepts_pdf_directly(mod, monkeypatch, tmp_path):
    pdf_file = tmp_path / "ready.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\nhello\n")

    monkeypatch.setattr(
        mod.subprocess,
        "run",
        lambda cmd, **_kw: types.SimpleNamespace(returncode=0, stdout="Pages: 2\n", stderr=""),
    )
    info = mod.prepare_document(pdf_file, trich_yeu="V/v gửi báo cáo")
    assert info["pdf"] == str(pdf_file)
    assert info["pages"] == 2
    assert info["trich_yeu_goi_y"] == "V/v gửi báo cáo"


def test_proxy_from_env_and_load_hermes_env(mod, monkeypatch, tmp_path):
    home = tmp_path / ".hermes"
    home.mkdir()
    (home / ".env").write_text(
        "CONGVAN_USER=tester\nCONGVAN_PASS=secret\nCONGVAN_UNIT=2256\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("CONGVAN_USER", raising=False)
    monkeypatch.delenv("CONGVAN_PASS", raising=False)
    monkeypatch.delenv("CONGVAN_UNIT", raising=False)

    cfg = mod.load_hermes_env()
    assert cfg["username"] == "tester"
    assert cfg["password"] == "secret"
    assert cfg["default_unit"] == "2256"

    monkeypatch.setenv("HTTPS_PROXY", "http://u1:p1@proxy.local:8080")
    assert mod.proxy_from_env() == {
        "server": "http://proxy.local:8080",
        "username": "u1",
        "password": "p1",
    }
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    monkeypatch.delenv("https_proxy", raising=False)
    assert mod.proxy_from_env() is None


def test_submit_draft_preview_never_clicks_save(mod, tmp_path, capsys):
    pdf_file = tmp_path / "sample.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")
    page, save_btn, file_input, trich_yeu_loc = _make_mock_page()

    rc = mod.submit_draft(
        page,
        base_url="https://congchuc.quangninh.gov.vn",
        pdf_path=pdf_file,
        pages=2,
        trich_yeu="V/v thử nghiệm xem trước",
        save=False,
    )
    out = capsys.readouterr().out
    assert rc == 0
    trich_yeu_loc.fill.assert_called_once_with("V/v thử nghiệm xem trước")
    file_input.set_input_files.assert_called_once_with(str(pdf_file))
    save_btn.click.assert_not_called()
    assert "BẢN XEM TRƯỚC (chưa ghi)" in out
    assert "1421/DT-SNQN" in out


def test_submit_draft_with_save_clicks_once_and_checks_confirmation(mod, tmp_path, capsys):
    pdf_file = tmp_path / "sample.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")

    page_ok, save_btn_ok, _, _ = _make_mock_page(saved_ok=True)
    rc_ok = mod.submit_draft(
        page_ok,
        base_url="https://congchuc.quangninh.gov.vn",
        pdf_path=pdf_file,
        pages=1,
        trich_yeu="V/v phát hành chính thức",
        save=True,
    )
    out_ok = capsys.readouterr().out
    assert rc_ok == 0
    save_btn_ok.click.assert_called_once()
    assert "Thêm mới thành công" in out_ok

    page_fail, save_btn_fail, _, _ = _make_mock_page(saved_ok=False)
    rc_fail = mod.submit_draft(
        page_fail,
        base_url="https://congchuc.quangninh.gov.vn",
        pdf_path=pdf_file,
        pages=1,
        trich_yeu="V/v lỗi lưu",
        save=True,
    )
    assert rc_fail == 3
    save_btn_fail.click.assert_called_once()


def test_submit_draft_missing_file_input_returns_error(mod, tmp_path):
    pdf_file = tmp_path / "sample.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")
    page, save_btn, _, _ = _make_mock_page(has_file_input=False)

    rc = mod.submit_draft(
        page,
        base_url="https://congchuc.quangninh.gov.vn",
        pdf_path=pdf_file,
        pages=1,
        trich_yeu="V/v thiếu ô tải file",
        save=True,
    )
    assert rc == 1
    save_btn.click.assert_not_called()


def test_main_prep_only_and_missing_trich_yeu(mod, monkeypatch, tmp_path, capsys):
    pdf_file = tmp_path / "doc.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setattr(
        mod,
        "prepare_document",
        lambda *_a, **_kw: {
            "input": str(pdf_file),
            "docx": "",
            "pdf": str(pdf_file),
            "pdf_bytes": 9,
            "pages": 1,
            "trich_yeu_goi_y": "V/v tự động",
        },
    )
    flow_mock = MagicMock(return_value=0)
    monkeypatch.setattr(mod, "run_playwright_flow", flow_mock)

    rc_prep = mod.main([str(pdf_file), "--prep-only"])
    assert rc_prep == 0
    flow_mock.assert_not_called()
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["trich_yeu_goi_y"] == "V/v tự động"

    monkeypatch.setattr(
        mod,
        "prepare_document",
        lambda *_a, **_kw: {
            "input": str(pdf_file),
            "docx": "",
            "pdf": str(pdf_file),
            "pdf_bytes": 9,
            "pages": 1,
            "trich_yeu_goi_y": "",
        },
    )
    rc_empty = mod.main([str(pdf_file)])
    assert rc_empty == 1
    flow_mock.assert_not_called()


def test_run_playwright_flow_auto_login_saves_storage_and_submits(mod, monkeypatch, tmp_path):
    home = tmp_path / ".hermes"
    home.mkdir()
    pdf_file = tmp_path / "doc.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")

    page, save_btn, _, _ = _make_mock_page(saved_ok=True)
    ctx = MagicMock()
    ctx.new_page.return_value = page
    browser = MagicMock()
    browser.new_context.return_value = ctx

    pw_instance = MagicMock()
    pw_instance.chromium.launch.return_value = browser
    pw_cm = MagicMock()
    pw_cm.__enter__.return_value = pw_instance
    pw_cm.__exit__.return_value = False

    fake_sync_pw_mod = types.ModuleType("playwright.sync_api")
    fake_sync_pw_mod.sync_playwright = lambda: pw_cm
    fake_pw_pkg = types.ModuleType("playwright")
    fake_pw_pkg.sync_api = fake_sync_pw_mod
    monkeypatch.setitem(sys.modules, "playwright", fake_pw_pkg)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_sync_pw_mod)

    args = mod.build_parser().parse_args([str(pdf_file)])
    cfg = {
        "hermes_home": str(home),
        "base_url": "https://congchuc.quangninh.gov.vn",
        "username": "u1",
        "password": "p1",
        "default_unit": "2256",
    }
    info = {"pdf": str(pdf_file), "pages": 1}

    rc = mod.run_playwright_flow(args, info, "V/v auto login", cfg)
    assert rc == 0
    page.fill.assert_any_call("#IDToken1", "u1")
    page.fill.assert_any_call("#IDToken2", "p1")
    page.click.assert_any_call("#btnLogin")
    ctx.storage_state.assert_called_once()
    save_btn.click.assert_not_called()


def test_skill_md_documents_vbdi_nhap_and_safety_gate():
    content = SKILL_MD.read_text(encoding="utf-8")
    assert "congchuc_vbdi_nhap.py" in content
    assert "/cc vbdi-nhap" in content
    assert "--save" in content
