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

    save_btn = _make_mock_locator(count=1)
    page.get_by_role.return_value = save_btn

    def _locator(selector, **_kwargs):
        if selector == "input[type=file]":
            return file_loc
        if selector == "input[id$='radAsyncUploadfile0'], input.ruFileInput":
            return _make_mock_locator(count=0)
        if selector == "select":
            return select_loc
        if selector == "[id$='btnSave']":
            return save_btn
        if selector == "[id$='btnChuyen']":
            return _make_mock_locator(count=0)
        if selector == "text=Thoát":
            return thoat_loc
        if selector.startswith("text="):
            return success_loc
        return _make_mock_locator(count=1)

    page.locator.side_effect = _locator

    label_map = {
        "Mã tài liệu": _make_mock_locator(text_value="1421/DT-SNQN"),
        "Ngày tháng văn bản": _make_mock_locator(text_value="10/12/2026"),
        "Trích yếu": _make_mock_locator(count=1),
    }
    page.get_by_label.side_effect = lambda lbl, exact=False: label_map.get(lbl, _make_mock_locator(count=0))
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


def test_detect_doc_type_and_trich_yeu_for_quyet_dinh(mod, monkeypatch, tmp_path):
    docx_file = tmp_path / "qd.docx"
    docx_file.write_bytes(b"fake")

    monkeypatch.setitem(
        sys.modules,
        "docx",
        _make_fake_docx_module([
            "SỞ Y TẾ TỈNH QUẢNG NINH",
            "BỆNH VIỆN SẢN NHI QUẢNG NINH",
            "QUYẾT ĐỊNH",
            "Về việc ban hành quy chế làm việc",
            "GIÁM ĐỐC BỆNH VIỆN",
        ]),
    )
    assert mod.detect_doc_type(docx_file) == "Quyết định"
    assert mod.goi_y_trich_yeu(docx_file) == "Về việc ban hành quy chế làm việc"

    monkeypatch.setitem(
        sys.modules,
        "docx",
        _make_fake_docx_module([
            "BỆNH VIỆN SẢN NHI QUẢNG NINH",
            "Kính gửi: Sở Y tế Quảng Ninh",
            "Căn cứ Quyết định số 10/QĐ-SYT ngày 01/01/2026...",
        ]),
    )
    assert mod.detect_doc_type(docx_file) == "Công văn"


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
    info = {"pdf": str(pdf_file), "pages": 1, "loai_van_ban_goi_y": "Quyết định"}

    rc = mod.run_playwright_flow(args, info, "Về việc ban hành quy chế", cfg)
    assert rc == 0
    page.fill.assert_any_call("#IDToken1", "u1")
    page.fill.assert_any_call("#IDToken2", "p1")
    page.click.assert_any_call("#btnLogin")
    ctx.storage_state.assert_called_once()
    save_btn.click.assert_not_called()


def test_select_doc_type_matches_quyet_dinh_case_insensitive(mod):
    select_opt_loc = MagicMock()
    select_opt_loc.all_text_contents.return_value = ["Công văn", " Quyết định ", "Tờ trình"]
    select_item = MagicMock()
    select_item.locator.return_value = select_opt_loc
    select_loc = _make_mock_locator(all_items=[select_item])

    page = MagicMock()
    page.locator.return_value = select_loc

    mod.select_doc_type(page, "quyết định")
    select_item.select_option.assert_called_once_with(label=" Quyết định ")


def test_skill_md_documents_vbdi_nhap_and_safety_gate():
    content = SKILL_MD.read_text(encoding="utf-8")
    assert "congchuc_vbdi_nhap.py" in content
    assert "/cc vbdi-nhap" in content
    assert "--save" in content


def test_click_chuyen_and_confirm_accepts_radconfirm(mod):
    page = MagicMock()
    chuyen_btn = _make_mock_locator(count=1)
    rw_dialog = _make_mock_locator(count=1)
    ok_btn = _make_mock_locator(count=1)
    ok_btn.filter.return_value = ok_btn

    def _locator(selector, **_kwargs):
        if selector == "[id$='btnChuyen']":
            return chuyen_btn
        if selector == ".rwDialogPopup, .rwDialog":
            return rw_dialog
        return ok_btn

    page.locator.side_effect = _locator
    assert mod.click_chuyen_and_confirm(page) is True
    chuyen_btn.click.assert_called_once()
    ok_btn.click.assert_called_once()


