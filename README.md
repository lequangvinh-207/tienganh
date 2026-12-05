# Usagi Vocab

Usagi Vocab là ứng dụng học từ vựng tiếng Anh chạy hoàn toàn offline trên máy cá nhân. Ứng dụng dùng FastAPI, SQLite, HTML/CSS/JavaScript thuần và Web Speech API.

## Tính năng chính

- Đăng ký, đăng nhập và phân quyền User/Admin.
- Tra cứu từ bằng từ điển offline `dict_hh.db` và từ điển tùy chỉnh do Admin nạp.
- Trang `/chuc-nang-2` tra tối đa 5 từ đồng nghĩa và 5 từ trái nghĩa bằng WordNet offline.
- Trích xuất từ vựng từ đoạn văn tiếng Anh.
- Quản lý kho từ theo trạng thái: `Từ mới`, `Cần ôn`, `Đã thuộc`.
- Học bằng Flashcard 3D với lịch SM-2 và điểm XP.
- Kiểm tra bắt buộc cho từ đã thuộc đến hạn.
- Phát âm bằng Web Speech API; hỗ trợ giọng Anh-Mỹ và Anh-Anh.
- Quản trị người dùng, quyền truy cập và từ điển dùng chung.

## Yêu cầu

- Windows, macOS hoặc Linux.
- Python 3.10 trở lên.
- Trình duyệt hiện đại như Edge, Chrome hoặc Firefox.
- Không cần API hoặc dịch vụ cloud bên ngoài.

## Cài đặt

Tại thư mục gốc của dự án:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Khi tải ZIP, giữ `dict_hh.db` cùng thư mục với `run.py`; đây là từ điển cần thiết để tra nghĩa offline. `user_data.db` sẽ tự được tạo khi chạy ứng dụng.

Nếu máy chưa tải dữ liệu WordNet, chạy một lần:

```powershell
python -c "import nltk; nltk.download('wordnet'); nltk.download('omw-1.4')"
```

## Khởi chạy

```powershell
python run.py
```

Trình duyệt sẽ tự mở tại `http://127.0.0.1:8000`.
Nếu cổng `8000` đang được phiên bản khác sử dụng, ứng dụng sẽ tự chọn cổng trống tiếp theo và mở đúng địa chỉ mới.

Có thể chạy trực tiếp bằng Uvicorn:

```powershell
uvicorn main:app --host 127.0.0.1 --port 8000
```

## Đăng nhập và đăng ký

### Tài khoản Admin mặc định

- Tên đăng nhập: `admin`
- Mật khẩu: `admin123`
- Vai trò: `Admin`

Đăng nhập bằng tài khoản Admin để mở Tab **Quản trị**.

### Tạo tài khoản người dùng

1. Bấm **Đăng ký** ở góc trên bên phải.
2. Nhập tên hiển thị, tên đăng nhập và mật khẩu.
3. Tên đăng nhập tối thiểu 3 ký tự.
4. Mật khẩu tối thiểu 4 ký tự.
5. Sau đăng ký hoặc đăng nhập thành công, phiên làm việc được lưu trong `localStorage` của trình duyệt.

Tài khoản thường không thể mở Tab Quản trị. Chỉ tài khoản có vai trò `admin` mới truy cập được các API `/api/admin/*`.

## Cách sử dụng

### 1. Trang chủ

- Xem tổng số từ, số từ mới, số từ cần ôn, số từ đã thuộc và chuỗi học.
- Bấm **Điểm danh** để nhận `+50 XP`.
- Bấm **Học từ mới** để chuyển sang Tab Thêm từ.
- Bấm **Kiểm tra ngay** để kiểm tra toàn bộ từ đang ở trạng thái Đã thuộc.

### 2. Thêm từ

#### Tra một từ

1. Chọn Tab **Thêm từ**.
2. Nhập từ tiếng Anh tại ô tra cứu.
3. Bấm **Tra Cứu Ngay** hoặc Enter.
4. Xem nghĩa, phiên âm IPA, câu ví dụ, từ đồng nghĩa và trái nghĩa.
5. Có thể chỉnh nghĩa/câu ví dụ.
6. Bấm **Lưu Vào Kho Từ Vựng** để nhận `+10 XP`.

#### Trích xuất từ đoạn văn

1. Chọn mục **Trích xuất đoạn văn**.
2. Dán một đoạn văn tiếng Anh.
3. Chọn tự động lưu hoặc chỉ xem kết quả.
4. Bấm **Bắt Đầu Trích Xuất & Lưu**.
5. Các từ có nghĩa trong từ điển được lưu vào kho cá nhân; từ trùng nhau không bị nhân đôi trong cùng tài khoản.

