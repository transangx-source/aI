# NTE Phone Agent

AI chơi game NTE bản mobile: PC chụp màn hình điện thoại qua **scrcpy**, hỏi AI (Ollama local), rồi điều khiển bằng **tay cầm Xbox 360 ảo** (vgamepad). scrcpy (`--gamepad=uhid`) chuyển tay cầm đó sang điện thoại.

```
Điện thoại --USB--> scrcpy (cửa sổ NTE_PHONE) --mss--> ảnh --> Ollama --> JSON hành động
                         ^                                             |
                         +------ tay cầm ảo (vgamepad) <---------------+
```

## Giả định đã chọn

- Windows 11, Python 3.13. Tìm/focus cửa sổ bằng `ctypes` (Win32) nên **không cần** pygetwindow/pywin32.
- Điện thoại đặt ngang khi chơi; cửa sổ scrcpy phải **hiện trọn vẹn, không bị cửa sổ khác che** (mss chụp màn hình thật, không chụp "xuyên" cửa sổ).
- Game NTE có hỗ trợ tay cầm. Mapping nút trong `prompts.py` (X đánh, Y kỹ năng, A nhảy/né...) chỉ là phỏng đoán: sửa theo game thật.
- "analog không quá 0.8" được hiểu là độ lệch cần analog ≤ 0.8 (trừ khi đường thẳng và trống); `duration` 0.3–0.6s.
- Agent tự chạy sau 5 giây đếm ngược (đổi bằng `START_DELAY`, hoặc `START_PAUSED=1` để khởi động ở trạng thái tạm dừng rồi bấm F8).

## Cài đặt

1. **ViGEmBus** (driver tay cầm ảo): tải bản cài từ trang release của ViGEmBus (nefarius/ViGEmBus trên GitHub), cài, khởi động lại máy nếu được yêu cầu.
2. **adb + scrcpy ≥ 3.0**: giải nén vào một thư mục và thêm vào `PATH`. Kiểm tra: `adb devices` (điện thoại phải ở trạng thái `device`) và `scrcpy --version`.
3. **Ollama**: cài từ ollama.com, rồi `ollama pull qwen2.5vl:3b`.
4. Thư viện Python:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
5. Điện thoại: bật USB debugging, cắm USB, bấm "Allow" khi hộp thoại hiện. Cài app **Gamepad Tester** (hoặc app tương tự) để chạy `test_gamepad.py`.

## Biến môi trường (PowerShell: `$env:TÊN="giá trị"`)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `OLLAMA_MODEL` | `qwen2.5vl:3b` | model Ollama |
| `OLLAMA_URL` | `http://localhost:11434` | địa chỉ Ollama |
| `BACKEND` | `ollama` | `gemini` để dùng Gemini (cần `GEMINI_API_KEY`, tuỳ chọn `GEMINI_MODEL`) |
| `GOAL` | theo điểm nhiệm vụ trên minimap | mục tiêu lớn gửi mỗi lượt |
| `WINDOW_TITLE` | `NTE_PHONE` | tiêu đề cửa sổ scrcpy |
| `SAVE_FRAMES` | `0` | `1` để lưu ảnh + JSON vào `logs/frames/` |
| `LOOP_DELAY` | `0.15` | nghỉ giữa các nhịp (giây) |
| `STUCK_THRESHOLD` | `0.015` | ngưỡng "ảnh không đổi" khi phát hiện kẹt |
| `SCRCPY_EXTRA` | rỗng | tham số thêm cho scrcpy, ví dụ `--no-audio` |
| `KEEP_SCRCPY` | `0` | `1` để không tắt scrcpy khi thoát |
| `ATTACH_ONLY` | `0` | `1` chỉ dùng cửa sổ scrcpy có sẵn |

## Cách chạy từng bước

```
# 1. Xem scrcpy hiện màn hình điện thoại
scrcpy --gamepad=uhid --max-size=960 --window-title=NTE_PHONE

# 2. Test tay cầm ảo (đóng scrcpy ở bước 1 trước, hoặc thêm --attach)
python test_gamepad.py

# 3. Test gọi AI (gửi một ảnh trắng, kiểm tra JSON trả về)
python ollama_client.py

# 4. Chạy agent
python phone_agent.py
```

Phím tắt toàn cục: **F8** bật/tắt agent, **F9** thoát. Ctrl+C và mọi lỗi đều reset tay cầm (khối `finally`).

## Lưu ý quan trọng về focus cửa sổ

scrcpy chỉ chuyển tay cầm sang điện thoại khi **cửa sổ scrcpy đang được focus** (đây là hành vi của SDL/scrcpy theo hiểu biết của tác giả code; hãy kiểm chứng bằng `test_gamepad.py` trên máy bạn). Vì vậy script **tự đưa cửa sổ scrcpy lên foreground trước mỗi lần chụp và mỗi lần gửi lệnh**. Hệ quả:

