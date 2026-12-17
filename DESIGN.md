# Design System: Tammi Web & Tammi Group Adder

Tài liệu đặc tả hệ thống thiết kế (Design System) được xây dựng trực tiếp từ **giao diện thực tế của nền tảng Tammi Web (Viettel Tammi)** — bao gồm màn hình **Cài đặt** (`Tin nhắn`, `Quyền riêng tư`), màn hình **Trò chuyện**, và các hộp thoại thao tác (`Thêm thành viên`, `Xác nhận hủy`) — đồng thời chuẩn hóa bộ token áp dụng cho ứng dụng desktop **Tammi Group Adder** (Tkinter / Windows).

---

## 1. Triết lý thiết kế (Design Principles)

1. **Sáng sạch, tối giản, giàu khoảng thở (Ultra-clean Light Mode):**
   - Lấy **trắng tinh `#FFFFFF`** làm bề mặt chính cho thanh điều hướng (sidebar), thanh tiêu đề (header) và các thẻ nội dung (card).
   - Vùng nền phía sau các thẻ dùng **xám khói siêu nhẹ `#F5F6F8`** để tạo phân tầng tự nhiên mà không cần đường viền đậm hay khung lồng nhau nặng nề.
2. **Tiết chế màu đỏ thương hiệu (Tỉ lệ 90 / 8 / 2):**
   - **90% trung tính:** trắng `#FFFFFF`, xám nền `#F5F6F8`, chữ than `#1A1A1A`, chữ phụ `#6B7280`.
   - **8% hồng phớt thương hiệu (`#FDE8EE`):** chỉ dùng làm nền cho **mục điều hướng đang chọn** (như `Tin nhắn`, `Quyền riêng tư` trong Cài đặt), **tab lọc đang chọn** (`Tất cả`), hoặc tối đa 1 nút nhấn nhẹ theo ngữ cảnh. **Không tô hồng hàng loạt cho mọi nút phụ.**
   - **2% đỏ Viettel (`#EE0033`):** chỉ dùng cho **1 nút hành động chính duy nhất (Primary CTA)** mỗi màn hình, **công tắc bật (Toggle ON)**, **huy hiệu số chưa đọc (Badge)** và **biểu trưng thương hiệu**.
3. **Nút phụ trắng viền mảnh, không gây nhiễu thị giác:**
   - Các nút thao tác thường (`Hủy`, `Quay lại`, `Mở trình duyệt`, `Chọn file Excel`, `Tạm dừng`...) luôn dùng **nền trắng `#FFFFFF` + viền mảnh `#DCDFE6` + chữ đậm `#1A1A1A`**, đổi sang `#F5F6F8` khi di chuột.
   - Nút bị vô hiệu hóa dùng nền xám nhạt `#F2F3F5` + chữ `#9CA3AF` (không viền đậm), giống nút `Thêm` khi chưa chọn thành viên trên Tammi Web.
4. **Phân biệt rõ Header ứng dụng và Header khung chat:**
   - Màn hình chức năng / Cài đặt (áp dụng cho Tammi Group Adder): **Header nền trắng `#FFFFFF`** với tiêu đề đậm `#1A1A1A` và đường kẻ ngăn cách 1px `#EFEFEF` ở đáy.
   - Header phủ sắc xanh nhạt `#E6EAFC` trên Tammi Web chỉ xuất hiện riêng ở khung tin nhắn do hiệu ứng kính mờ đè trên hình nền chat xanh dương — **không áp dụng làm dải màu đậm cho thanh tiêu đề công cụ**.

---

## 2. Hệ màu chuẩn (Color Tokens)

### 2.1 Màu thương hiệu (Brand – Viettel Tammi Red)

| Token | Mã màu | Vai trò thực tế trên Tammi |
| :--- | :--- | :--- |
| `BRAND_PRIMARY` | `#EE0033` | Nút hành động chính (`Bắt đầu`, `Lưu cài đặt`), công tắc ON, badge chưa đọc, chữ/icon mục đang chọn |
| `BRAND_PRIMARY_HOVER` | `#D4002D` | Trạng thái di chuột (hover) của nút Primary |
| `BRAND_SOFT_BG` | `#FDE8EE` | Nền mục Sidebar đang chọn (`Tin nhắn`, `Quyền riêng tư`), tab lọc đang chọn (`Tất cả`), nút nhấn nhẹ |
| `BRAND_SOFT_HOVER` | `#FAD4DF` | Trạng thái di chuột của nút/mục hồng phớt |
| `BRAND_SOFT_BORDER` | `#F8C4D4` | Viền mảnh tùy chọn cho nút nhấn nhẹ |
| `BRAND_DARK_CTA` | `#1D1D1D` | Nút xác nhận hộp thoại (`Xác nhận` trong modal Tammi) |