def test_open_draft_from_1307_opens_matching_ma_tai_lieu(mod):
    page = MagicMock()
    link = _make_mock_locator(count=1)
    link.inner_text.return_value = "1430/DT-SNQN"
    page.locator.return_value = link

    chosen = mod.open_draft_from_1307(page, "https://congchuc.quangninh.gov.vn", "1430/DT-SNQN")
    assert chosen == "1430/DT-SNQN"
    page.goto.assert_called_once_with(
        "https://congchuc.quangninh.gov.vn/Default.aspx?tabid=1307",
        wait_until="domcontentloaded",
        timeout=45000,
    )
    link.click.assert_called_once()


def test_select_nguoi_nhan_chu_tri_checks_checkbox_without_submitting(mod, capsys):
    page = MagicMock()
    tab = _make_mock_locator(count=1)
    expand_btn = _make_mock_locator(count=1)
    group_row = _make_mock_locator(count=1)
    group_row.locator.return_value = expand_btn

    chu_tri_cb = MagicMock()
    chu_tri_cb.first = chu_tri_cb
    chu_tri_cb.is_checked.side_effect = [False, True]
    person_row = _make_mock_locator(count=1)
    person_row.filter.return_value = person_row
    person_row.locator.return_value = chu_tri_cb

    def _locator(selector, **_kwargs):
        if selector == "a.rtsLink":
            return tab
        if selector == "tr.rgGroupHeader":
            return group_row
        return person_row

    page.locator.side_effect = _locator
    ok = mod.select_nguoi_nhan_chu_tri(page, "Phòng Tổ chức hành chính", "Nguyễn Thị Phương Quỳnh")
    out = capsys.readouterr().out
    assert ok is True
    tab.click.assert_called_once()
    expand_btn.click.assert_called_once()
    chu_tri_cb.check.assert_called_once()
    assert "chưa ấn nút 'Chuyển' cuối cùng" in out


def test_recipients_cache_per_unit_and_accent_insensitive_match(mod, tmp_path):
    cache_path = mod.get_recipients_cache_path(str(tmp_path))
    mod.update_unit_recipients_cache(
        cache_path,
        "2256",
        ["Phòng Tổ chức hành chính", "Phòng Kế hoạch tổng hợp"],
        {
            "Phòng Tổ chức hành chính": ["Nguyễn Thị Phương Quỳnh", "Nguyễn Văn Hùng"],
            "Phòng Kế hoạch tổng hợp": ["Trần Văn Hùng"],
        },
    )
    mod.update_unit_recipients_cache(
        cache_path,
        "226",
        ["Văn phòng Sở"],
        {"Văn phòng Sở": ["Lê Thị Mai"]},
    )

    loaded = mod.load_recipients_cache(cache_path)
    assert "2256" in loaded and "226" in loaded
    assert loaded["226"]["phong_ban"] == ["Văn phòng Sở"]

    dept, person = mod.resolve_recipient_from_cache(loaded["2256"], "to chuc hanh chinh", "quynh")
    assert dept == "Phòng Tổ chức hành chính"
    assert person == "Nguyễn Thị Phương Quỳnh"

    with pytest.raises(ValueError, match="2 người nhận khớp"):
        mod.resolve_recipient_from_cache(loaded["2256"], "", "hung")


def test_select_nguoi_nhan_department_only_and_phoihop_role(mod):
    page = MagicMock()
    tab = _make_mock_locator(count=1)
    cb = MagicMock()
    cb.first = cb
    cb.is_checked.side_effect = [False, True]
    dept_row = _make_mock_locator(count=1)
    dept_row.filter.return_value = dept_row
    dept_row.locator.return_value = cb

    def _locator(selector, **_kwargs):
        if selector == "a.rtsLink":
            return tab
        return dept_row

    page.locator.side_effect = _locator
    ok = mod.select_nguoi_nhan(page, phong_ban="Phòng Tổ chức hành chính", nguoi_nhan="", vai_tro="phoihop")
    assert ok is True
    cb.check.assert_called_once()


