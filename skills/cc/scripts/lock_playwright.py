#!/usr/bin/env python3
import os
import sys
import glob
import time
import fcntl
import contextlib

# Đường dẫn lock cố định: ưu tiên thư mục state thực tế (/opt/data/cron/cong-van-den),
# nếu không có thì fallback về ~/.hermes hoặc /tmp.
# KHÔNG phụ thuộc vào việc người dùng hay script truyền HERMES_HOME=/tmp để tránh phân mảnh file lock.
_default_cron_dir = "/opt/data/cron/cong-van-den"
if os.path.exists(_default_cron_dir) and os.access(_default_cron_dir, os.W_OK):
    PLAYWRIGHT_LOCK_FILE = os.path.join(_default_cron_dir, ".playwright.lock")
else:
    _hermes_home = os.environ.get('HERMES_HOME', os.path.expanduser('~/.hermes'))
    _cron_dir = os.path.join(_hermes_home, 'cron', 'cong-van-den')
    if os.path.exists(_cron_dir) or os.path.exists(_hermes_home):
        PLAYWRIGHT_LOCK_FILE = os.path.join(_cron_dir, '.playwright.lock')
    else:
        PLAYWRIGHT_LOCK_FILE = "/tmp/cc-playwright.lock"

@contextlib.contextmanager
def lock_playwright_session(timeout=60, poll_interval=1):
    os.makedirs(os.path.dirname(PLAYWRIGHT_LOCK_FILE), exist_ok=True)
    lock_file = open(PLAYWRIGHT_LOCK_FILE, 'w')
    start = time.time()
    acquired = False
    try:
        while True:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except (BlockingIOError, OSError):
                if time.time() - start > timeout:
                    raise TimeoutError(
                        f'Cong cong chuc dang ban xu ly tac vu khac (cho qua {timeout}s). Vui long thu lai sau.'
                    )
                time.sleep(poll_interval)
        yield
    finally:
        if acquired:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
        lock_file.close()

def resolve_chromium_executable():
    """Resolve Chromium binary path from Hermes runtime, baked Docker path, or PLAYWRIGHT_BROWSERS_PATH."""
    try:
        from hermes_cli.browser_runtime import chromium_executable
        exe = chromium_executable()
        if exe and os.path.isfile(exe):
            return exe
    except Exception:
        pass

    baked = "/etc/hermes/chromium-executable-path"
    if os.path.isfile(baked):
        try:
            with open(baked, "r", encoding="utf-8-sig") as f:
                exe = f.read().strip()
            if exe and os.path.isfile(exe):
                return exe
        except OSError:
            pass

    browsers_root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/hermes/tools")
    if os.path.isdir(browsers_root):
        patterns = [
            os.path.join(browsers_root, "chromium-*", "chrome-linux64", "chrome"),
            os.path.join(browsers_root, "chromium-*", "chrome-linux", "chrome"),
            os.path.join(browsers_root, "chromium_headless_shell-*", "chrome-headless-shell-linux64", "chrome-headless-shell"),
            os.path.join(browsers_root, "chromium-*", "chrome-win64", "chrome.exe"),
        ]
        for pattern in patterns:
            for match in sorted(glob.glob(pattern)):
                if os.path.isfile(match):
                    return match
    return None

@contextlib.contextmanager
def launch_browser_locked(playwright, headless=True, args=None, timeout=60, **launch_kwargs):
    if args is None:
        args = ['--no-sandbox']
    if "executable_path" not in launch_kwargs:
        exe = resolve_chromium_executable()
        if exe:
            launch_kwargs["executable_path"] = exe
    with lock_playwright_session(timeout=timeout):
        browser = playwright.chromium.launch(headless=headless, args=args, **launch_kwargs)
        try:
            yield browser
        finally:
            try:
                browser.close()
            except Exception:
                pass