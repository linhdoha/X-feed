# X Video Downloader

Ứng dụng Windows tải video từ bài viết X công khai và đăng kèm nội dung lên Telegram. Chỉ tải và đăng nội dung bạn có quyền sử dụng; X có thể yêu cầu đăng nhập hoặc hạn chế truy cập.

## Sử dụng

Các tính năng Telegram, dịch và theo dõi được mô tả dưới đây hiện chỉ có trong mã nguồn; Release v1.0.0 chưa hỗ trợ. Build từ mã nguồn theo hướng dẫn bên dưới để sử dụng chúng.

Mở **Cài đặt** để cấu hình bot, kênh, X API và dịch. Trên màn hình chính, dán link bài X, chọn kênh trong danh sách và nhấn **Đăng lên Telegram**. Video được lưu trên máy; nhấn **Hiện tệp** để chọn tệp cuối trong Explorer. **Chỉ tải video** không cần cấu hình các dịch vụ.

## Cấu hình Telegram

Tạo bot với [@BotFather](https://t.me/BotFather), thêm bot làm quản trị viên kênh với quyền đăng bài. Trong **Cài đặt**, nhập token bot và nhấn **Quản lý kênh** để thêm, sửa hoặc xóa các kênh theo tên gợi nhớ và `@tên_kênh` công khai hoặc ID kênh riêng tư (ví dụ `-100...`). Danh sách kênh được lưu tại `%LOCALAPPDATA%\X Video Downloader\channels.json`.

Bot API giới hạn tải lên 50 MB mỗi tệp; định dạng không phải MP4 được gửi dưới dạng tệp đính kèm. Bài dài được chia giữa chú thích video và các tin nhắn văn bản tiếp theo, kèm link bài gốc.

## X API và dịch

- Tạo ứng dụng trong [X Developer Portal](https://developer.x.com/) và cấp quyền truy cập X API phù hợp. Lấy **OAuth 2.0 user access token** cho tài khoản của bạn theo [hướng dẫn OAuth của X](https://docs.x.com/fundamentals/authentication/oauth-2-0/authorization-code) với `tweet.read`, `users.read` và `like.read`, rồi nhập token trong **Cài đặt**. Không dùng app-only bearer token để theo dõi lượt thích. Ứng dụng không tự lấy hoặc làm mới token; khi hết hạn phải nhập token mới. Quyền endpoint, hạn mức và phí của X có thể áp dụng.
- Tạo tài nguyên [Azure Translator](https://learn.microsoft.com/azure/ai-services/translator/create-translator-resource), nhập **vùng Azure** và khóa trong **Cài đặt**. Ứng dụng gửi nội dung bài viết tới Microsoft để nhận diện ngôn ngữ và dịch sang tiếng Anh; bài được nhận diện là tiếng Anh giữ nguyên text gốc. Dịch có thể tính phí; không đăng hoặc dịch nội dung nhạy cảm nếu bạn không muốn gửi nội dung đó tới Microsoft và Telegram. Nếu X API hoặc dịch lỗi, ứng dụng báo lỗi thay vì cố đăng thiếu nội dung.
- Token bot, token X và khóa/vùng Azure được lưu trong Windows Credential Manager của tài khoản Windows hiện tại khi nhấn **Lưu** hoặc bắt đầu sử dụng. Chúng không được ghi vào danh sách kênh. Có thể xóa từng thông tin trong **Cài đặt**; không chia sẻ các token hoặc tài khoản Windows.

## Theo dõi lượt thích

Chọn kênh rồi nhấn **Bắt đầu theo dõi lượt thích**. Ứng dụng dùng tài khoản ứng với token X, lấy danh sách lượt thích hiện tại làm mốc và chỉ xử lý các bài mới phát hiện sau mốc đó có video đính kèm trực tiếp. Kênh đích được cố định khi bắt đầu theo dõi; dừng và bắt đầu lại để đổi kênh. Bài đang xử lý vẫn tiếp tục khi dừng theo dõi. Video và text được xử lý như khi đăng thủ công.

Theo dõi chỉ chạy khi ứng dụng mở, kiểm tra sau mỗi 60 giây **không phải tức thời**, và phụ thuộc dữ liệu X API. Lượt thích rồi bỏ thích giữa hai lần kiểm tra, bài không còn trong kết quả API, và hoạt động khi ứng dụng đóng hoặc theo dõi dừng có thể bị bỏ lỡ. Cùng một bài chỉ được xử lý một lần trong một lần chạy theo dõi. Mỗi lần kiểm tra đọc tối đa 10 trang, 100 bài/trang; nếu API còn trang tiếp theo thì ứng dụng dừng và báo lỗi thay vì âm thầm coi là đã kiểm tra đủ. Nhiều trang có thể tốn hạn mức hoặc phí API. Hàng chờ và trạng thái thử lại chỉ tồn tại khi ứng dụng mở.

## Thử lại khi lỗi

Nếu tải hoặc lấy text lỗi, sửa lỗi rồi thử lại. Nếu đang theo dõi thì ứng dụng dừng, giữ bài lỗi trong hàng chờ và có thể bắt đầu theo dõi lại để thử bài đó. Nếu dịch hoặc đăng Telegram lỗi, các tệp vẫn nằm trên máy; sửa cấu hình rồi nhấn **Thử đăng lại**. Ứng dụng bỏ qua các video và phần text đã được Telegram xác nhận. Nếu chưa video nào được xác nhận, có thể chọn kênh khác trước khi thử lại; nếu đã đăng được một phần, phần còn lại gửi đến kênh ban đầu.

Khi kết nối gián đoạn, Telegram có thể đã nhận nội dung đang gửi dù ứng dụng chưa nhận được xác nhận. Kiểm tra kênh trước khi xác nhận thử lại để tránh trùng. Không tắt ứng dụng nếu cần giữ hàng chờ hoặc khả năng thử lại.

## Chạy từ mã nguồn

Trên Windows, cài Python 3.13 có hỗ trợ Tkinter, sau đó chạy trong PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## Build EXE

Trên Windows, dùng Python 3.13:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name "X Video Downloader" app.py
```

Tệp kết quả nằm tại `dist\X Video Downloader.exe`. Khả năng tải video phụ thuộc vào X và phiên bản yt-dlp.