def test_main_list_recipients_uses_cache_without_playwright(mod, monkeypatch, tmp_path, capsys):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("CONGVAN_UNIT", "2256")
    cache_path = mod.get_recipients_cache_path(str(home))
    mod.update_unit_recipients_cache(
        cache_path,
        "2256",
        ["Phòng Tổ chức hành chính"],
        {"Phòng Tổ chức hành chính": ["Nguyễn Thị Phương Quỳnh"]},
    )
    flow_mock = MagicMock()
    monkeypatch.setattr(mod, "run_playwright_flow", flow_mock)

    rc = mod.main(["--list-recipients"])
    assert rc == 0
    flow_mock.assert_not_called()
    data = json.loads(capsys.readouterr().out)
    assert data["unit"] == "2256"
    assert data["nguoi_dung"]["Phòng Tổ chức hành chính"] == ["Nguyễn Thị Phương Quỳnh"]


def _make_fake_docx_with_tables(paragraphs: list[str], table_cells: list[str]):
    fake_docx = types.ModuleType("docx")

    class _FakeDoc:
        def __init__(self, _path):
            self.paragraphs = [types.SimpleNamespace(text=t) for t in paragraphs]
            cell_objs = [types.SimpleNamespace(text=c) for c in table_cells]
            self.tables = [types.SimpleNamespace(rows=[types.SimpleNamespace(cells=cell_objs)])]

    fake_docx.Document = _FakeDoc
    return fake_docx


def test_extract_doc_date_handles_full_partial_and_empty_dates(mod, monkeypatch, tmp_path):
    docx_file = tmp_path / "date.docx"
    docx_file.write_bytes(b"fake")

    # Full date inside header table
    monkeypatch.setitem(
        sys.modules,
        "docx",
        _make_fake_docx_with_tables(
            ["V/v báo cáo"],
            ["BỆNH VIỆN SẢN NHI QUẢNG NINH", "Quảng Ninh, ngày 09 tháng 12 năm 2026"],
        ),
    )
    assert mod.extract_doc_date(docx_file) == {
        "day": 9,
        "month": 12,
        "year": 2026,
        "raw": "ngày 09 tháng 12 năm 2026",
    }

    # Missing day only
    monkeypatch.setitem(
        sys.modules,
        "docx",
        _make_fake_docx_module(["Quảng Ninh, ngày ... tháng 11 năm 2026"]),
    )
    assert mod.extract_doc_date(docx_file) == {
        "day": None,
        "month": 11,
        "year": 2026,
        "raw": "ngày ... tháng 11 năm 2026",
    }

    # Missing day and month
    monkeypatch.setitem(
        sys.modules,
        "docx",
        _make_fake_docx_module(["Quảng Ninh, ngày   tháng   năm 2026"]),
    )
    assert mod.extract_doc_date(docx_file) == {
        "day": None,
        "month": None,
        "year": 2026,
        "raw": "ngày   tháng   năm 2026",
    }

    # All missing
    monkeypatch.setitem(
        sys.modules,
        "docx",
        _make_fake_docx_module(["Quảng Ninh, ngày ... tháng ... năm ..."]),
    )
    assert mod.extract_doc_date(docx_file) == {
        "day": None,
        "month": None,
        "year": None,
        "raw": "ngày ... tháng ... năm ...",
    }


def test_resolve_doc_date_all_cases(mod):
    assert mod.resolve_doc_date(
        {"day": 9, "month": 12, "year": 2026},
        default_page_date="10/12/2026",
    ) == ("09/12/2026", "trích từ văn bản dự thảo")

    val_day, note_day = mod.resolve_doc_date(
        {"day": None, "month": 11, "year": 2026},
        default_page_date="10/12/2026",
    )
    assert val_day == "10/11/2026"
    assert "trống ngày" in note_day

    val_dm, note_dm = mod.resolve_doc_date(
        {"day": None, "month": None, "year": 2025},
        default_page_date="10/12/2026",
    )
    assert val_dm == "10/12/2025"
    assert "trống ngày, tháng" in note_dm

    val_empty, note_empty = mod.resolve_doc_date(
        {"day": None, "month": None, "year": None},
        default_page_date="10/12/2026",
    )
    assert val_empty == "10/12/2026"
    assert "giữ mặc định" in note_empty

    assert mod.resolve_doc_date(
        {"day": None, "month": None, "year": None},
        override_date="5/12/2026",
        default_page_date="10/12/2026",
    ) == ("05/12/2026", "theo --ngay")

    with pytest.raises(ValueError, match="--ngay"):
        mod.resolve_doc_date({}, override_date="2026-12-05")


