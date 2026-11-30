#!/usr/bin/env python3
"""AI agent chơi NTE (Android) qua scrcpy + tay cầm Xbox ảo.

Chạy:  python phone_agent.py
Phím tắt (toàn cục): F8 bật/tắt agent, F9 thoát.
"""
import ctypes
import json
import logging
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime
from typing import Deque, Optional, Tuple

import minimap_nav as mn
import scrcpy_tools as st
from gamepad import Action, HoldController, VirtualPad
from ollama_client import Brain
from prompts import build_user_prompt

log = logging.getLogger("agent")


# ----------------------------------------------------------------- cấu hình
def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


class Config:
    goal = os.getenv("GOAL", "Theo điểm nhiệm vụ chính trên minimap và hoàn thành nhiệm vụ")
    window_title = os.getenv("WINDOW_TITLE", "NTE_PHONE")
    max_size = _env_int("SCRCPY_MAX_SIZE", 960)
    frame_width = _env_int("FRAME_WIDTH", 640)
    jpeg_quality = _env_int("JPEG_QUALITY", 65)
    loop_delay = _env_float("LOOP_DELAY", 0.15)
    start_delay = _env_float("START_DELAY", 5.0)
    stuck_threshold = _env_float("STUCK_THRESHOLD", 0.015)
    save_frames = os.getenv("SAVE_FRAMES", "0") == "1"
    start_paused = os.getenv("START_PAUSED", "0") == "1"
    keep_scrcpy = os.getenv("KEEP_SCRCPY", "0") == "1"
    attach_only = os.getenv("ATTACH_ONLY", "0") == "1"
    history_len = 4
    hold_max = _env_float("HOLD_MAX", 3.0)           # tối đa giữ một thao tác (giây)
    use_nav = os.getenv("USE_NAV", "1") == "1"   # bám minimap bằng xử lý ảnh (không cần AI)
    ai_every = _env_float("AI_EVERY", 10.0)        # giây giữa hai lần hỏi AI kiểm tra trạng thái khi đang bám minimap


# ----------------------------------------------------------------- phím tắt
class Hotkeys(threading.Thread):
    """Luồng nền đọc F8/F9 (toàn cục, không cần focus)."""

    VK_F8, VK_F9 = 0x77, 0x78

    def __init__(self, start_enabled: bool = True):
        super().__init__(daemon=True)
        self.enabled = threading.Event()
        if start_enabled:
            self.enabled.set()
        self.quit = threading.Event()

    def run(self) -> None:
        user32 = ctypes.windll.user32
        prev8 = prev9 = False
        while not self.quit.is_set():
            d8 = bool(user32.GetAsyncKeyState(self.VK_F8) & 0x8000)
            d9 = bool(user32.GetAsyncKeyState(self.VK_F9) & 0x8000)
            if d8 and not prev8:
                if self.enabled.is_set():
                    self.enabled.clear()
                    log.info(">>> F8: TẠM DỪNG agent")
                else:
                    self.enabled.set()
                    log.info(">>> F8: CHẠY agent")
            if d9 and not prev9:
                log.info(">>> F9: thoát")
                self.quit.set()
            prev8, prev9 = d8, d9
            time.sleep(0.03)


# ----------------------------------------------------------------- phát hiện kẹt
def is_stuck(recent: Deque[Tuple[Action, bytes]], current_thumb: bytes, threshold: float) -> bool:
    """3 hành động gần nhất giống nhau và ảnh thu nhỏ gần như không đổi qua 3 lượt đó."""
    if len(recent) < 3:
        return False
    actions = [a for a, _ in recent]
    last = actions[-1]
    if not all(a.similar_to(last) for a in actions):
        return False
    thumbs = [t for _, t in recent] + [current_thumb]
    return all(st.thumb_diff(thumbs[i], thumbs[i + 1]) < threshold for i in range(len(thumbs) - 1))


# ----------------------------------------------------------------- log
def setup_logging() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    fmt = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    handlers = [
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(st.LOG_DIR / "agent.log", encoding="utf-8"),
    ]
    logging.basicConfig(level=logging.INFO, format=fmt, datefmt="%H:%M:%S", handlers=handlers)


