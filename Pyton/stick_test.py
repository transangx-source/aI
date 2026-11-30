#!/usr/bin/env python3
"""Kiểm tra cần analog ảo có tác dụng không: đẩy MẠNH và GIỮ LÂU từng cần, đo ảnh có đổi không.

Chạy khi scrcpy đang mở và nhân vật đứng ngoài đường (có chỗ trống phía trước).
Hãy NHÌN màn hình game trong lúc chạy, rồi cho mình biết bước nào nhân vật đi / camera xoay.
Chạy:  python stick_test.py
Muốn thử trong app Gamepad Tester: mở app đó trên điện thoại trước khi chạy, nhìn các chấm cần analog.
"""
import os
import sys
import time

import minimap_nav as mn
import scrcpy_tools as st
from gamepad import VirtualPad

STEPS = [
    ("Cần TRÁI đẩy LÊN (đi thẳng)", dict(ly=1.0), 2.0),
    ("Cần PHẢI đẩy sang PHẢI (xoay camera phải)", dict(rx=1.0), 1.5),
    ("Cần PHẢI đẩy sang TRÁI (xoay camera trái)", dict(rx=-1.0), 1.5),
    ("Cần PHẢI đẩy LÊN (nhìn lên/xuống)", dict(ry=1.0), 1.0),
    ("Cần TRÁI đẩy sang PHẢI (đi ngang)", dict(lx=1.0), 1.5),
]


def hold(pad, lx=0.0, ly=0.0, rx=0.0, ry=0.0, secs=1.5):
    vp = pad.pad
    try:
        vp.left_joystick_float(x_value_float=lx, y_value_float=ly)
        vp.right_joystick_float(x_value_float=rx, y_value_float=ry)
        vp.update()
        end = time.time() + secs
        while time.time() < end:
            time.sleep(0.05)
            vp.update()  # gửi lại liên tục khi giữ
    finally:
        pad.rest()


def snapshot(sct, hwnd):
    if not st.focus_window(hwnd):
        return None, None
    frame = st.grab(sct, st.client_rect(hwnd))
    r = mn.read_minimap(frame)
    return st.thumb_signature(frame), (r.heading_deg if r else None)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    st.set_dpi_aware()
    title = os.getenv("WINDOW_TITLE", "NTE_PHONE")
    hwnd = st.find_window(title)
    if not hwnd:
        print(f"Không thấy cửa sổ '{title}'. Mở scrcpy trước.")
        return 1

    pad = VirtualPad()
    try:
        print("Bắt đầu sau 3 giây. Đừng đụng chuột/bàn phím, và NHÌN màn hình game.")
        time.sleep(3)
        with st.make_sct() as sct:
            for name, kw, secs in STEPS:
                before, h0 = snapshot(sct, hwnd)
                print(f"\n>>> {name} ({secs:.1f}s)")
                hold(pad, secs=secs, **kw)
                time.sleep(0.4)
                after, h1 = snapshot(sct, hwnd)
                if before is None or after is None:
                    print("    không đưa được cửa sổ lên foreground, bỏ qua đo")
                    continue
                diff = st.thumb_diff(before, after)
                head = (f"{h0:.0f}° -> {h1:.0f}°" if h0 is not None and h1 is not None else "không đọc được minimap")
                verdict = "CÓ ĐỔI" if diff > 0.03 else "KHÔNG ĐỔI"
                print(f"    ảnh đổi {diff * 100:.1f}% ({verdict}) | hướng nón vàng: {head}")
                time.sleep(1.0)
    finally:
        pad.rest()
    print("\nXong. Cho mình biết: bước nào nhân vật thật sự đi / camera xoay?")
    return 0


if __name__ == "__main__":
    sys.exit(main())