def test_submit_draft_updates_date_when_extracted_differs(mod, tmp_path):
    pdf_file = tmp_path / "sample.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")
    page, _, _, _ = _make_mock_page()

    rc = mod.submit_draft(
        page,
        base_url="https://congchuc.quangninh.gov.vn",
        pdf_path=pdf_file,
        pages=1,
        trich_yeu="V/v kiểm tra ngày",
        date_parts={"day": 9, "month": 12, "year": 2026},
        save=False,
    )
    assert rc == 0
    page.evaluate.assert_called_once()


def test_select_nguoi_nhan_confirm_chuyen_gate(mod):
    page = MagicMock()
    page.url = "https://congchuc.quangninh.gov.vn/Default.aspx?tabid=1119"
    tab = _make_mock_locator(count=1)
    cb = MagicMock()
    cb.first = cb
    cb.is_checked.side_effect = [False, True]
    dept_row = _make_mock_locator(count=1)
    dept_row.filter.return_value = dept_row
    dept_row.locator.return_value = cb
    final_btn = _make_mock_locator(count=1)

    def _locator(selector, **_kwargs):
        if selector == "a.rtsLink":
            return tab
        if selector == "[id$='btnChuyen']":
            return final_btn
        return dept_row

    page.locator.side_effect = _locator
    ok = mod.select_nguoi_nhan(
        page,
        phong_ban="Phòng Tổ chức hành chính",
        nguoi_nhan="",
        vai_tro="chutri",
        confirm_chuyen=True,
    )
    assert ok is True
    final_btn.click.assert_called_once()


def test_list_drafts_1307_extracts_rows(mod):
    page = MagicMock()
    row = MagicMock()
    row.is_visible.return_value = True
    cells = [
        MagicMock(inner_text=lambda val=t: val)
        for t in ["1", "1434/DT-SNQN", "Nguyễn Huy Phong", "Phòng Tổ chức hành chính", "YÊU CẦU BÁO GIÁ", "07/12/2026"]
    ]
    td_loc = MagicMock()
    td_loc.all.return_value = cells
    ma_link = _make_mock_locator(count=1)
    ma_link.inner_text.return_value = "1434/DT-SNQN"

    def _row_locator(sel, **_kwargs):
        if sel == "td":
            return td_loc
        if sel == "a[id*='lbMaTaiLieu']":
            return ma_link
        return _make_mock_locator(count=0)

    row.locator.side_effect = _row_locator
    rows_loc = _make_mock_locator(all_items=[row])
    page.locator.return_value = rows_loc

    drafts = mod.list_drafts_1307(page, "https://congchuc.quangninh.gov.vn")
    assert len(drafts) == 1
    assert drafts[0]["ma_tai_lieu"] == "1434/DT-SNQN"
    assert drafts[0]["trich_yeu"] == "YÊU CẦU BÁO GIÁ"
    assert drafts[0]["ngay_van_ban"] == "07/12/2026"


def test_view_quy_trinh_1307_reads_popup_frame(mod):
    page = MagicMock()
    qt_btn = _make_mock_locator(count=1)
    row_loc = _make_mock_locator(count=1)
    row_loc.filter.return_value = row_loc
    row_loc.locator.return_value = qt_btn
    page.locator.return_value = row_loc

    popup_frame = MagicMock()
    popup_frame.locator.return_value.inner_text.return_value = "1. Nguyễn Huy Phong - Chuyển xử lý\n2. mactuananh - Đang xử lý"
    page.frames = [MagicMock(), popup_frame]

    steps = mod.view_quy_trinh_1307(page, "https://congchuc.quangninh.gov.vn", "1434/DT-SNQN")
    qt_btn.click.assert_called_once()
    assert steps == ["1. Nguyễn Huy Phong - Chuyển xử lý", "2. mactuananh - Đang xử lý"]


