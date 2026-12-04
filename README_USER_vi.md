# Hướng dẫn sử dụng Tammi Group Adder

Công cụ hỗ trợ thêm thành viên hàng loạt từ file Excel vào nhóm chat Tammi (`https://tammi.vn/chat`), tự động gom nhóm theo lô và phát hiện giới hạn tìm kiếm ngầm của Tammi.

---

## 1. Cài đặt nhanh trên máy khác (không cần cài Python)

1. **Điều kiện máy tính:** Windows 10 hoặc Windows 11, đã cài sẵn **Google Chrome** (hoặc **Microsoft Edge**).
2. **Tải & giải nén:** Chép file **`TammiAdder.zip`** sang máy cần cài → nhấp chuột phải chọn **Extract All...** (giải nén) vào thư mục riêng có quyền ghi, ví dụ `D:\TammiAdder\` *(tránh giải nén vào `C:\Program Files`)*.
3. **Mở phần mềm:** Mở thư mục vừa giải nén và nhấp đúp **`TammiAdder.exe`** (nhớ giữ nguyên cả thư mục `_internal` đi kèm cạnh file `.exe`, không tách riêng file `.exe` ra ngoài).
4. **Cài đặt lần đầu trên máy mới:**
   - Nhấn **"Mở trình duyệt Tammi"** → tự đăng nhập tài khoản Tammi của máy đó (QR/OTP) 1 lần duy nhất; từ lần sau tool tự nhớ đăng nhập.
   - Mở tab **Cài đặt** → kiểm tra **Số mẫu (Canary)** (nên đặt 1 SĐT chắc chắn có tài khoản Tammi và đã ở trong nhóm hoặc bạn quen biết) → bấm **Kiểm tra số mẫu (Canary)** rồi bấm **Lưu cài đặt**.
5. **Cập nhật phiên bản mới:** Chỉ cần giải nén đè vào thư mục chương trình cũ (`D:\TammiAdder\`); toàn bộ phiên đăng nhập, cài đặt và tiến độ đã chạy nằm riêng ở `%LOCALAPPDATA%\TammiAdder` nên không bị mất.

### Lưu ý cảnh báo Windows SmartScreen lần đầu chạy
Vì phần mềm chưa ký số doanh nghiệp, Windows có thể hiện bảng xanh **"Windows protected your PC"**:
1. Nhấn vào dòng **`More info`** (hoặc *Thông tin thêm*).
2. Nhấn nút **`Run anyway`** (hoặc *Vẫn chạy*).

`[Chỗ chèn ảnh minh họa: SmartScreen More info -> Run anyway]`

---

## 2. Quy trình sử dụng hàng ngày

1. **Bước 1 – Mở Tammi & Đăng nhập:**
   - Nhấn **"Mở trình duyệt Tammi"** để mở cửa sổ Chrome riêng của tool.
   - Lần đầu sử dụng: đăng nhập Tammi bằng QR/OTP như bình thường (phiên đăng nhập sẽ được lưu lại cho các lần sau; tool không đọc hoặc lưu mật khẩu).
   - Nếu trạng thái chưa tự chuyển, nhấn **"Kiểm tra đăng nhập"** → hiện **"Đã đăng nhập"** màu xanh.

2. **Bước 2 – Chọn file Excel:**
   - Nhấn **"Chọn file Excel..."** và chọn file `.xlsx` danh sách SĐT.
   - Chọn **Sheet** cần chạy (tool tự nhận cột `SĐT` và cột `Đã quét` dù vị trí cột khác nhau giữa các sheet).
   - Kiểm tra ô **"Bắt đầu từ dòng"**: tool tự gợi ý dòng tiếp theo ngay sau ô có ghi chú cuối cùng trong cột `Đã quét`. Bạn có thể sửa số dòng nếu muốn.
   - Tool không sửa trực tiếp file Excel gốc của bạn.

3. **Bước 3 – Xác nhận nhóm:**
   - Trong cửa sổ Chrome Tammi, mở đúng **nhóm chat** cần thêm người (đảm bảo nhìn thấy tên nhóm và bảng **"Thông tin chung"** bên phải).
   - Quay lại app và nhấn **"Xác nhận nhóm"** để kiểm tra tên nhóm và số thành viên hiện tại.

4. **Chạy & Theo dõi:**
   - Nhấn **"Bắt đầu"** để tool kiểm tra số mẫu (Canary) rồi tự động chạy.
   - Bạn có thể nhấn **"Tạm dừng"** (dừng an toàn sau lượt hiện tại), **"Tiếp tục"**, hoặc **"Dừng"**.
   - Nhấn **"Mở file kết quả"** để xem file `Results_<tenfile>_<sheet>_<ngaygio>.xlsx` (được tự động cập nhật định kỳ mỗi ~50 số và khi dừng).

`[Chỗ chèn ảnh minh họa: Giao diện chính Tammi Group Adder]`

---

## 3. Hiểu các cảnh báo & giới hạn tìm kiếm

Tammi không hiện thông báo lỗi khi bạn tìm kiếm quá nhiều, mà chỉ âm thầm trả về *"Không tìm thấy kết quả"* trong khoảng 1 giờ.

- **Biểu ngữ màu vàng (Tỉ lệ tìm thấy thấp):** Tool đã thử lại bằng số mẫu (Canary) và thấy tìm kiếm vẫn hoạt động bình thường — danh sách đoạn đó chỉ ít tài khoản Tammi, tool vẫn chạy tiếp.
- **Biểu ngữ màu đỏ (Nghi bị giới hạn tìm kiếm):** Số mẫu cũng không ra kết quả. Tool sẽ:
  1. Lưu/thêm nốt những người đã tick hợp lệ,
  2. Đánh dấu các số vừa quét trượt gần nhất thành **`RECHECK`** để quét lại sau khi hồi phục,
  3. Tự nghỉ theo thời gian cài đặt (mặc định 60 phút) có đồng hồ đếm ngược, rồi tự thử lại số mẫu và chạy tiếp.
- **Biểu ngữ màu đỏ (Lỗi xác minh hoặc hết phiên đăng nhập):** Tool dừng hẳn và **không tự bấm Thêm lại** để tránh thêm trùng hoặc sai lệch. Hãy kiểm tra Chrome và thư mục log trước khi nhấn **"Tiếp tục"**.

---

## 4. Lưu ý vận hành

- Chỉ mở **1 cửa sổ TammiAdder** tại một thời điểm.
- Nên giữ cửa sổ Chrome của Tammi ở chế độ **toàn màn hình** và không thu nhỏ xuống taskbar khi đang chạy (có thể chuyển sang Desktop khác bằng Windows Task View `Win + Tab` để làm việc khác song song).
- Nên giữ chế độ **An toàn** hoặc **Cân bằng** trong tab **Cài đặt** để hạn chế bị Tammi khóa tìm kiếm.
- Chỉ sử dụng công cụ cho danh sách liên hệ mà đội nhóm được phép liên hệ theo quy định.