def save_frame(beat: int, jpeg: bytes, record: dict) -> None:
    folder = st.LOG_DIR / "frames"
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{datetime.now():%Y%m%d_%H%M%S}_{beat:05d}"
    (folder / f"{stem}.jpg").write_bytes(jpeg)
    (folder / f"{stem}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def _need_focus(hwnd: int) -> None:
    """Gọi ngay trước khi gửi lệnh: không gửi nếu scrcpy không ở foreground."""
    if not st.focus_window(hwnd):
        raise RuntimeError("scrcpy không ở foreground, không gửi lệnh")


# ----------------------------------------------------------------- vòng lặp chính
def run_loop(cfg: Config, brain: Brain, pad: VirtualPad, ctrl: HoldController, hot: Hotkeys, proc, hwnd: int) -> None:
    plan = "chưa có kế hoạch"
    history: Deque[str] = deque(maxlen=cfg.history_len)
    recent: Deque[Tuple[Action, bytes]] = deque(maxlen=3)
    beat = 0
    navigator = mn.Navigator()
    log.info("Bám minimap: USE_NAV=%s, NAV_MODE=%s", cfg.use_nav, getattr(navigator, "mode", "camera (minimap_nav.py là bản CŨ, hãy thay file)"))
    last_ai_t = 0.0
    recover_n = 0
    ai_hold = False  # AI vừa báo không phải DI_CHUYEN: để AI lái cho tới khi nó báo DI_CHUYEN lại

    with st.make_sct() as sct:
        while not hot.quit.is_set():
            if not hot.enabled.is_set():
                ctrl.clear()
                time.sleep(0.1)
                continue

            # cửa sổ scrcpy còn không?
            cur = st.find_window(cfg.window_title)
            if cur is None:
                ctrl.clear()
                if proc is not None and proc.poll() is not None:
                    log.error("scrcpy đã thoát. Dừng agent.")
                    return
                log.warning("Không thấy cửa sổ '%s', đợi...", cfg.window_title)
                time.sleep(1.0)
                continue
            hwnd = cur

            beat += 1
            t0 = time.time()
            try:
                if not st.focus_window(hwnd):
                    raise RuntimeError("không đưa được cửa sổ scrcpy lên foreground, bỏ qua nhịp")
                frame = st.grab(sct, st.client_rect(hwnd))
                jpeg = st.encode_frame(frame, cfg.frame_width, cfg.jpeg_quality)
                thumb = st.thumb_signature(frame)
            except Exception as exc:  # noqa: BLE001
                log.warning("#%d chụp màn hình lỗi: %s", beat, exc)
                time.sleep(0.5)
                continue

            reading = mn.read_minimap(frame) if cfg.use_nav else None
            ai_due = reading is None or ai_hold or (time.time() - last_ai_t) >= cfg.ai_every
            stuck = is_stuck(recent, thumb, cfg.stuck_threshold)
            source = "nav"
            action = None
            if ai_due:
                user_text = build_user_prompt(cfg.goal, plan, list(history), stuck)
                action = brain.decide(jpeg, user_text)
                last_ai_t = time.time()
                source = "ai"
                if reading is not None:
                    if action is not None and action.state != "DI_CHUYEN":
                        ai_hold = True
                    else:
                        ai_hold = False
                        action = navigator.steer(reading)
                        source = "nav"
            else:
                action = navigator.steer(reading)
            if source == "nav" and stuck:
                # Đang bám minimap mà đứng yên (đâm tường/vật cản): lùi và né sang bên, đổi bên mỗi lần.
                recover_n += 1
                action = Action(state="DI_CHUYEN", thought="kẹt: lùi và né sang bên", plan="thoát vật cản",
                                left_x=0.8 if recover_n % 2 else -0.8, left_y=-0.6, duration=0.7)
                source = "recover"
            latency = time.time() - t0

            # F8/F9 có thể được bấm trong lúc chờ AI
            if hot.quit.is_set():
                break
            if not hot.enabled.is_set():
                ctrl.clear()
                continue

            record = {
                "beat": beat,
                "latency_s": round(latency, 2),
                "stuck": stuck,
                "source": source,
                "minimap": reading.short() if reading else None,
                "plan_in": plan,
                "action": action.model_dump() if action else None,
            }

            if action is None:
                log.info("#%d %.1fs | (bỏ qua nhịp: không có hành động hợp lệ)", beat, latency)
                if cfg.save_frames:
                    save_frame(beat, jpeg, record)
                time.sleep(cfg.loop_delay)
                continue

            log.info(
                "#%d %.1fs%s [%s] | %s | thought: %s | plan: %s",
                beat, latency, " [KẸT]" if stuck else "", source, action.short(), action.thought, action.plan,
            )
            if cfg.save_frames:
                save_frame(beat, jpeg, record)

            try:
                _need_focus(hwnd)
                ctrl.set_action(action)  # luồng nền giữ thao tác liên tục, kể cả lúc đang chờ AI
            except Exception as exc:  # noqa: BLE001
                log.error("Gửi lệnh tay cầm lỗi: %s", exc)
                ctrl.clear()

            if action.plan:
                plan = action.plan
            history.append(action.short())
            recent.append((action, thumb))
            time.sleep(cfg.loop_delay)


def main() -> int:
    setup_logging()
    cfg = Config()
    st.set_dpi_aware()

    brain = Brain()
    ok, msg = brain.check()
    if not ok:
        log.error("AI backend chưa sẵn sàng: %s", msg)
        return 1
    log.info("AI backend: %s", msg)

    pad: Optional[VirtualPad] = None
    ctrl: Optional[HoldController] = None
    proc = None
    hot: Optional[Hotkeys] = None
    try:
        pad = VirtualPad()  # tạo trước để scrcpy thấy tay cầm ngay khi khởi động
        log.info("Đã tạo tay cầm Xbox 360 ảo.")
        ctrl = HoldController(pad, hold_max=cfg.hold_max)
        ctrl.start()
        proc, hwnd = st.ensure_scrcpy(cfg.window_title, cfg.max_size, cfg.attach_only)
        log.info("Cửa sổ scrcpy sẵn sàng (hwnd=%s).", hwnd)

        hot = Hotkeys(start_enabled=not cfg.start_paused)
        hot.start()
        log.info("F8 = bật/tắt agent, F9 = thoát. Mục tiêu: %s", cfg.goal)

        if not cfg.start_paused and cfg.start_delay > 0:
            log.info("Bắt đầu sau %.0f giây (F9 để huỷ)...", cfg.start_delay)
            t_end = time.time() + cfg.start_delay
            while time.time() < t_end and not hot.quit.is_set():
                time.sleep(0.1)

        run_loop(cfg, brain, pad, ctrl, hot, proc, hwnd)
    except KeyboardInterrupt:
        log.info("Ctrl+C: thoát.")
    except Exception as exc:  # noqa: BLE001
        log.exception("Lỗi: %s", exc)
        return 1
    finally:
        if ctrl is not None:
            ctrl.stop()
            ctrl.join(timeout=2.0)
        if pad is not None:
            pad.rest()
        if hot is not None:
            hot.quit.set()
        if proc is not None and not cfg.keep_scrcpy:
            st.stop_scrcpy(proc)
        log.info("Đã reset tay cầm và dọn dẹp.")
    return 0


if __name__ == "__main__":
    sys.exit(main())