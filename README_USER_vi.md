# Hướng dẫn sử dụng Tammi Group Adder (Version 1.4.3)

Công cụ hỗ trợ thêm thành viên hàng loạt từ file Excel vào nhóm chat Tammi (`https://tammi.vn/chat`), tự động gom nhóm theo lô và tự động tạm nghỉ khi gặp giới hạn tìm kiếm.

---

## 1. Cài đặt nhanh trên máy khác (không cần cài Python)

1. **Điều kiện máy tính:** Windows 10 hoặc Windows 11, đã cài sẵn **Google Chrome** (hoặc **Microsoft Edge**).
2. **Tải & giải nén:** Chép file **`TammiAdder_v1.4.3.zip`** sang máy cần cài → nhấp chuột phải chọn **Extract All...** (giải nén) vào thư mục riêng có quyền ghi, ví dụ `D:\TammiAdder\` *(tránh giải nén vào `C:\Program Files`)*.
3. **Mở phần mềm:** Mở thư mục vừa giải nén và nhấp đúp **`TammiAdder.exe`** (nhớ giữ nguyên cả thư mục `_internal` đi kèm cạnh file `.exe`, không tách riêng file `.exe` ra ngoài).
   - *Lưu ý Edge WebView2:* Nếu máy Windows 10 cũ chưa có **Microsoft Edge WebView2**, app sẽ tự hỏi bạn có muốn **Cài đặt tự động (~1 phút)** (đã đính kèm sẵn bộ cài chính hãng Microsoft) hay **Dùng giao diện tiêu chuẩn** ngay lập tức. Bạn chỉ cần bấm 1 lần duy nhất; mọi thứ đều gộp trong **`TammiAdder.exe`**.
4. **Cài đặt lần đầu trên máy mới:**
   - Nhấn **"Mở trình duyệt Tammi"** → tự đăng nhập tài khoản Tammi của máy đó (QR/OTP) 1 lần duy nhất; từ lần sau tool tự nhớ đăng nhập.
   - Mở tab **Cài đặt** nếu muốn chỉnh tốc độ hoặc giới hạn (mặc định là **Cân bằng** và **Không giới hạn lượt quét**).
5. **Cập nhật phiên bản mới (tự động trong app):** Từ phiên bản `v1.4`, khi có bản phát hành mới trên GitHub, app sẽ tự hiện thông báo ngay đầu cửa sổ (hoặc bấm **Kiểm tra cập nhật** trong tab **Cài đặt**) → bấm **Cập nhật ngay** để tự tải và nâng cấp trong vài giây; toàn bộ phiên đăng nhập, cài đặt và tiến độ đã chạy nằm riêng ở `%LOCALAPPDATA%\TammiAdder` nên không bị mất.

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

2. **Bước 2 – Chọn file Excel (hoặc dùng Phiên làm việc gần nhất):**
   - Nếu muốn **chạy nối tiếp** danh sách hôm trước còn dang dở, xem thẻ **"Phiên làm việc gần nhất"** ở đầu màn hình (hiện rõ tên file, nhóm, dòng quét dở và số lượng đã xử lý) → bấm **"Nạp lại file & thông số"** để khôi phục nhanh rồi chọn đúng nhóm cũ ở Bước 3.
   - Hoặc nhấn **"Chọn file Excel..."** và chọn file `.xlsx` danh sách SĐT mới.
   - Chọn **Sheet** cần chạy (tool tự nhận cột `SĐT` và cột `Đã quét` dù vị trí cột khác nhau giữa các sheet).
   - Kiểm tra ô **"Bắt đầu từ dòng"**: tool tự gợi ý dòng tiếp theo ngay sau ô có ghi chú cuối cùng trong cột `Đã quét`. Bạn có thể sửa số dòng nếu muốn.
   - Tool không sửa trực tiếp file Excel gốc của bạn.

3. **Bước 3 – Xác nhận nhóm:**
   - Trong cửa sổ Chrome Tammi, mở đúng **nhóm chat** cần thêm người (đảm bảo nhìn thấy tên nhóm và bảng **"Thông tin chung"** bên phải).
   - Quay lại app và nhấn **"Xác nhận nhóm"** để kiểm tra tên nhóm và số thành viên hiện tại. Nếu trước đó bạn đã chạy nhóm này, tool sẽ tự động so sánh với mốc phiên trước và báo số thành viên mới đã chấp nhận lời mời vào nhóm.

4. **Chạy & Theo dõi:**
   - Nhấn **"Bắt đầu"** để tool tự động quét và thêm thành viên.
   - Bạn có thể nhấn **"Tạm dừng"** (dừng an toàn sau lượt hiện tại), **"Tiếp tục"**, hoặc **"Dừng"**.
   - Nhấn **"Mở file kết quả"** để xem file `Results_<tenfile>_<sheet>_<ngaygio>.xlsx` (được tự động cập nhật định kỳ mỗi ~50 số và khi dừng).

`[Chỗ chèn ảnh minh họa: Giao diện chính Tammi Group Adder]`

---

## 3. Hiểu các cảnh báo & tạm nghỉ khi trượt liên tiếp

Tammi không hiện thông báo lỗi khi bạn tìm kiếm quá nhiều, mà có thể âm thầm trả về *"Không tìm thấy kết quả"* (hoặc do danh sách có nhiều số cá nhân ẩn tìm kiếm).

- **Biểu ngữ màu đỏ (Phát hiện không tìm thấy liên tiếp bất thường):** Khi gặp số lượt trượt liên tiếp vượt ngưỡng cài đặt (mặc định 40 số, hoặc thăm dò nhanh 12 số ngay sau khi vừa nghỉ dậy mà vẫn trượt), tool sẽ:
  1. Lưu/thêm nốt những người đã tick hợp lệ,
  2. Dời các số chưa có thông tin đó xuống **cuối danh sách** (trạng thái **`Chờ quét lại`**) để ưu tiên chạy tiếp danh sách chính trước, sau khi hết danh sách chính tool sẽ tự động quay lại quét lại các số chưa có thông tin / chưa xác định này (tối đa quét lại 1 lần để tránh lặp vô hạn),
  3. Tự nghỉ lần đầu theo thời gian cài đặt (mặc định **`15` phút**) có đồng hồ đếm ngược rồi tự chạy tiếp; nếu ngay sau đó lại trượt tiếp không có kết quả, thời gian nghỉ tự giãn dần (`15 → 15 → 30 → 30 → 60` phút). Bạn cũng có thể bấm **`Chạy tiếp`** bất cứ lúc nào.
- **Biểu ngữ màu đỏ (Lỗi xác minh hoặc hết phiên đăng nhập):** Tool dừng hẳn và **không tự bấm Thêm lại** để tránh thêm trùng hoặc sai lệch. Hãy kiểm tra Chrome và thư mục log trước khi nhấn **"Tiếp tục"**.

---

## 4. Lưu ý vận hành

- Mặc định tool đặt **Không giới hạn lượt quét/ngày**; bạn có thể vào tab **Cài đặt → Cài đặt nâng cao** để đặt giới hạn ngày hoặc bật hạn mức chủ động nếu muốn.
- Khi đang chạy hoặc đang đếm ngược chờ phục hồi, tool **tự chống Windows ngủ (Sleep)** nhưng vẫn cho phép tắt màn hình bình thường (tránh gập nắp laptop nếu Windows cài đóng nắp = Sleep).
- File kết quả Excel (`Mở file kết quả`) tách riêng 2 cột **`Ngày cập nhật`** (`DD/MM/YYYY`) và **`Giờ cập nhật`** (`HH:MM:SS`) đúng theo giờ máy tính.
- Nên giữ cửa sổ Chrome của Tammi ở chế độ **toàn màn hình** và không thu nhỏ xuống taskbar khi đang chạy (có thể chuyển sang Desktop khác bằng Windows Task View `Win + Tab` để làm việc khác song song).
- Để chạy **nhiều tài khoản Tammi trên cùng 1 máy Windows**, tạo bản sao file `run_app.bat` (hoặc shortcut tới `TammiAdder.exe`) với biến môi trường `TAMMI_ADDER_DATA_DIR` trỏ vào các thư mục dữ liệu riêng (ví dụ `D:\TammiData\acc1`, `D:\TammiData\acc2`).
- Chỉ sử dụng công cụ cho danh sách liên hệ mà đội nhóm được phép liên hệ theo quy định.