- Trong lúc agent chạy, bạn không dùng PC cho việc khác được (cửa sổ sẽ liên tục nhảy lên trước). Bấm **F8** để tạm dừng khi cần dùng máy.
- Đừng để cửa sổ khác đè lên scrcpy; đừng minimize nó.

## Cấu trúc file

- `phone_agent.py` – vòng lặp chính, trí nhớ, phát hiện kẹt, phím tắt, log.
- `scrcpy_tools.py` – chạy scrcpy, tìm/focus cửa sổ, chụp vùng nội dung cửa sổ.
- `gamepad.py` – schema `Action` (pydantic, tự clamp) và tay cầm ảo.
- `ollama_client.py` – gọi Ollama (`/api/chat` + JSON schema), tuỳ chọn Gemini.
- `prompts.py` – system prompt tiếng Việt và hàm ghép prompt từng lượt.
- `test_gamepad.py` – kiểm tra điện thoại có nhận tay cầm ảo không.

## Xử lý sự cố

- **Không thấy cửa sổ NTE_PHONE**: xem `logs/scrcpy.log`; chạy `adb devices`.
- **Ollama báo thiếu model**: `ollama pull qwen2.5vl:3b`. Lần gọi đầu chậm vì phải nạp model.
- **AI toàn trả JSON lỗi**: bật `SAVE_FRAMES=1`, xem `logs/agent.log`; thử model lớn hơn hoặc `BACKEND=gemini`.
- **AI cứ đứng yên / lặp một hành động**: xem cảnh báo `[KẸT]` trong log, chỉnh `GOAL` và prompt trong `prompts.py`.

## Phương án dự phòng nếu `test_gamepad.py` cho thấy điện thoại KHÔNG nhận tay cầm ảo

Đừng chạy agent trong trường hợp này: nó sẽ gửi lệnh mà điện thoại không nhận. Các hướng thay thế, theo thứ tự nên thử:

1. **Kiểm tra lại cấu hình trước**: scrcpy ≥ 3.0, cửa sổ đang focus, quyền "USB debugging (Security settings)" trên máy Xiaomi/Redmi/POCO, và game thật sự hỗ trợ tay cầm (thử bằng app Gamepad Tester trước, rồi mới thử game).
2. **Tay cầm Bluetooth thật ghép với điện thoại**: chơi tay được ngay và xác nhận game nhận tay cầm. Lưu ý: cách này **không cho AI điều khiển** vì tay cầm thật không nhận lệnh từ PC.
3. **App ánh xạ phím → cảm ứng trên điện thoại** (loại keymapper/gamepad-to-touch): chuyển phím bàn phím sang chạm màn hình. Khi đó phải viết lại `gamepad.py` để gửi phím bàn phím (SendInput) vào cửa sổ scrcpy thay vì tay cầm ảo, và dùng `scrcpy --keyboard=uhid`. Cần tự kiểm chứng app đó có chạy ổn với game.
4. **Phần cứng trung gian** (ví dụ board ESP32-S3/Pico giả làm tay cầm USB/Bluetooth cắm vào điện thoại, PC ra lệnh qua serial): làm được nhưng tốn công và tiền.
5. **Giả lập Android trên PC** (nếu game cho phép chạy trên giả lập): tay cầm ảo của PC dùng trực tiếp.
6. **Phương án cuối**: `adb input tap/swipe` hoặc chạm qua scrcpy. Bạn đã không muốn hướng này nên chỉ ghi để đầy đủ.

## Thứ tự test

1. scrcpy hiện được màn hình điện thoại (bước 1).
2. `python test_gamepad.py`: Gamepad Tester trên điện thoại có phản ứng không.
3. `python ollama_client.py`: Ollama trả JSON hợp lệ không.
4. `python phone_agent.py`: chạy vòng lặp (nên thử với `SAVE_FRAMES=1` lần đầu).

## Bám minimap bằng xử lý ảnh (USE_NAV=1, mặc định)

Khi minimap hiện, `minimap_nav.py` đọc hướng nón vàng và vị trí điểm nhiệm vụ (biểu tượng hồng) rồi tự xoay camera và đi, không cần AI. AI chỉ được hỏi mỗi `AI_EVERY` giây (mặc định 10) để kiểm tra trạng thái, hoặc mọi nhịp khi minimap biến mất (menu, hội thoại) hoặc AI báo không phải DI_CHUYEN. Nếu bám minimap mà đứng yên, agent lùi và né sang bên.

Trước lần chạy đầu: `python minimap_probe.py` để kiểm tra vùng minimap, rồi `python nav_calibrate.py` để đo chiều quay (`NAV_TURN_SIGN`) và tốc độ quay (`NAV_RATE`). Tắt bằng `USE_NAV=0`.