### 2.2 Bề mặt (Surfaces & Backgrounds)

| Token | Mã màu | Vai trò |
| :--- | :--- | :--- |
| `BG_SIDEBAR` | `#FFFFFF` | Thanh điều hướng bên trái (đồng bộ 100% với cột trái Cài đặt Tammi) |
| `BG_HEADER` | `#FFFFFF` | Thanh tiêu đề trên cùng vùng nội dung |
| `BG_CANVAS` | `#F5F6F8` | Nền tổng thể vùng nội dung đặt các thẻ trắng |
| `BG_CARD` | `#FFFFFF` | Thẻ nhóm chức năng (`Bước 1–3`, `Tiến độ`, `Nhật ký`, `Cài đặt`) |
| `BG_SUBTLE` | `#F7F8FA` | Khối thống kê tóm tắt hoặc khung log nhẹ bên trong thẻ trắng |
| `BG_INPUT` | `#F4F5F7` | Ô tìm kiếm, ô nhập số, Combobox, Spinbox (giống ô `Tìm kiếm` Tammi) |
| `BG_HOVER` | `#F5F6F8` | Nền khi di chuột lên nút phụ hoặc mục menu chưa chọn |
| `BG_DISABLED` | `#F2F3F5` | Nền nút hoặc ô nhập đang bị vô hiệu hóa |

### 2.3 Phân cấp chữ (Text Hierarchy)

| Token | Mã màu | Vai trò |
| :--- | :--- | :--- |
| `TEXT_PRIMARY` | `#1A1A1A` | Tiêu đề trang, tiêu đề thẻ, nhãn nút, số liệu chính |
| `TEXT_SECONDARY` | `#374151` | Nội dung mô tả chính, mục menu phụ |
| `TEXT_TERTIARY` | `#6B7280` | Phụ đề dưới tiêu đề thẻ (ví dụ: *"Ai được nhắn tin cho bạn"*), thông tin phụ |
| `TEXT_QUATERNARY` | `#8C919A` | Chú thích nhỏ, dòng phiên bản ở đáy sidebar (`Tammi Web - v1.2.19`) |
| `TEXT_DISABLED` | `#9CA3AF` | Chữ trên nút/trường vô hiệu hóa |
| `TEXT_ON_BRAND` | `#FFFFFF` | Chữ trên nút đỏ `#EE0033` hoặc badge đỏ |

### 2.4 Đường kẻ & Viền (Dividers & Borders)

| Token | Mã màu | Vai trò |
| :--- | :--- | :--- |
| `BORDER_DIVIDER` | `#EFEFEF` | Đường phân tách 1px giữa sidebar – nội dung và đáy header |
| `BORDER_CARD` | `#ECEEF2` | Viền siêu mảnh giúp thẻ trắng tách nét nhẹ nhàng trên nền `#F5F6F8` |
| `BORDER_CONTROL` | `#DCDFE6` | Viền nút phụ nền trắng (`Hủy`, `Chọn file`, `Tạm dừng`) và ô nhập liệu |
| `BORDER_INPUT_FOCUS` | `#EE0033` | Viền khi ô nhập liệu đang được chọn (focus) |

### 2.5 Màu trạng thái ngữ nghĩa (Semantic Status Pills)

| Trạng thái | Nền (BG) | Viền (Border) | Chữ / Icon (FG) | Ứng dụng |
| :--- | :--- | :--- | :--- | :--- |
| **Thành công (Success)** | `#ECFDF3` | `#ABEFC6` | `#067647` | Đã đăng nhập, Đã xác nhận nhóm, Đang chạy, Hoàn thành |
| **Thông tin (Info)** | `#EFF6FF` | `#BFDBFE` | `#1D4ED8` | Sẵn sàng chạy, Phiên gần nhất, Đếm ngược nghỉ sau đợt thêm, Danh sách chính |
| **Cảnh báo (Warning)** | `#FFFBEB` | `#FDE68A` | `#B45309` | Chưa đăng nhập, Tạm dừng, Tạm nghỉ giới hạn, Đang quét lại số chưa có thông tin |
| **Lỗi (Error)** | `#FEF2F2` | `#FECACA` | `#DC2626` | Tạm dừng do lỗi, Nút dừng/khôi phục mặc định, Banner cảnh báo đỏ |

