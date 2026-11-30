#!/usr/bin/env python3
"""Đo chiều quay và tốc độ quay camera, để đặt NAV_TURN_SIGN và NAV_RATE cho minimap_nav.

Điều kiện: scrcpy đang mở, nhân vật đứng ngoài đường, minimap hiện và có điểm nhiệm vụ (biểu tượng hồng).
Script sẽ đẩy cần phải sang phải/trái vài lần và đo hướng nón vàng trên minimap trước/sau.
Chạy:  python nav_calibrate.py
"""
import os
import sys
import time

import minimap_nav as mn
import scrcpy_tools as st
from gamepad import Action, VirtualPad


def heading_now(sct, hwnd):
    if not st.focus_window(hwnd):
        return None
    frame = st.grab(sct, st.client_rect(hwnd))
    r = mn.read_minimap(frame)
    return r.heading_deg if r else None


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
    results = {+1: [], -1: []}
    try:
        print("Bắt đầu sau 3 giây. Đừng đụng chuột/bàn phím. Camera sẽ xoay vài lần.")
        time.sleep(3)
        with st.make_sct() as sct:
            for rep in range(3):
                for sign in (+1, -1):
                    before = heading_now(sct, hwnd)
                    if before is None:
                        print("Không đọc được minimap (cần thấy nón vàng và biểu tượng hồng). Dừng.")
                        return 2
                    pad.execute(Action(state="DI_CHUYEN", right_x=0.6 * sign, duration=0.4),
                                before=lambda: st.focus_window(hwnd))
                    time.sleep(0.6)  # chờ camera dừng hẳn
                    after = heading_now(sct, hwnd)
                    if after is None:
                        print("Mất minimap sau khi xoay. Dừng.")
                        return 2
                    delta = mn.wrap180(after - before)
                    results[sign].append(delta)
                    print(f"right_x={0.6 * sign:+.1f} trong 0.4s: {before:.0f}° -> {after:.0f}° (đổi {delta:+.0f}°)")
    finally:
        pad.rest()

    pos = sum(results[+1]) / len(results[+1])
    neg = sum(results[-1]) / len(results[-1])
    sign = 1 if (pos - neg) > 0 else -1
    rate = (abs(pos) + abs(neg)) / 2 / 0.4
    print(f"\nTrung bình: cần phải {pos:+.0f}°, cần trái {neg:+.0f}° mỗi 0.4s.")
    print("Đặt trong PowerShell trước khi chạy phone_agent.py:")
    print(f'  $env:NAV_TURN_SIGN="{sign}"')
    print(f'  $env:NAV_RATE="{rate:.0f}"')
    if abs(pos) < 8 and abs(neg) < 8:
        print("CẢNH BÁO: góc đổi rất nhỏ. Có thể camera không xoay, hoặc minimap đọc chưa đúng.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
