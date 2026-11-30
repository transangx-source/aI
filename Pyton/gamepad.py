"""Tay cầm Xbox 360 ảo (vgamepad) + schema hành động (pydantic).

Quy ước trục (chuẩn XInput):
  left_x / right_x : -1 = trái,  +1 = phải
  left_y / right_y : -1 = xuống, +1 = lên
"""
import logging
import math
import threading
import time
from typing import Callable, Literal, Optional

from pydantic import BaseModel, field_validator

log = logging.getLogger("gamepad")

State = Literal["MENU", "HOI_THOAI", "DI_CHUYEN", "LAI_XE", "CHIEN_DAU"]
Button = Literal["NONE", "A", "B", "X", "Y", "LB", "RB"]

AXIS_FIELDS = ("left_x", "left_y", "right_x", "right_y", "left_trigger", "right_trigger")


def _to_float(value, default: float = 0.0) -> float:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(x):
        return default
    return x


def _clamp(value, lo: float, hi: float, default: float = 0.0) -> float:
    return max(lo, min(hi, _to_float(value, default)))


def _trim_words(value, max_words: int = 15) -> str:
    text = " ".join(str(value or "").split())
    return " ".join(text.split(" ")[:max_words]) if text else ""


class Action(BaseModel):
    state: State
    thought: str = ""
    plan: str = ""
    left_x: float = 0.0
    left_y: float = 0.0
    right_x: float = 0.0
    right_y: float = 0.0
    left_trigger: float = 0.0
    right_trigger: float = 0.0
    button: Button = "NONE"
    duration: float = 0.4

    # ---- làm sạch / ép giá trị ----
    @field_validator("state", mode="before")
    @classmethod
    def _v_state(cls, v):
        return str(v).strip().upper().replace(" ", "_") if v is not None else v

    @field_validator("button", mode="before")
    @classmethod
    def _v_button(cls, v):
        if v is None:
            return "NONE"
        s = str(v).strip().upper()
        return s or "NONE"

    @field_validator("thought", "plan", mode="before")
    @classmethod
    def _v_text(cls, v):
        return _trim_words(v, 15)

    @field_validator("left_x", "left_y", "right_x", "right_y", mode="before")
    @classmethod
    def _v_stick(cls, v):
        return _clamp(v, -1.0, 1.0)

    @field_validator("left_trigger", "right_trigger", mode="before")
    @classmethod
    def _v_trigger(cls, v):
        return _clamp(v, 0.0, 1.0)

    @field_validator("duration", mode="before")
    @classmethod
    def _v_duration(cls, v):
        return _clamp(v, 0.1, 3.0, default=0.4)

    # ---- tiện ích ----
    def similar_to(self, other: "Action", tol: float = 0.25) -> bool:
        """Hai hành động 'gần giống nhau' (dùng cho phát hiện kẹt)."""
        if self.state != other.state or self.button != other.button:
            return False
        return all(abs(getattr(self, k) - getattr(other, k)) <= tol for k in AXIS_FIELDS)

    def short(self) -> str:
        """Mô tả ngắn một dòng, dùng làm trí nhớ gửi lại cho AI."""
        return (
            f"{self.state} L({self.left_x:+.1f},{self.left_y:+.1f}) "
            f"R({self.right_x:+.1f},{self.right_y:+.1f}) "
            f"LT{self.left_trigger:.1f} RT{self.right_trigger:.1f} "
            f"nút={self.button} {self.duration:.1f}s | {self.thought}"
        )


def action_json_schema() -> dict:
    """JSON schema gửi cho Ollama (tham số "format"). Mọi trường đều bắt buộc."""
    schema = Action.model_json_schema()
    schema["required"] = list(schema.get("properties", {}).keys())
    schema.pop("title", None)
    for prop in schema.get("properties", {}).values():
        prop.pop("title", None)
    return schema