---

## 3. Phông chữ (Typography)

Tammi Web sử dụng phông chữ không chân (geometric / neo-grotesque sans-serif) nét sạch, hỗ trợ dấu tiếng Việt rõ ràng và đồng đều độ đậm.

- **Web stack:** `"Be Vietnam Pro", "Inter", "Sans Flex", system-ui, -apple-system, sans-serif`
- **Giao diện chính (Desktop WebView2 / `pywebview`):**
  - Nhúng sẵn bộ font tĩnh **`Be Vietnam Pro`** (`400 Regular`, `500 Medium`, `600 SemiBold`, `700 Bold`) tại `tammi_adder/webui/assets/fonts/` — hiển thị mượt bằng engine **DirectWrite** (Edge WebView2) hoàn toàn offline, giống 100% độ mềm mại trên Tammi Web.
- **Giao diện dự phòng (Tkinter / `--ui tk` hoặc tự động fallback khi thiếu WebView2):**
  - Bật `SetProcessDpiAwareness(1)`, dùng **`Segoe UI`** ClearType và các thành phần bo góc 4x khử răng cưa trong `widgets_tammi.py`.
- **Nhật ký (Monospace):** `"Cascadia Mono"` → `"Consolas"` (`12px` / `9pt`)

| Cấp chữ | Cỡ chữ (Tkinter) | Độ đậm | Màu | Ứng dụng |
| :--- | :--- | :--- | :--- | :--- |
| Tiêu đề Header / Sidebar | `12pt` – `13pt` | Bold | `#1A1A1A` | Tên trang (`Điều khiển & Theo dõi`, `Cài đặt`) |
| Tiêu đề thẻ (Card Title) | `10pt` | Bold | `#1A1A1A` | `Bước 1`, `Bước 2`, `Tiến độ & Thống kê`, `Phiên làm việc gần nhất` |
| Nhãn chính / Nút bấm | `9pt` | Bold (nút chính/nav) / Regular (nút phụ) | `#1A1A1A` / `#FFFFFF` / `#EE0033` | Nút hành động, nhãn form, chỉ số |
| Mô tả / Phụ đề | `8.5pt` | Regular | `#6B7280` | Dòng giải thích ngay dưới tiêu đề thẻ hoặc cạnh ô cài đặt |
| Chú thích nhỏ / Footer | `8pt` | Regular | `#8C919A` | Phiên bản ở đáy sidebar, mẹo nhỏ, lô 50 số |

---

## 4. Bố cục chuẩn (Layout Architecture)

Áp dụng mô hình **2 cột kiểu màn hình Cài đặt Tammi Web**:

```text
+-----------------------+----------------------------------------------------------+
|  Sidebar (#FFFFFF)    |  Header (#FFFFFF, bottom hairline #EFEFEF)               |
|  width: 212px         |  [Tiêu đề trang + Mô tả ngắn]    [Đếm ngược] [Trạng thái]|
|  border-right #EFEFEF +----------------------------------------------------------+
|                       |  [Banner cảnh báo gọn — chỉ hiện khi có cảnh báo/lỗi]    |
|  [Logo đỏ T+]         +----------------------------------------------------------+
|  Tammi Group Adder    |  Vùng nội dung cuộn dọc (Canvas #F5F6F8, padding 16px)   |
|  ------------------   |                                                          |
|  [Hồng phớt #FDE8EE]  |  +----------------------------------------------------+  |
|   ● Điều khiển        |  | Thẻ trắng #FFFFFF (viền mảnh #ECEEF2, pad 16x12)   |  |
|  [Trắng #FFFFFF]      |  | Tiêu đề đậm #1A1A1A  •  Phụ đề #6B7280             |  |
|   ⚙ Cài đặt           |  | Nội dung & nút trắng viền #DCDFE6 / 1 nút đỏ chính |  |
|                       |  +----------------------------------------------------+  |
|  ...                  |                                                          |
|  [Pha xử lý hiện tại] |  +----------------------------------------------------+  |
|  Tammi Adder - v1.3   |  | Thẻ Nhật ký (nền log #F9FAFB, font Consolas 9pt)   |  |
+-----------------------+----------------------------------------------------------+
```

- **Thích ứng màn hình laptop:** Vùng nội dung cuộn dọc mượt bằng con lăn chuột (`MouseWheel`), banner lỗi tự rút gọn `<= 220` ký tự để không bao giờ đẩy thanh điều khiển ra khỏi màn hình.

---

## 5. Quy chuẩn Component cho Tammi Group Adder