def test_update_draft_1307_respects_save_gate(mod, monkeypatch, tmp_path):
    pdf_file = tmp_path / "new.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")
    page, save_btn, file_input, _ = _make_mock_page()
    monkeypatch.setattr(mod, "open_draft_from_1307", lambda *_a, **_kw: "1434/DT-SNQN")

    rc_preview = mod.update_draft_1307(
        page,
        base_url="https://congchuc.quangninh.gov.vn",
        ma_tai_lieu="1434/DT-SNQN",
        pdf_path=pdf_file,
        pages=2,
        trich_yeu="V/v cập nhật",
        save=False,
    )
    assert rc_preview == 0
    file_input.set_input_files.assert_called_once_with(str(pdf_file))
    save_btn.click.assert_not_called()

    rc_save = mod.update_draft_1307(
        page,
        base_url="https://congchuc.quangninh.gov.vn",
        ma_tai_lieu="1434/DT-SNQN",
        pdf_path=pdf_file,
        pages=2,
        trich_yeu="V/v cập nhật",
        save=True,
    )
    assert rc_save == 0
    save_btn.click.assert_called_once()


def test_cancel_draft_1307_respects_confirm_cancel_gate(mod, monkeypatch):
    page = MagicMock()
    cancel_btn = _make_mock_locator(count=1)
    rw_dialog = _make_mock_locator(count=1)
    ok_btn = _make_mock_locator(count=1)
    ok_btn.filter.return_value = ok_btn

    def _locator(sel, **_kwargs):
        if sel == "[id$='btnHuy']":
            return cancel_btn
        if sel == ".rwDialogPopup, .rwDialog":
            return rw_dialog
        return ok_btn

    page.locator.side_effect = _locator
    page.get_by_label.return_value = _make_mock_locator(text_value="YÊU CẦU BÁO GIÁ")
    monkeypatch.setattr(mod, "open_draft_from_1307", lambda *_a, **_kw: "1434/DT-SNQN")

    rc_preview = mod.cancel_draft_1307(page, "https://congchuc.quangninh.gov.vn", "1434/DT-SNQN", confirm_cancel=False)
    assert rc_preview == 0
    cancel_btn.click.assert_not_called()

    rc_confirm = mod.cancel_draft_1307(page, "https://congchuc.quangninh.gov.vn", "1434/DT-SNQN", confirm_cancel=True)
    assert rc_confirm == 0
    cancel_btn.click.assert_called_once()
    ok_btn.click.assert_called_once()


def test_select_multiple_recipients_with_roles_and_but_phe(mod, capsys):
    page = MagicMock()
    tab = _make_mock_locator(count=1)
    expand_btn = _make_mock_locator(count=1)
    group_row = _make_mock_locator(count=1)
    group_row.locator.return_value = expand_btn

    cb = MagicMock()
    cb.first = cb
    cb.is_checked.side_effect = [False, True, False, True, False, True]
    note_input = _make_mock_locator(count=1)

    person_row = _make_mock_locator(count=1)
    person_row.filter.return_value = person_row

    def _row_loc(sel, **_kwargs):
        if "checkbox" in sel:
            return cb
        return note_input

    person_row.locator.side_effect = _row_loc

    def _locator(sel, **_kwargs):
        if sel == "a.rtsLink":
            return tab
        if sel == "tr.rgGroupHeader":
            return group_row
        return person_row

    page.locator.side_effect = _locator
    ok = mod.select_multiple_recipients(
        page,
        [
            ("Phòng Tổ chức hành chính", "mactuananh", "chutri"),
            ("Phòng Tổ chức hành chính", "Nguyễn Thị Phương Quỳnh", "phoihop"),
            ("Phòng Tổ chức hành chính", "Nguyễn Thị Bình", "thongbao"),
        ],
        but_phe="Kính chuyển xử lý gấp",
        confirm_chuyen=False,
    )
    out = capsys.readouterr().out
    assert ok is True
    # Phòng Tổ chức hành chính chỉ mở rộng 1 lần
    expand_btn.click.assert_called_once()
    assert cb.check.call_count == 3
    assert note_input.fill.call_count == 3
    note_input.fill.assert_called_with("Kính chuyển xử lý gấp")
    assert "Bút phê: Kính chuyển xử lý gấp" in out
    assert "chưa ấn nút 'Chuyển' cuối cùng" in out


