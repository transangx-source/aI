"""Khởi chạy scrcpy, tìm/focus cửa sổ, chụp vùng nội dung cửa sổ (Windows)."""
import ctypes
import io
import logging
import os
import shlex
import shutil
import subprocess
import time
from ctypes import wintypes
from pathlib import Path
from typing import Optional, Tuple

import mss
from PIL import Image

log = logging.getLogger("scrcpy")

LOG_DIR = Path(__file__).resolve().parent / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

user32 = ctypes.windll.user32


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(_POINT)]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.GetForegroundWindow.restype = wintypes.HWND


kernel32 = ctypes.windll.kernel32
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def set_dpi_aware() -> None:
    """Để toạ độ cửa sổ khớp với toạ độ pixel thật mà mss dùng (màn hình scale 125%/150%)."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001
        try:
            user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


# ----------------------------------------------------------------- adb / scrcpy
def check_adb() -> list:
    """Kiểm tra adb + có điện thoại ở trạng thái 'device'. Trả về danh sách serial."""
    if not shutil.which("adb"):
        raise RuntimeError("Không tìm thấy 'adb' trong PATH.")
    out = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=30).stdout
    rows = [ln.split() for ln in out.strip().splitlines()[1:] if ln.strip()]
    ok = [r[0] for r in rows if len(r) >= 2 and r[1] == "device"]
    if not ok:
        detail = ", ".join(f"{r[0]}={r[1]}" for r in rows if len(r) >= 2) or "không thấy thiết bị nào"
        raise RuntimeError(
            f"adb chưa thấy điện thoại sẵn sàng ({detail}). Kiểm tra cáp USB, USB debugging "
            "và hộp thoại 'Allow USB debugging' trên điện thoại."
        )
    return ok


def start_scrcpy(title: str, max_size: int = 960) -> subprocess.Popen:
    if not shutil.which("scrcpy"):
        raise RuntimeError("Không tìm thấy 'scrcpy' trong PATH (cần bản 3.0 trở lên).")
    cmd = [
        "scrcpy",
        "--gamepad=uhid",
        f"--max-size={max_size}",
        f"--window-title={title}",
    ]
    extra = os.getenv("SCRCPY_EXTRA", "").strip()
    if extra:
        cmd += shlex.split(extra)
    log.info("Chạy: %s", " ".join(cmd))
    out = open(LOG_DIR / "scrcpy.log", "wb")
    return subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT)


def stop_scrcpy(proc: Optional[subprocess.Popen]) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


def _tail_scrcpy_log(n: int = 15) -> str:
    try:
        lines = (LOG_DIR / "scrcpy.log").read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-n:])
    except Exception:  # noqa: BLE001
        return "(không đọc được logs/scrcpy.log)"


# ----------------------------------------------------------------- cửa sổ
def find_window(title: str) -> Optional[int]:
    """Tìm cửa sổ có tiêu đề KHỚP CHÍNH XÁC `title`. Trả về hwnd hoặc None."""
    found = []

    @_WNDENUMPROC
    def _cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if buf.value == title:
                    found.append(int(hwnd))
        return True

    user32.EnumWindows(_cb, 0)
    return found[0] if found else None


def wait_for_window(title: str, proc: Optional[subprocess.Popen] = None, timeout: float = 30.0) -> int:
    t0 = time.time()
    while time.time() - t0 < timeout:
        hwnd = find_window(title)
        if hwnd:
            time.sleep(0.5)  # chờ cửa sổ vẽ xong khung hình đầu
            return hwnd
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"scrcpy đã thoát (mã {proc.returncode}). Log cuối:\n{_tail_scrcpy_log()}")
        time.sleep(0.3)
    raise RuntimeError(f"Hết {timeout:.0f}s mà chưa thấy cửa sổ '{title}'. Log scrcpy:\n{_tail_scrcpy_log()}")


def ensure_scrcpy(title: str, max_size: int = 960, attach: bool = False):
    """Trả về (proc|None, hwnd). Nếu cửa sổ đã có sẵn thì dùng lại, không chạy scrcpy mới."""
    hwnd = find_window(title)
    if hwnd:
        log.info("Dùng lại cửa sổ scrcpy có sẵn '%s'.", title)
        return None, hwnd
    if attach:
        raise RuntimeError(f"Chế độ attach nhưng không thấy cửa sổ '{title}'.")
    serials = check_adb()
    log.info("Thiết bị adb: %s", ", ".join(serials))
    proc = start_scrcpy(title, max_size)
    try:
        hwnd = wait_for_window(title, proc)
    except Exception:
        stop_scrcpy(proc)
        raise
    return proc, hwnd


def focus_window(hwnd: int, tries: int = 3) -> bool:
    """Đưa cửa sổ lên foreground và XÁC NHẬN nó thật sự đang ở foreground.

    scrcpy chỉ nhận tay cầm khi được focus, và mss chụp màn hình thật nên nếu cửa sổ
    khác đang đè lên thì ảnh chụp sẽ là cửa sổ đó. Trả về False nếu thử `tries` lần vẫn thất bại.
    """
    if not user32.IsWindow(hwnd):
        return False
    cur_tid = kernel32.GetCurrentThreadId()
    for _ in range(tries):
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        fg = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(fg_tid and fg_tid != cur_tid and user32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            # Mẹo nhấn Alt để Windows cho phép SetForegroundWindow
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
        time.sleep(0.08)
        if int(user32.GetForegroundWindow() or 0) == hwnd:
            return True
    return False


def client_rect(hwnd: int) -> Tuple[int, int, int, int]:
    """(left, top, width, height) của VÙNG NỘI DUNG (không gồm thanh tiêu đề/viền), toạ độ màn hình."""
    rect = _RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    pt = _POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, rect.right - rect.left, rect.bottom - rect.top


# ----------------------------------------------------------------- chụp ảnh
def make_sct():
    """mss.MSS() (bản mới) hoặc mss.mss() (bản cũ)."""
    cls = getattr(mss, "MSS", None)
    return cls() if cls is not None else mss.mss()


def grab(sct, rect: Tuple[int, int, int, int]) -> Image.Image:
    left, top, width, height = rect
    if width <= 0 or height <= 0:
        raise RuntimeError("Vùng cửa sổ rỗng (đang minimize?).")
    shot = sct.grab({"left": left, "top": top, "width": width, "height": height})
    return Image.frombytes("RGB", shot.size, shot.rgb)


def encode_frame(img: Image.Image, width: int = 640, quality: int = 65) -> bytes:
    """Resize theo chiều rộng `width` rồi nén JPEG."""
    w, h = img.size
    new_h = max(1, round(h * width / w))
    small = img.resize((width, new_h), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    small.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def thumb_signature(img: Image.Image) -> bytes:
    """Ảnh xám 32x32 để so sánh 'màn hình có đổi không'."""
    return img.convert("L").resize((32, 32), Image.Resampling.BOX).tobytes()


def thumb_diff(a: bytes, b: bytes) -> float:
    """Độ khác biệt trung bình trong [0, 1]."""
    if not a or not b or len(a) != len(b):
        return 1.0
    return sum(abs(x - y) for x, y in zip(a, b)) / (len(a) * 255.0)