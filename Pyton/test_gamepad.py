#!/usr/bin/env python3
"""Kiểm tra điện thoại có nhận tay cầm ảo không, TRƯỚC khi chạy AI.

Trước khi bấm Enter: mở app "Gamepad Tester" (hoặc tương tự) trên ĐIỆN THOẠI.
Script sẽ nhấn lần lượt A, B, X, Y, LB, RB, đẩy joystick, nhấn trigger.
Mỗi lần gửi lệnh đều đưa cửa sổ scrcpy lên foreground (scrcpy chỉ nhận tay cầm khi được focus).

Chạy:  python test_gamepad.py            (tự mở scrcpy)
       python test_gamepad.py --attach   (dùng cửa sổ scrcpy đang chạy sẵn)
"""
import argparse
import logging
import os
import sys
import time

import scrcpy_tools as st
from gamepad import Action, VirtualPad

STEPS = [
    ("Nút A", dict(button="A")),
    ("Nút B", dict(button="B")),
    ("Nút X", dict(button="X")),
    ("Nút Y", dict(button="Y")),
    ("Nút LB", dict(button="LB")),
    ("Nút RB", dict(button="RB")),
    ("Joystick TRÁI → phải", dict(left_x=1.0)),
    ("Joystick TRÁI → trái", dict(left_x=-1.0)),
    ("Joystick TRÁI → lên", dict(left_y=1.0)),
    ("Joystick TRÁI → xuống", dict(left_y=-1.0)),
    ("Joystick PHẢI → phải", dict(right_x=1.0)),
    ("Joystick PHẢI → trái", dict(right_x=-1.0)),
    ("Joystick PHẢI → lên", dict(right_y=1.0)),
    ("Joystick PHẢI → xuống", dict(right_y=-1.0)),
    ("Trigger LT", dict(left_trigger=1.0)),
    ("Trigger RT", dict(right_trigger=1.0)),
]

FALLBACK_MSG = """
=== ĐIỆN THOẠI KHÔNG NHẬN TAY CẦM ẢO ===
Xem mục "Phương án dự phòng" trong README.md. Kiểm tra nhanh trước:
  - scrcpy phải là bản >= 3.0 (scrcpy --version) và chạy với --gamepad=uhid.
  - Đừng click chuột/đổi cửa sổ trong lúc test (scrcpy cần được focus).
  - Một số máy (Xiaomi/Redmi/POCO...) cần bật thêm quyền điều khiển qua USB debugging
    (mục "USB debugging (Security settings)") trong Tuỳ chọn nhà phát triển.
  - Mở logs/scrcpy.log xem scrcpy có báo lỗi gì không.
Nếu vẫn không được, đừng chạy phone_agent.py: AI sẽ gửi lệnh vào hư không.
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--attach", action="store_true", help="dùng cửa sổ scrcpy có sẵn, không mở mới")
    parser.add_argument("--title", default=os.getenv("WINDOW_TITLE", "NTE_PHONE"))
    parser.add_argument("--hold", type=float, default=0.6, help="giữ mỗi bước bao nhiêu giây")
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    st.set_dpi_aware()

    pad = None
    proc = None
    try:
        pad = VirtualPad()
        print("Đã tạo tay cầm Xbox 360 ảo.")
        proc, hwnd = st.ensure_scrcpy(args.title, int(os.getenv("SCRCPY_MAX_SIZE", "960")), args.attach)
        print(f"Cửa sổ scrcpy '{args.title}' sẵn sàng.")
        print("\nBây giờ hãy MỞ APP 'Gamepad Tester' TRÊN ĐIỆN THOẠI (xem qua cửa sổ scrcpy).")
        input("Xong thì quay lại đây và nhấn Enter để bắt đầu test... ")

        print("Bắt đầu sau 3 giây. Đừng đụng chuột/bàn phím.")
        time.sleep(3)

        total = len(STEPS)
        for i, (name, kwargs) in enumerate(STEPS, 1):
            action = Action(state="DI_CHUYEN", thought=name, duration=args.hold, **kwargs)
            print(f"[{i:2d}/{total}] {name}")
            pad.execute(action, before=lambda: st.focus_window(hwnd))
            time.sleep(0.8)

        print("\nXong. Trong Gamepad Tester, có thấy các nút / joystick / trigger phản ứng không?")
        ans = input("Điện thoại có nhận tay cầm ảo? (y/n): ").strip().lower()
        if ans.startswith("y"):
            print("OK. Bước tiếp theo: python ollama_client.py rồi python phone_agent.py")
            return 0
        print(FALLBACK_MSG)
        return 2
    except KeyboardInterrupt:
        print("\nCtrl+C: thoát.")
        return 130
    except Exception as exc:  # noqa: BLE001
        print(f"\nLỖI: {exc}")
        return 1
    finally:
        if pad is not None:
            pad.rest()
        if proc is not None and os.getenv("KEEP_SCRCPY", "0") != "1":
            st.stop_scrcpy(proc)


if __name__ == "__main__":
    sys.exit(main())
