"""Centralised Vietnamese UI strings for Tammi Group Adder.

All end-user visible text lives in this module; code, identifiers, and logs
remain in English.
"""

from __future__ import annotations

WINDOW_TITLE = "Tammi Group Adder"

# Status labels (Vietnamese label + code for Excel/UI)
STATUS_LABELS: dict[str, str] = {
    "PENDING": "Chờ quét (PENDING)",
    "SELECTED": "Đang chọn (SELECTED)",
    "ADDED": "Đã thêm (ADDED)",
    "NO_ACCOUNT": "Không có TK (NO_ACCOUNT)",
    "NO_ACCOUNT_UNCONFIRMED": "Không thấy - chờ xác nhận (NO_ACCOUNT_UNCONFIRMED)",
    "ALREADY_MEMBER": "Đã trong nhóm (ALREADY_MEMBER)",
    "RECHECK": "Cần quét lại (RECHECK)",
    "INVALID": "Số không hợp lệ (INVALID)",
    "DUPLICATE": "Trùng số (DUPLICATE)",
    "UNKNOWN": "Không xác định (UNKNOWN)",
    "ERROR": "Lỗi (ERROR)",
    "UNVERIFIED": "Chưa xác minh (UNVERIFIED)",
}

# Worker states
STATE_LABELS: dict[str, str] = {
    "IDLE": "Chờ sẵn sàng",
    "LOGGED_IN": "Đã đăng nhập Tammi",
    "READY": "Sẵn sàng chạy",
    "RUNNING": "Đang chạy",
    "PAUSED_USER": "Đã tạm dừng",
    "PAUSED_THROTTLED": "Tạm nghỉ do giới hạn tìm kiếm",
    "PAUSED_ERROR": "Tạm dừng do lỗi",
    "DONE": "Hoàn thành",
}

# Login status
LOGIN_LOGGED_IN = "Đã đăng nhập"
LOGIN_NOT_LOGGED_IN = "Chưa đăng nhập"

# Wizard steps
STEP1_TITLE = "Bước 1: Mở Tammi & Đăng nhập"
STEP1_BTN_OPEN = "Mở trình duyệt Tammi"
STEP2_TITLE = "Bước 2: Chọn file Excel"
STEP2_BTN_BROWSE = "Chọn file Excel..."
STEP2_SHEET_LABEL = "Chọn sheet:"
STEP2_PHONE_COL_LABEL = "Cột SĐT:"
STEP2_START_ROW_LABEL = "Bắt đầu từ dòng:"
STEP3_TITLE = "Bước 3: Xác nhận nhóm"
STEP3_BTN_CONFIRM = "Xác nhận nhóm"
STEP3_GROUP_NONE = "Chưa chọn nhóm"

# Controls
BTN_START = "Bắt đầu"
BTN_PAUSE = "Tạm dừng"
BTN_RESUME = "Tiếp tục"
BTN_STOP = "Dừng"
BTN_RETRY_NOW = "Thử lại"
BTN_TEST_CANARY = "Kiểm tra số mẫu (Canary)"
BTN_OPEN_RESULTS = "Mở file kết quả"
BTN_OPEN_LOGS = "Mở thư mục log"
BTN_CHECK_UPDATE = "Kiểm tra cập nhật"
BTN_SAVE_SETTINGS = "Lưu cài đặt"
BTN_RESET_DEFAULTS = "Khôi phục mặc định"

# Tabs
TAB_MAIN = "Điều khiển & Theo dõi"
TAB_SETTINGS = "Cài đặt"

# Presets
PRESET_LABELS: dict[str, str] = {
    "safe": "An toàn",
    "balanced": "Cân bằng",
    "fast": "Nhanh",
}

# Banners & user-facing alerts
BANNER_THROTTLED = (
    "Phát hiện khả năng bị giới hạn tìm kiếm. Tạm nghỉ {minutes} phút ({countdown})."
)
BANNER_THROTTLED_MANUAL = (
    "Phát hiện khả năng bị giới hạn tìm kiếm. Đã tạm nghỉ. Nhấn 'Thử lại' để kiểm tra lại."
)
BANNER_LOW_HIT_RATE = (
    "Tỉ lệ tìm thấy thấp nhưng tính năng tìm kiếm vẫn hoạt động bình thường."
)
BANNER_CANARY_START_FAILED = (
    "Số mẫu (canary) không tìm thấy kết quả. Số mẫu có thể sai hoặc tài khoản đang bị giới hạn tìm kiếm. "
    "Vui lòng kiểm tra lại số mẫu trước khi chạy."
)
BANNER_SESSION_EXPIRED = (
    "Phiên đăng nhập Tammi đã hết hạn. Vui lòng đăng nhập lại trong cửa sổ trình duyệt rồi nhấn Tiếp tục."
)
BANNER_VERIFY_FAILED = (
    "Số lượng thành viên sau khi thêm không khớp dự kiến. Đã tạm dừng để bạn kiểm tra lại nhóm (không tự thêm lại)."
)
BANNER_UI_ERROR = (
    "Gặp lỗi giao diện Tammi không mong muốn. Vui lòng kiểm tra trình duyệt và ảnh chụp trong thư mục log."
)
BANNER_QUOTA_PAUSE = (
    "Đã đạt hạn mức chủ động ({max_lookups} lượt / {per_minutes} phút). Tạm nghỉ {countdown}."
)
BANNER_DAILY_CAP = (
    "Đã đạt giới hạn lượt quét trong ngày ({cap} lượt). Đã tạm dừng để bảo vệ tài khoản."
)
ERR_NO_BROWSER = (
    "Không tìm thấy Google Chrome hoặc Microsoft Edge trên máy. Vui lòng cài đặt Google Chrome rồi thử lại."
)
ERR_ALREADY_RUNNING = (
    "Ứng dụng Tammi Group Adder đang được mở ở một cửa sổ khác. Vui lòng đóng cửa sổ kia trước."
)
