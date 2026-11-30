#!/usr/bin/env python3
"""Thu thập ảnh minimap ở nhiều hướng để hiệu chỉnh bộ tìm đường (chưa điều khiển gì).

Cách dùng:
  1. Mở scrcpy (cửa sổ NTE_PHONE) và để nhân vật đứng ngoài đường.
  2. python minimap_probe.py
  3. Trong ~20 giây script chạy, xoay camera CHẬM một vòng tròn (kéo nửa phải màn hình),
     có thể đi thêm vài bước.
  4. Gửi cho mình file logs/minimap/<thời gian>/montage.png và các dòng script in ra.

Script chỉ chụp màn hình, không gửi lệnh tay cầm.
"""
import argparse
import os
import sys
import time
from datetime import datetime

from PIL import Image, ImageDraw

import scrcpy_tools as st

# Vùng minimap tính theo TỈ LỆ của khung hình (x0, y0, x1, y1). Ước lượng từ ảnh mẫu 640x285,
# đổi bằng biến môi trường MINIMAP_BOX="x0,y0,x1,y1" nếu chưa trùm đúng minimap.
DEFAULT_BOX = (0.06, 0.03, 0.20, 0.32)
# Tâm và bán kính vòng tròn minimap (tỉ lệ theo chiều rộng khung hình), ước lượng.
CIRCLE_CENTER = (0.136, 0.144)
CIRCLE_RADIUS = 0.047


def get_box():
    raw = os.getenv("MINIMAP_BOX", "").strip()
    if raw:
        try:
            vals = tuple(float(v) for v in raw.split(","))
            if len(vals) == 4:
                return vals
        except ValueError:
            pass
    return DEFAULT_BOX


def analyse(crop: Image.Image, box, frame_w: int, frame_h: int):
    """Đếm và tìm trọng tâm điểm ảnh VÀNG (trong vòng tròn) và HỒNG (cả vùng crop). Toạ độ theo crop."""
    px = crop.load()
    w, h = crop.size
    cx = CIRCLE_CENTER[0] * frame_w - box[0] * frame_w
    cy = (CIRCLE_CENTER[1] * frame_h) - box[1] * frame_h
    rad = CIRCLE_RADIUS * frame_w
    yellow, pink = [], []
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if r > 170 and g > 140 and b < 130 and r - b > 80:
                if (x - cx) ** 2 + (y - cy) ** 2 <= (rad * 0.95) ** 2:
                    yellow.append((x, y))
            elif r > 190 and g < 110 and b > 70 and r - g > 110:
                pink.append((x, y))

    def centroid(pts):
        if not pts:
            return None
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))

    return yellow, centroid(yellow), pink, centroid(pink), (cx, cy, rad)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=12, help="số ảnh cần chụp")
    parser.add_argument("--interval", type=float, default=1.6, help="giây giữa hai ảnh")
    parser.add_argument("--title", default=os.getenv("WINDOW_TITLE", "NTE_PHONE"))
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    st.set_dpi_aware()
    hwnd = st.find_window(args.title)
    if not hwnd:
        print(f"Không thấy cửa sổ '{args.title}'. Mở scrcpy trước.")
        return 1

    box = get_box()
    out_dir = st.LOG_DIR / "minimap" / datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Chụp {args.n} ảnh, cách nhau {args.interval}s. Hãy xoay camera CHẬM một vòng ngay bây giờ.")
    time.sleep(3)

    tiles = []
    scale = 3
    with st.make_sct() as sct:
        for i in range(1, args.n + 1):
            if not st.focus_window(hwnd):
                print(f"#{i}: không đưa được cửa sổ lên foreground, bỏ qua")
                time.sleep(args.interval)
                continue
            frame = st.grab(sct, st.client_rect(hwnd))
            fw, fh = frame.size
            crop = frame.crop((int(box[0] * fw), int(box[1] * fh), int(box[2] * fw), int(box[3] * fh)))
            crop.save(out_dir / f"minimap_{i:02d}.png")
            yellow, ycen, pink, pcen, (cx, cy, rad) = analyse(crop, box, fw, fh)

            big = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.NEAREST)
            d = ImageDraw.Draw(big)
            d.ellipse([(cx - rad) * scale, (cy - rad) * scale, (cx + rad) * scale, (cy + rad) * scale],
                      outline=(0, 255, 0))
            if ycen:
                x, y = ycen[0] * scale, ycen[1] * scale
                d.line([(x - 6, y), (x + 6, y)], fill=(255, 0, 0))
                d.line([(x, y - 6), (x, y + 6)], fill=(255, 0, 0))
            if pcen:
                x, y = pcen[0] * scale, pcen[1] * scale
                d.line([(x - 6, y), (x + 6, y)], fill=(0, 200, 255))
                d.line([(x, y - 6), (x, y + 6)], fill=(0, 200, 255))
            label = (f"#{i} Y={len(yellow)}"
                     + (f"@({ycen[0]:.0f},{ycen[1]:.0f})" if ycen else "")
                     + f" P={len(pink)}"
                     + (f"@({pcen[0]:.0f},{pcen[1]:.0f})" if pcen else ""))
            d.rectangle([0, 0, big.width, 14], fill=(0, 0, 0))
            d.text((3, 1), label, fill=(255, 255, 255))
            tiles.append(big)
            print(label)
            time.sleep(args.interval)

    if not tiles:
        print("Không chụp được ảnh nào.")
        return 1
    cols = 4
    rows = (len(tiles) + cols - 1) // cols
    tw, th = tiles[0].size
    montage = Image.new("RGB", (cols * tw, rows * th), (30, 30, 30))
    for idx, t in enumerate(tiles):
        montage.paste(t, ((idx % cols) * tw, (idx // cols) * th))
    montage.save(out_dir / "montage.png")
    print(f"\nXong. Gửi mình file: {out_dir / 'montage.png'}")
    print(f"(Khung minimap đang dùng: {box}. Nếu ảnh không trùm đúng minimap, đặt MINIMAP_BOX=\"x0,y0,x1,y1\".)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