class VirtualPad:
    """Bọc vgamepad.VX360Gamepad. Sau mỗi hành động luôn reset về nghỉ."""

    def __init__(self):
        import vgamepad as vg  # cần driver ViGEmBus

        self._vg = vg
        self.pad = vg.VX360Gamepad()
        self._buttons = {
            "A": vg.XUSB_BUTTON.XUSB_GAMEPAD_A,
            "B": vg.XUSB_BUTTON.XUSB_GAMEPAD_B,
            "X": vg.XUSB_BUTTON.XUSB_GAMEPAD_X,
            "Y": vg.XUSB_BUTTON.XUSB_GAMEPAD_Y,
            "LB": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER,
            "RB": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER,
        }
        self.rest()

    def rest(self) -> None:
        """Trả toàn bộ nút/cần/trigger về vị trí nghỉ. Không bao giờ ném lỗi."""
        try:
            self.pad.reset()
            self.pad.update()
        except Exception as exc:  # noqa: BLE001
            log.warning("Không reset được tay cầm: %s", exc)

    def execute(self, action: Action, before: Optional[Callable[[], None]] = None) -> None:
        """Giữ trạng thái của `action` trong action.duration giây rồi reset.

        `before` được gọi ngay trước khi gửi lệnh (dùng để đưa cửa sổ scrcpy lên foreground).
        """
        try:
            if before is not None:
                before()
            if action.button != "NONE":
                self.pad.press_button(button=self._buttons[action.button])
            self.pad.left_joystick_float(x_value_float=action.left_x, y_value_float=action.left_y)
            self.pad.right_joystick_float(x_value_float=action.right_x, y_value_float=action.right_y)
            self.pad.left_trigger_float(value_float=action.left_trigger)
            self.pad.right_trigger_float(value_float=action.right_trigger)
            self.pad.update()
            # Gửi lại báo cáo trạng thái mỗi ~50ms trong lúc giữ (một số app/scrcpy chỉ đọc cần analog định kỳ).
            end = time.time() + action.duration
            while True:
                remaining = end - time.time()
                if remaining <= 0:
                    break
                time.sleep(min(0.05, remaining))
                self.pad.update()
        finally:
            self.rest()


class HoldController(threading.Thread):
    """Luồng nền giữ thao tác gần nhất liên tục (gửi lại ~30 lần/giây) cho tới khi hết `duration`
    (tối đa hold_max) hoặc có lệnh mới. Giống bản PC: nhân vật không khựng trong lúc chờ AI.
    Hết hạn mà chưa có lệnh mới thì tự về trạng thái nghỉ. Chỉ dùng thread này để điều khiển,
    đừng gọi VirtualPad.execute() song song.
    """

    BUTTON_PULSE_SEC = 0.15

    def __init__(self, pad: "VirtualPad", hold_max: float = 3.0, hz: float = 30.0):
        super().__init__(daemon=True)
        self.pad = pad
        self.hold_max = hold_max
        self.period = 1.0 / hz
        self._lock = threading.Lock()
        self._action: Optional[Action] = None
        self._t_set = 0.0
        self._seq = 0
        self._last_seq = 0
        self._cur_btn = None
        self._btn_release_at = 0.0
        self._stop_evt = threading.Event()

    def set_action(self, action: Action) -> None:
        with self._lock:
            self._action = action
            self._t_set = time.perf_counter()
            self._seq += 1

    def clear(self) -> None:
        with self._lock:
            self._action = None

    def stop(self) -> None:
        self._stop_evt.set()

    def run(self) -> None:
        gp = self.pad.pad
        try:
            while not self._stop_evt.is_set():
                now = time.perf_counter()
                with self._lock:
                    action, t_set, seq = self._action, self._t_set, self._seq
                active = action is not None and (now - t_set) < min(action.duration, self.hold_max)
                if active:
                    gp.left_joystick_float(x_value_float=action.left_x, y_value_float=action.left_y)
                    gp.right_joystick_float(x_value_float=action.right_x, y_value_float=action.right_y)
                    gp.right_trigger_float(value_float=action.right_trigger)
                    gp.left_trigger_float(value_float=action.left_trigger)
                else:
                    gp.left_joystick_float(x_value_float=0.0, y_value_float=0.0)
                    gp.right_joystick_float(x_value_float=0.0, y_value_float=0.0)
                    gp.right_trigger_float(value_float=0.0)
                    gp.left_trigger_float(value_float=0.0)

                # Nút bấm: chỉ bấm 1 lần (nhấn nhanh) cho mỗi lệnh mới
                if active and seq != self._last_seq:
                    self._last_seq = seq
                    btn = self.pad._buttons.get(action.button)
                    if btn is not None:
                        gp.press_button(button=btn)
                        self._cur_btn = btn
                        self._btn_release_at = now + self.BUTTON_PULSE_SEC
                if self._cur_btn is not None and now >= self._btn_release_at:
                    gp.release_button(button=self._cur_btn)
                    self._cur_btn = None

                gp.update()
                time.sleep(self.period)
        except Exception as exc:  # noqa: BLE001
            log.error("HoldController lỗi: %s", exc)
        finally:
            try:
                if self._cur_btn is not None:
                    gp.release_button(button=self._cur_btn)
                gp.reset()
                gp.update()
            except Exception:  # noqa: BLE001
                pass
