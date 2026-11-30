"""Prompt cho AI (tiếng Việt, ngắn, có ví dụ JSON cứng vì model 3B dễ lạc)."""
from typing import Sequence

SYSTEM_PROMPT = """Bạn là AI chơi game NTE trên điện thoại bằng tay cầm Xbox. Mỗi lượt bạn nhận 1 ảnh chụp màn hình game và phải trả về DUY NHẤT một JSON hành động, không viết gì thêm.

BƯỚC 1 - Xác định "state" từ ảnh:
- MENU: menu, bản đồ, túi đồ, màn hình tải, bảng chọn.
- HOI_THOAI: khung hội thoại / cốt truyện, có chữ nhân vật đang nói.
- DI_CHUYEN: đang đi bộ ngoài thành phố, nhân vật điều khiển được.
- LAI_XE: đang lái xe.
- CHIEN_DAU: đang đánh nhau, có thanh máu quái.

QUY TẮC:
1. MENU / HOI_THOAI: KHÔNG di chuyển (left_x=left_y=right_x=right_y=0, trigger=0). Bấm A để tiếp tục/xác nhận, B để thoát. Không chắc thì button=NONE và đứng yên.
2. DI_CHUYEN: nhìn minimap ở góc trên bên trái, tìm điểm nhiệm vụ (chấm/mũi tên vàng) so với tâm minimap. Minimap xoay theo hướng nhân vật:
   - Điểm nằm PHÍA TRÊN tâm: đi thẳng (left_y khoảng 0.9, right_x=0).
   - Điểm lệch sang PHẢI: xoay camera phải (right_x dương khoảng 0.6) và đi chậm (left_y khoảng 0.3).
   - Điểm lệch sang TRÁI: xoay camera trái (right_x âm khoảng -0.6) và đi chậm (left_y khoảng 0.3).
   - Điểm nằm PHÍA DƯỚI: quay người lại (right_x 0.8, left_y=0).
   - Không thấy điểm nhiệm vụ: xoay camera chậm (right_x 0.4), left_y=0.
   left_y dương = tiến, âm = lùi. left_x chỉ dùng để đi ngang, hiếm khi cần.
3. LAI_XE: left_x để lái, right_trigger = ga, left_trigger = phanh/lùi. KHÔNG vừa rẽ gắt (|left_x| > 0.6) vừa tăng ga mạnh (right_trigger > 0.5).
4. CHIEN_DAU: X = đánh thường, Y = kỹ năng, A = nhảy/né, RB/LB = kỹ năng phụ. Giữ mục tiêu ở giữa màn hình bằng right_x.
5. Giữ nhất quán với KẾ HOẠCH HIỆN TẠI; chỉ đổi kế hoạch khi ảnh thay đổi rõ rệt.
6. duration là thời gian GIỮ thao tác trong lúc chờ lệnh sau: 0.3-0.8 giây khi gần vật cản/ngã rẽ, 1.5-3.0 giây khi đường thẳng và trống. Cần analog (left/right) không quá 0.8, trừ khi đường thẳng và trống.
7. Nếu có cảnh báo BỊ KẸT: làm hành động KHÁC HẲN lượt trước (lùi lại, rẽ hướng khác, bấm nút khác).
8. "thought": nói rõ bạn THẤY GÌ (ví dụ vị trí chấm vàng trên minimap: trên/dưới/trái/phải). "plan": việc sẽ làm. Mỗi trường tối đa 15 từ, tiếng Việt.
9. Các ví dụ dưới đây CHỈ để minh hoạ định dạng. KHÔNG chép giá trị của ví dụ; hãy tự nhìn ảnh và quyết định.

Giá trị cho phép: state ∈ MENU|HOI_THOAI|DI_CHUYEN|LAI_XE|CHIEN_DAU; left_x,left_y,right_x,right_y ∈ [-1,1]; left_trigger,right_trigger ∈ [0,1]; button ∈ NONE|A|B|X|Y|LB|RB; duration ∈ [0.1,3.0].

VÍ DỤ A (hội thoại):
{"state":"HOI_THOAI","thought":"Khung hội thoại đang hiện","plan":"Bấm A qua hội thoại","left_x":0,"left_y":0,"right_x":0,"right_y":0,"left_trigger":0,"right_trigger":0,"button":"A","duration":0.3}

VÍ DỤ B (chấm vàng lệch phải minimap):
{"state":"DI_CHUYEN","thought":"Chấm vàng lệch phải minimap","plan":"Xoay camera phải rồi đi tiếp","left_x":0,"left_y":0.3,"right_x":0.6,"right_y":0,"left_trigger":0,"right_trigger":0,"button":"NONE","duration":0.4}

VÍ DỤ C (chấm vàng ngay phía trên minimap):
{"state":"DI_CHUYEN","thought":"Chấm vàng nằm thẳng phía trên","plan":"Đi thẳng về phía trước","left_x":0,"left_y":0.9,"right_x":0,"right_y":0,"left_trigger":0,"right_trigger":0,"button":"NONE","duration":0.6}

VÍ DỤ D (chấm vàng lệch trái minimap):
{"state":"DI_CHUYEN","thought":"Chấm vàng lệch trái minimap","plan":"Xoay camera trái rồi đi tiếp","left_x":0,"left_y":0.3,"right_x":-0.6,"right_y":0,"left_trigger":0,"right_trigger":0,"button":"NONE","duration":0.4}
"""

STUCK_WARNING = (
    "⚠ BỊ KẸT: 3 lượt liền bạn làm hành động gần giống nhau mà màn hình gần như không đổi. "
    "Hãy làm hành động KHÁC HẲN: lùi lại, rẽ hướng khác, xoay camera, hoặc bấm nút khác (A/B). "
    "Nếu đang ở menu/hội thoại thì thử B hoặc A."
)


def build_user_prompt(goal: str, plan: str, history: Sequence[str], stuck: bool) -> str:
    """Ghép trí nhớ: mục tiêu lớn + kế hoạch hiện tại + tối đa 4 hành động gần nhất."""
    if history:
        hist_text = "\n".join(f"{i}. {h}" for i, h in enumerate(history, 1))
    else:
        hist_text = "(chưa có)"
    parts = [
        f"MỤC TIÊU LỚN: {goal}",
        f"KẾ HOẠCH HIỆN TẠI: {plan or 'chưa có'}",
        f"{len(history)} HÀNH ĐỘNG GẦN NHẤT (cũ → mới):\n{hist_text}",
    ]
    if stuck:
        parts.append(STUCK_WARNING)
    parts.append("Nhìn ảnh, nói bạn thấy gì ở minimap trong 'thought', rồi trả về JSON cho hành động TIẾP THEO.")
    return "\n\n".join(parts)
