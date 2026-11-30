"""Tìm đường bằng xử lý ảnh trên minimap NTE (không dùng AI).

Minimap đứng yên (hướng bắc cố định), chỉ có nón vàng (hướng camera) xoay quanh biểu tượng người chơi
(chấm xanh lơ). Điểm nhiệm vụ là biểu tượng hồng nằm trên mép minimap.

  hướng nhìn  = hướng từ biểu tượng người chơi tới thân nón vàng
  hướng đích  = hướng từ biểu tượng người chơi tới biểu tượng hồng
  lệch (err)  = hướng đích - hướng nhìn  (dương: đích nằm bên PHẢI, cần xoay camera phải)

Góc tính theo chiều kim đồng hồ từ hướng bắc (0 = lên, 90 = phải, 180 = xuống, 270 = trái).
"""
import math
import os
from dataclasses import dataclass
from typing import Optional, Tuple

from PIL import Image

from gamepad import Action

# Vùng minimap theo TỈ LỆ khung hình (x0, y0, x1, y1). Đổi bằng MINIMAP_BOX="x0,y0,x1,y1".
DEFAULT_BOX = (0.06, 0.03, 0.20, 0.32)
# Vị trí biểu tượng người chơi và bán kính tìm nón vàng, theo tỉ lệ trong ảnh crop.
PLAYER_FRAC = (0.46, 0.40)
SEARCH_R_FRAC = 0.30


def get_box() -> Tuple[float, float, float, float]:
    raw = os.getenv("MINIMAP_BOX", "").strip()
    if raw:
        try:
            vals = tuple(float(v) for v in raw.split(","))
            if len(vals) == 4:
                return vals  # type: ignore[return-value]
        except ValueError:
            pass
    return DEFAULT_BOX


def wrap180(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


@dataclass
class MinimapReading:
    heading_deg: float   # hướng nhìn của camera
    bearing_deg: float   # hướng từ người chơi tới điểm nhiệm vụ
    err_deg: float       # bearing - heading, chuẩn hoá về (-180, 180]
    dist_px: float       # khoảng cách trên minimap (pixel của ảnh crop)
    cone_px: int
    pink_px: int

    def short(self) -> str:
        return (f"nhìn {self.heading_deg:.0f}° đích {self.bearing_deg:.0f}° "
                f"lệch {self.err_deg:+.0f}°")


def _centroid(pts):
    n = len(pts)
    return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n)


def read_crop(crop: Image.Image) -> Optional[MinimapReading]:
    """Đọc từ ảnh đã crop sẵn vùng minimap. None nếu không thấy minimap/nón/điểm nhiệm vụ."""
    w, h = crop.size
    px = crop.load()
    pcx, pcy = PLAYER_FRAC[0] * w, PLAYER_FRAC[1] * h
    rad2 = (SEARCH_R_FRAC * w) ** 2
    scale2 = (w / 135.0) ** 2  # ngưỡng số điểm ảnh tính theo ảnh mẫu rộng 135px

    cone, cyan, pink = [], [], []
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if r > 190 and g < 120 and b > 70 and r - g > 100:
                pink.append((x, y))
                continue
            dx, dy = x - pcx, y - pcy
            if dx * dx + dy * dy > rad2:
                continue
            if r > 225 and g > 205 and 110 < b < 215 and r - b > 45:
                cone.append((x, y))
            elif b > r + 25 and g > r + 18 and g > 140:
                cyan.append((x, y))

    if len(cone) < max(6, int(25 * scale2)) or len(pink) < max(10, int(60 * scale2)):
        return None

    cc = _centroid(cone)
    near = [p for p in cyan if (p[0] - cc[0]) ** 2 + (p[1] - cc[1]) ** 2 <= (0.12 * w) ** 2]
    pc = _centroid(near) if len(near) >= 3 else (pcx, pcy)

    vx, vy = cc[0] - pc[0], cc[1] - pc[1]
    if math.hypot(vx, vy) < 0.02 * w:
        return None
    heading = math.degrees(math.atan2(vx, -vy)) % 360.0

    mc = _centroid(pink)
    mx, my = mc[0] - pc[0], mc[1] - pc[1]
    dist = math.hypot(mx, my)
    if dist < 0.07 * w:  # đã tới nơi / điểm nhiệm vụ chồng lên người chơi
        return None
    bearing = math.degrees(math.atan2(mx, -my)) % 360.0
    return MinimapReading(heading, bearing, wrap180(bearing - heading), dist, len(cone), len(pink))


def read_minimap(frame: Image.Image, box: Optional[Tuple[float, float, float, float]] = None) -> Optional[MinimapReading]:
    box = box or get_box()
    fw, fh = frame.size
    crop = frame.crop((int(box[0] * fw), int(box[1] * fh), int(box[2] * fw), int(box[3] * fh)))
    return read_crop(crop)


class Navigator:
    """Biến MinimapReading thành Action cho tay cầm."""

    def __init__(self):
        # Chiều quay: +1 nếu right_x dương làm hướng nhìn tăng (quay phải). Đảo bằng NAV_TURN_SIGN=-1.
        self.turn_sign = float(os.getenv("NAV_TURN_SIGN", "1"))
        # Tốc độ quay camera (độ/giây) khi right_x = 0.6. Đo bằng nav_calibrate.py rồi đặt NAV_RATE.
        self.rate = max(10.0, float(os.getenv("NAV_RATE", "90")))
        self.align_deg = float(os.getenv("NAV_ALIGN_DEG", "20"))
        # "stick" (mặc định): đẩy cần TRÁI theo hướng đích so với hướng camera, không cần xoay camera.
        # "camera": xoay camera bằng cần phải cho thẳng hướng rồi đi thẳng (cần cần phải hoạt động).
        self.mode = os.getenv("NAV_MODE", "stick").strip().lower()

    def steer(self, r: MinimapReading) -> Action:
        err = r.err_deg
        label = f"nav {r.short()}"
        if self.mode != "camera":
            # Di chuyển tương đối theo camera: đích nằm lệch err độ so với hướng nhìn => đẩy cần trái theo hướng đó.
            rad = math.radians(err)
            return Action(state="DI_CHUYEN", thought=label, plan="đi về phía điểm nhiệm vụ bằng cần trái",
                          left_x=0.9 * math.sin(rad), left_y=0.9 * math.cos(rad), duration=0.8)
        if abs(err) <= self.align_deg:
            # Đã gần thẳng hướng: tiến lên, chỉnh nhẹ hướng.
            fix = max(-0.3, min(0.3, err / 45.0)) * self.turn_sign
            return Action(state="DI_CHUYEN", thought=label, plan="đi thẳng tới điểm nhiệm vụ",
                          left_y=0.9, right_x=fix, duration=0.6)
        sign = 1.0 if err > 0 else -1.0
        dur = max(0.15, min(0.7, abs(err) / self.rate))
        creep = 0.3 if abs(err) < 60 else 0.0
        return Action(state="DI_CHUYEN", thought=label, plan="xoay camera về phía điểm nhiệm vụ",
                      left_y=creep, right_x=0.6 * sign * self.turn_sign, duration=dur)