### 5.1 Thanh điều hướng bên trái (Sidebar Navigation)
- Nền trắng `#FFFFFF`, ngăn cách phải bằng đường 1px `#EFEFEF`.
- **Mục đang chọn:** nền hồng phớt `#FDE8EE`, chữ đỏ `#EE0033` in đậm, có khoảng đệm thoáng (`padx=14, pady=9`), không dùng khối đỏ đặc gây chói.
- **Mục chưa chọn:** nền `#FFFFFF`, chữ `#374151`, hover chuyển `#F5F6F8`.
- **Chân sidebar:** hiển thị thẻ nhỏ "Pha xử lý hiện tại" và dòng phiên bản `Tammi Adder - v1.3` màu `#8C919A` (tương tự `Tammi Web - v1.2.19`).

### 5.2 Phân cấp nút bấm (Button Variants)
1. **`primary` (Đỏ Tammi `#EE0033`):** Chữ trắng in đậm, hover `#D4002D`. Chỉ dùng cho nút quan trọng nhất: **`Bắt đầu`**, **`Lưu cài đặt`**.
2. **`secondary` (Trắng viền mảnh `#FFFFFF` + `#DCDFE6`):** Chữ `#1A1A1A`, hover `#F5F6F8`. Dùng cho phần lớn nút thao tác: **`Mở trình duyệt Tammi`**, **`Kiểm tra đăng nhập`**, **`Chọn file Excel...`**, **`Áp dụng dòng`**, **`Xác nhận nhóm`**, **`Tạm dừng`**, **`Mở file kết quả`**, **`Mở thư mục log`**, **`Cài đặt nâng cao`**, **`Kiểm tra cập nhật`**, **`Ẩn`**.
3. **`pink` (Hồng phớt `#FDE8EE`):** Chữ đỏ `#EE0033` in đậm, viền siêu mảnh `#F8C4D4`, hover `#FAD4DF`. Chỉ dùng cho nút tiếp nối nổi bật: **`Tiếp tục`**, **`Chạy tiếp`**, **`Nạp lại file & thông số`**.
4. **`danger` (Cảnh báo nhẹ `#FFFFFF` + viền `#FECACA`):** Chữ đỏ `#DC2626`, hover `#FEF2F2`. Dùng cho **`Dừng`**, **`Khôi phục mặc định`**.
5. **Trạng thái vô hiệu hóa (`disabled`):** Nền `#F2F3F5`, chữ `#9CA3AF`, viền `#E5E7EB`.

### 5.3 Thẻ thông tin & Nhập liệu (Cards & Inputs)
- **Card:** Nền `#FFFFFF`, viền 1px `#ECEEF2`, `padx=16, pady=12`, cách nhau `10px` trên nền `#F5F6F8`.
- **Ô nhập / Combobox / Spinbox:** Nền `#F4F5F7`, viền `#DCDFE6`, focus đổi viền `#EE0033`.
- **Nhãn trạng thái (Status Pill):** Chỉ hiển thị khi có nội dung (ví dụ đồng hồ đếm ngược sau đợt thêm được ẩn hoàn toàn khi rỗng để header luôn gọn sạch).

---

## 6. Đồng bộ mã nguồn & Biểu tượng ứng dụng

- Biểu tượng ứng dụng (Windows `.exe`, thanh tiêu đề cửa sổ, thanh tác vụ taskbar và logo thanh bên): nền đỏ Tammi `#EE0033` bo tròn góc kèm biểu trưng **`T+`** màu trắng tại [tammi_adder/assets/tammi_adder.ico](tammi_adder/assets/tammi_adder.ico) và [tammi_adder/assets/tammi_adder.png](tammi_adder/assets/tammi_adder.png).
- **Giao diện Web UI chính (`pywebview`):** [tammi_adder/webui/index.html](tammi_adder/webui/index.html), [styles.css](tammi_adder/webui/styles.css), [app.js](tammi_adder/webui/app.js) và cầu nối Python [tammi_adder/webui_app.py](tammi_adder/webui_app.py).
- **Giao diện Tkinter dự phòng:** [tammi_adder/theme_tammi.py](tammi_adder/theme_tammi.py), [tammi_adder/widgets_tammi.py](tammi_adder/widgets_tammi.py) và [tammi_adder/gui.py](tammi_adder/gui.py) (mở qua `run_app_tk.bat`, `Mo_GiaoDien_DuPhong.bat`, `--ui tk`, hoặc tự kích hoạt khi máy thiếu Edge WebView2).