def test_build_recipient_specs_parses_comma_and_repeated_flags(mod):
    unit_entry = {
        "phong_ban": ["Phòng Tổ chức hành chính"],
        "nguoi_dung": {
            "Phòng Tổ chức hành chính": ["mactuananh", "Nguyễn Thị Phương Quỳnh", "Nguyễn Thị Bình"]
        },
    }
    args = mod.build_parser().parse_args([
        "--chuyen-from-1307",
        "--phong-ban", "to chuc hanh chinh",
        "--nguoi-nhan", "mactuananh",
        "--phoihop", "quynh, binh",
        "--thongbao", "quynh",
    ])
    specs = mod._build_recipient_specs(args, unit_entry)
    assert specs == [
        ("Phòng Tổ chức hành chính", "mactuananh", "chutri"),
        ("Phòng Tổ chức hành chính", "Nguyễn Thị Phương Quỳnh", "phoihop"),
        ("Phòng Tổ chức hành chính", "Nguyễn Thị Bình", "phoihop"),
        ("Phòng Tổ chức hành chính", "Nguyễn Thị Phương Quỳnh", "thongbao"),
    ]


def test_submit_draft_with_optional_fields_and_phieu_trinh(mod, tmp_path):
    pdf_file = tmp_path / "sample.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")
    pt_file = tmp_path / "phieu_trinh.pdf"
    pt_file.write_bytes(b"%PDF-1.4\n")

    page, _, file_input, _ = _make_mock_page()
    pt_input = _make_mock_locator(count=1)
    auto_input = _make_mock_locator(count=1)
    add_btn = _make_mock_locator(count=1)
    combo_input = _make_mock_locator(count=1)

    orig_side_effect = page.locator.side_effect

    def _locator(sel, **_kwargs):
        if sel == "input[id$='radAsyncUploadPTfile0']":
            return pt_input
        if sel == "input[id$='AutoLienKetVanBan_Input']":
            return auto_input
        if sel == "[id$='addDSVanBanLienKet_input'], [id*='addDSVanBanLienKet']":
            return add_btn
        if sel in ("input[id$='ddlDoKhan_Input']", "input[id$='ddlNguoiKy_Input']"):
            return combo_input
        return orig_side_effect(sel, **_kwargs)

    page.locator.side_effect = _locator
    rc = mod.submit_draft(
        page,
        base_url="https://congchuc.quangninh.gov.vn",
        pdf_path=pdf_file,
        pages=1,
        trich_yeu="V/v trả lời công văn",
        do_khan="Khẩn",
        nguoi_ky="Giám đốc",
        lien_ket="2534",
        phieu_trinh_path=pt_file,
        save=False,
    )
    assert rc == 0
    auto_input.fill.assert_called_once_with("2534")
    add_btn.click.assert_called_once()
    file_input.set_input_files.assert_called_once_with(str(pdf_file))
    pt_input.set_input_files.assert_called_once_with(str(pt_file))


def test_congchuc_action_resolve_chuyen_target_and_skill_md(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    fake_lock = types.ModuleType("lock_playwright")
    fake_lock.launch_browser_locked = MagicMock()
    monkeypatch.setitem(sys.modules, "lock_playwright", fake_lock)
    fake_status = types.ModuleType("congvan_status")
    fake_status.load_state = MagicMock()
    fake_status.save_state = MagicMock()
    fake_status.update_status = MagicMock()
    monkeypatch.setitem(sys.modules, "congvan_status", fake_status)

    action_path = REPO / "skills" / "cc" / "scripts" / "congchuc_action.py"
    spec = importlib.util.spec_from_file_location("congchuc_action", action_path)
    act_mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(act_mod)

    unit_entry = {
        "phong_ban": ["Phòng Tổ chức hành chính", "Phòng Kế hoạch tổng hợp"],
        "nguoi_dung": {
            "Phòng Tổ chức hành chính": ["mactuananh", "Nguyễn Thị Phương Quỳnh"],
        },
    }

    assert act_mod.resolve_chuyen_target("mactuananh | Kính chuyển xử lý gấp", unit_entry) == (
        "Phòng Tổ chức hành chính",
        "mactuananh",
        "Kính chuyển xử lý gấp",
    )
    assert act_mod.resolve_chuyen_target("to chuc hanh chinh Báo cáo trước 15h", unit_entry) == (
        "Phòng Tổ chức hành chính",
        "",
        "Báo cáo trước 15h",
    )
    assert act_mod.resolve_chuyen_target("quynh", unit_entry) == (
        "Phòng Tổ chức hành chính",
        "Nguyễn Thị Phương Quỳnh",
        "Kính chuyển xử lý.",
    )
    assert "/cc chuyen" in SKILL_MD.read_text(encoding="utf-8")