### 3. Kho từ vựng

- Tìm kiếm theo từ hoặc nghĩa.
- Lọc: Tất cả, Từ mới, Cần ôn, Đã thuộc, Đến hạn.
- Bấm loa để nghe phát âm.
- Bấm **Sửa** để cập nhật nghĩa, phiên âm, ví dụ, đồng nghĩa hoặc trái nghĩa.
- Bấm **Đã thuộc** để đưa từ vào bộ kiểm tra.
- Bấm **Cần ôn lại** để đưa từ khỏi trạng thái Đã thuộc.
- Bấm **Kiểm tra** để kiểm tra ngay một từ Đã thuộc.
- Bấm **Xóa** để xóa từ khỏi kho cá nhân.

### 4. Flashcard

1. Chọn bộ **Từ mới & cần ôn** hoặc **Tất cả**.
2. Bấm **Bắt đầu**.
3. Nhấn thẻ hoặc phím `Space` để lật.
4. Chọn một trong bốn mức:
   - Quên: `+0 XP`, ôn lại sau 1 phút.
   - Khó: `+5 XP`, ôn lại sau 12 giờ.
   - Nhớ: `+15 XP`, lịch ôn theo chuỗi SM-2.
   - Rất dễ: `+25 XP`, lịch ôn dài hơn.

Flashcard chỉ lấy/tính tiến độ trong kho của tài khoản đang đăng nhập.

### 5. Ôn tập và màn hình khóa

- Mở Tab **Ôn tập** để chọn chu kỳ nhắc, giọng đọc, tốc độ đọc và bật/tắt khóa.
- Chu kỳ hỗ trợ: 10 giây để thử nghiệm, 5 phút, 15 phút hoặc 30 phút.
- Khi từ Đã thuộc đến hạn, ứng dụng có thể phát chuông, gửi thông báo desktop và hiển thị màn hình khóa.
- Gõ đúng từ tiếng Anh để cập nhật lịch SM-2 và nhận `+20 XP`.
- Gõ sai hoặc dùng gợi ý sẽ chuyển từ về `Cần ôn` và hẹn ôn lại sau 2 phút.
- Nút tạm dừng màn hình khóa trong overlay được thiết kế để có thể tắt nhắc nhở khi cần.

### 6. Quản trị

Chỉ tài khoản Admin mới thấy và truy cập Tab **Quản trị**.

Trong tab này Admin có thể:

- Xem tổng tài khoản, tổng Admin, tổng từ vựng cá nhân và số từ trong từ điển offline.
- Nạp file `.json`, `.csv` hoặc `.txt` vào từ điển dùng chung `custom_dict`.
- Tìm kiếm tài khoản.
- Tạo tài khoản mới và chọn vai trò.
- Thăng/hạ vai trò User/Admin.
- Đổi mật khẩu người dùng.
- Xóa tài khoản và dữ liệu từ vựng thuộc tài khoản đó.

## Cấu trúc dữ liệu

- `dict_hh.db`: cơ sở từ điển offline chỉ đọc, bảng `av`.
- `user_data.db`: SQLite lưu người dùng, phiên đăng nhập, kho từ, lịch ôn, cài đặt và từ điển tùy chỉnh.
- `vocab_words`: từ vựng và tiến độ SM-2, phân biệt bằng `user_id`.
- `users`, `sessions`: tài khoản, vai trò và token đăng nhập.
- `custom_dict`: từ điển dùng chung do Admin nạp.
- `app_settings`: chu kỳ ôn, giọng đọc, tốc độ đọc và trạng thái khóa.

## Cấu trúc thư mục

```text
main.py             API FastAPI và auth/admin
database.py         truy vấn SQLite, user, từ vựng, XP và SM-2
nlp_engine.py       WordNet, IPA, đồng/trái nghĩa, trích đoạn văn
run.py              khởi chạy Uvicorn và tự mở trình duyệt
static/index.html   giao diện và cấu trúc 7 tab
static/app.js       xử lý frontend và các luồng gọi API
static/style.css    giao diện tùy chỉnh
static/tailwind.css CSS Tailwind đã build
dict_hh.db          từ điển offline
user_data.db        dữ liệu người dùng
tests/              kiểm thử backend
```

## Build CSS khi chỉnh giao diện

Chỉ cần làm bước này khi thay đổi lớp Tailwind trong HTML/JavaScript:

```powershell
npm install
npm run build:css
```

Sau đó vẫn khởi chạy ứng dụng bằng `python run.py`.

## Kiểm thử

```powershell
python -m pytest tests
```
