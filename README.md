# Veyra

Ứng dụng Windows với giao diện Electron tải video công khai từ X, Instagram, Threads, YouTube, TikTok và Facebook rồi đăng kèm nội dung lên Telegram. Chỉ tải và đăng nội dung bạn có quyền sử dụng; các nền tảng có thể yêu cầu đăng nhập hoặc hạn chế truy cập.

## Sử dụng

Các tính năng Telegram, dịch và theo dõi được mô tả dưới đây hiện chỉ có trong mã nguồn; Release v1.0.0 chưa hỗ trợ. Build từ mã nguồn theo hướng dẫn bên dưới để sử dụng chúng.

Mở **Settings** để cấu hình bot và kênh. Trên màn hình chính, dán link bài viết hoặc video, chọn kênh và chế độ nội dung rồi nhấn **Post to Telegram**. Hỗ trợ các link video/bài viết thông dụng, bao gồm link Threads có đuôi `/media`, YouTube Shorts, TikTok và Facebook Reels; link kênh, trang cá nhân và playlist không được nhận. Link YouTube có playlist chỉ tải video được chọn. Sau khi xử lý thành công, link đã gửi được xóa khỏi ô nhập; nếu có lỗi hoặc bạn đã nhập link khác, ô được giữ nguyên. Video được lưu trên máy; nhấn **Show file** để chọn tệp cuối trong Explorer. **Download only** không cần cấu hình các dịch vụ.

Trong **Settings → Appearance**, chọn theme mong muốn. **Signal station** dùng phong cách bảng điều khiển analog với nền gần đen, các dải cam hổ phách, điểm nhấn xanh mint và hiệu ứng phát sáng nhẹ. Lựa chọn được ghi nhớ trên máy. Electron chạy giao diện và khay hệ thống; tiến trình Python cục bộ xử lý video, dịch và Telegram.

Signal station hiển thị tốc độ tải từ các mẫu thực tế do trình tải cung cấp; nếu nguồn không báo tốc độ thì biểu đồ để trống. Phần trăm chỉ là tiến trình tải video, không bao gồm dịch hay gửi Telegram. Danh sách **Edge like history** cuộn độc lập; lịch hoạt động thống kê số mục có thời điểm đăng trong 28 ngày theo giờ địa phương từ lịch sử Edge còn lưu. Tổng số bên cạnh tính mọi mục có thời điểm đăng còn lưu, kể cả ngoài 28 ngày. Xóa mục hoặc đăng lại có thể làm thay đổi thống kê; đây không phải nhật ký đầy đủ của mọi bài đăng.

Giao diện Electron sử dụng tiếng Anh; một số thông báo lỗi hoặc cảnh báo chi tiết do backend trả về vẫn bằng tiếng Việt.

Khả năng tải thực tế tùy thuộc vào video công khai, khu vực, giới hạn truy cập và hỗ trợ của yt-dlp; ứng dụng không hỗ trợ nhập tài khoản/cookie các nền tảng này. FFmpeg được đóng gói để ghép hình và tiếng khi nguồn cung cấp riêng. Nếu nguồn chỉ cung cấp hình không tiếng, ứng dụng sẽ cảnh báo. Với Threads, ứng dụng lấy video và text từ trang nhúng công khai; những bài không cho nhúng hoặc yêu cầu đăng nhập có thể không tải được.

Thư mục tải được chọn trong **Settings** sẽ được ghi nhớ cho các lần mở sau. Nếu thư mục không còn tồn tại, hãy chọn lại thư mục.

## Cấu hình Telegram

Tạo bot với [@BotFather](https://t.me/BotFather), thêm bot làm quản trị viên kênh với quyền đăng bài. Trong **Settings**, nhập token bot và thêm, sửa hoặc xóa các kênh theo tên gợi nhớ và `@tên_kênh` công khai hoặc ID kênh riêng tư (ví dụ `-100...`). Danh sách kênh được lưu tại `%LOCALAPPDATA%\X Video Downloader\channels.json`.

Veyra (trước đây là ClipRelay) giữ nguyên thư mục dữ liệu Electron, nơi lưu cấu hình và tên mục lưu token của X Video Downloader để dùng lại lựa chọn giao diện, thư mục tải và thông tin đăng nhập đã lưu.

Bot API giới hạn tải lên 50 MB mỗi tệp; định dạng không phải MP4 được gửi dưới dạng tệp đính kèm. Bài dài được chia giữa chú thích video và các tin nhắn văn bản tiếp theo. Ứng dụng không tự thêm link bài gốc; các link có sẵn trong nội dung được giữ nguyên.

## X API và nội dung bài đăng

- **Đăng thủ công không cần OAuth X.** Ứng dụng dùng text do yt-dlp lấy cùng video; text có thể bị rút gọn hoặc mất xuống dòng. Nếu không lấy được text, video vẫn được đăng không có nội dung và ứng dụng thông báo. Riêng bài X, khi có token X, ứng dụng thử lấy text đầy đủ qua API; nếu API lỗi, ứng dụng vẫn đăng bằng text yt-dlp và báo giới hạn. Token X không được dùng cho các nền tảng khác.
- Để **theo dõi lượt thích**, tạo ứng dụng trong [X Developer Portal](https://developer.x.com/) và cấp quyền truy cập X API phù hợp. Lấy **OAuth 2.0 user access token** cho tài khoản của bạn theo [hướng dẫn OAuth của X](https://docs.x.com/fundamentals/authentication/oauth-2-0/authorization-code) với `tweet.read`, `users.read` và `like.read`, rồi nhập token trong **Settings**. Không dùng app-only bearer token để theo dõi lượt thích. Ứng dụng không tự lấy hoặc làm mới token; khi hết hạn phải nhập token mới. Quyền endpoint, hạn mức và phí của X có thể áp dụng.
- Chọn **Translate to English** hoặc **Translate to Vietnamese** để tự nhận diện ngôn ngữ và dịch trên máy bằng Argos Translate, **Keep original content** để không dịch, hoặc **Keep English text only** để bỏ phần text được nhận diện là ngôn ngữ khác. Các chế độ vẫn đăng video. Lựa chọn được lưu trên máy và được cố định khi bắt đầu theo dõi.
- Dịch không cần tài khoản và không gửi text tới dịch vụ dịch. Lần đầu gặp một cặp ngôn ngữ, ứng dụng cần kết nối mạng để tải gói Argos và tài nguyên tách câu tương ứng; các lần sau dùng dữ liệu đã cài. Khi không có gói dịch thẳng sang tiếng Việt, ứng dụng dùng tiếng Anh làm ngôn ngữ trung gian và có thể cần tải hai gói. Nếu chưa có gói hoặc tải lỗi, ứng dụng báo lỗi và cho thử lại hoặc đổi sang giữ nguyên nội dung. Chế độ dịch và chế độ chỉ giữ tiếng Anh chọn ngôn ngữ có khả năng cao nhất; chế độ chỉ giữ tiếng Anh bỏ text không thể nhận diện mà không chặn video. Nhận diện và chất lượng dịch không hoàn hảo, đặc biệt với text ngắn hoặc nhiều ngôn ngữ; ứng dụng có thể nhận diện nhầm ngôn ngữ.
- Trong Electron, bước chuẩn bị nội dung được giới hạn 5 phút và chạy tách biệt trước khi gửi Telegram. Nếu quá thời gian, video đã tải được giữ lại để thử đăng lại hoặc chọn giữ nguyên nội dung. Sau đó giao diện hiển thị riêng bước đang chờ Telegram xác nhận; không thử lại khi bước gửi vẫn đang chạy.
- Theo mặc định, gói dịch và tệp tải tạm được lưu dưới `%USERPROFILE%\.local\share\argos-translate` và `%USERPROFILE%\.local\cache\argos-translate`. Cần đủ dung lượng trên ổ chứa hồ sơ Windows ngay cả khi ứng dụng nằm trên ổ khác.
- Token bot và token X được lưu trong Windows Credential Manager của tài khoản Windows hiện tại khi nhấn **Save** hoặc bắt đầu sử dụng. Chúng không được ghi vào danh sách kênh. Có thể xóa từng token trong **Settings**; không chia sẻ token hoặc tài khoản Windows. Nếu phiên bản trước đã lưu khóa Azure, khóa cũ vẫn còn trong Windows Credential Manager và có thể xóa thủ công.

## Theo dõi lượt thích

Chọn kênh rồi bật **Likes monitoring** trong **X likes monitor**. Công tắc hiển thị trạng thái bật/tắt riêng; ứng dụng không tự bật theo dõi khi khởi động lại. Ứng dụng dùng tài khoản ứng với token X, lấy danh sách lượt thích hiện tại làm mốc và chỉ xử lý các bài mới phát hiện sau mốc đó có video đính kèm trực tiếp. Kênh đích được cố định khi bắt đầu theo dõi; tắt và bật lại để đổi kênh. Bài đang xử lý vẫn tiếp tục khi tắt theo dõi. Video và text được xử lý như khi đăng thủ công; các bài chờ được xử lý lần lượt.

Theo dõi chỉ chạy khi ứng dụng mở, kiểm tra sau mỗi 60 giây **không phải tức thời**, và phụ thuộc dữ liệu X API. Lượt thích rồi bỏ thích giữa hai lần kiểm tra, bài không còn trong kết quả API, và hoạt động khi ứng dụng đóng hoặc theo dõi dừng có thể bị bỏ lỡ. Cùng một bài chỉ được xử lý một lần trong một lần chạy theo dõi. Mỗi lần kiểm tra đọc tối đa 10 trang, 100 bài/trang; nếu API còn trang tiếp theo thì ứng dụng dừng và báo lỗi thay vì âm thầm coi là đã kiểm tra đủ. Nhiều trang có thể tốn hạn mức hoặc phí API. Hàng chờ và trạng thái thử lại chỉ tồn tại khi ứng dụng mở.

Đóng cửa sổ bằng nút **X** sẽ ẩn ứng dụng vào khay hệ thống, không dừng theo dõi hay tác vụ đang chạy. Nhấp biểu tượng khay hoặc chọn **Open Veyra** để mở lại; chọn **Quit** trong menu khay để dừng và thoát hẳn. Nếu tính năng tự động gặp lỗi khi cửa sổ đang ẩn, ứng dụng gửi thông báo Windows để mở lại và kiểm tra. Windows có thể xếp biểu tượng trong vùng biểu tượng ẩn.

## Tiện ích Like cho Microsoft Edge

Veyra có extension giải nén để ghi nhận nút Like trên X, Instagram, Threads, YouTube, TikTok và Facebook rồi chuyển link bài viết về ứng dụng đang chạy. Trong **Settings → Edge extension**, nhấn **Create / show pairing code**. Trên Edge mở `edge://extensions`, bật **Chế độ nhà phát triển**, chọn **Tải giải nén** và trỏ tới thư mục `edge-extension` trong thư mục build (cùng cấp với `app`) hoặc trong mã nguồn. Mở popup extension, dán mã ghép đôi, nhấn **Lưu**, rồi bật **Theo dõi nút Like**. Tải lại các tab mạng xã hội đang mở sau khi cài extension. Nút **Rotate code** trong Veyra sẽ thu hồi mã cũ nếu cần ghép đôi lại.

Extension chỉ gửi URL của bài khi bạn chủ động bấm Like; không gửi nội dung bài, thông tin đăng nhập hay token mạng xã hội. Cầu nối chỉ lắng nghe trên `127.0.0.1`; mã ghép đôi được mã hóa trong hồ sơ Veyra và extension giữ cục bộ các link chưa gửi để thử lại khi ứng dụng chưa mở. Link và lịch sử đăng hiện trong **Edge like history**, được lưu trên máy; chọn **Use link** để tiếp tục đăng hoặc tải thủ công như trước.

Chọn kênh và chế độ nội dung trên màn hình chính, rồi bật **Auto-post** để xử lý các bài đang chờ và lượt Like mới. Kênh và chế độ được cố định khi bật; tắt và bật lại để thay đổi. Tối đa ba bài Edge được tải và đăng song song, độc lập với luồng thủ công; các bước dịch được tuần tự hóa để tránh xung đột cài mô hình. Công tắc tự tắt khi mở lại ứng dụng. Tắt công tắc không hủy các bài đã bắt đầu. Nếu gửi thất bại hoặc ứng dụng bị gián đoạn, kiểm tra kênh trước khi đăng lại để tránh trùng.

Nhấn **Preview** trên từng bài để tải video và tạo ảnh thu nhỏ; sau khi tải, nhấn ảnh để phóng lớn hoặc **Video** để mở bằng trình phát trên máy. Ảnh cũng được tạo trong quá trình tự đăng khi video hỗ trợ. Video và ảnh xem trước nằm trong thư mục tải `Veyra Edge`; xóa một mục trong danh sách không xóa tệp. Bộ chọn nút/link tùy thuộc giao diện từng mạng và có thể cần cập nhật khi nền tảng thay đổi trang.

## Thử lại khi lỗi

Nếu tải hoặc lấy text lỗi, sửa lỗi rồi thử lại. Nếu đang theo dõi thì ứng dụng dừng, giữ bài lỗi trong hàng chờ và có thể bắt đầu theo dõi lại để thử bài đó. Nếu dịch hoặc đăng Telegram lỗi, các tệp vẫn nằm trên máy; sửa cấu hình rồi nhấn **Retry posting**. Ứng dụng bỏ qua các video và phần text đã được Telegram xác nhận. Nếu chưa video nào được xác nhận, có thể chọn kênh khác trước khi thử lại; nếu đã đăng được một phần, phần còn lại gửi đến kênh ban đầu.

Khi kết nối gián đoạn, Telegram có thể đã nhận nội dung đang gửi dù ứng dụng chưa nhận được xác nhận. Kiểm tra kênh trước khi xác nhận thử lại để tránh trùng. Không tắt ứng dụng nếu cần giữ hàng chờ hoặc khả năng thử lại.

## Chạy từ mã nguồn

Trên Windows, cài Node.js 22 trở lên và Python 3.13 có hỗ trợ Tkinter, sau đó chạy trong PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
npm ci
npm start
```

Giao diện Tkinter cũ vẫn có thể chạy bằng `.\.venv\Scripts\python.exe app.py` trong khi chuyển đổi; không chạy đồng thời hai phiên bản nếu đang sửa cấu hình hoặc tự động đăng.

## Build ứng dụng Windows

Sau khi cài dependencies như trên, chạy `.\scripts\build-electron.ps1`. Script tạo một thư mục mới trong `dist`, không ghi đè bản build cũ, và in đường dẫn tới `Veyra.exe` cùng extension Edge trong thư mục `edge-extension`. Giữ nguyên toàn bộ thư mục `Veyra-win32-x64` cùng tệp EXE và thư mục `edge-extension`; thư mục `backend` cạnh `app` là đầu ra trung gian, không cần phân phối. Có thể chọn đường dẫn mới bằng `.\scripts\build-electron.ps1 -Output dist\ten-thu-muc-moi`.

Backend Python được đóng gói kèm FFmpeg, Argos Translate và các DLL SentencePiece, nên máy chạy bản build không cần cài Python hay Node.js. Gói dịch ngoại tuyến làm tăng dung lượng đáng kể; khả năng tải video phụ thuộc vào nền tảng và phiên bản yt-dlp.

## Nguyên tắc giao diện

- Điều hướng ngang phân biệt rõ thao tác chính và cài đặt; trạng thái tác vụ luôn nằm cạnh luồng xử lý.
- Dùng chung kiểu nút, trường nhập, khoảng cách và trạng thái chọn; hành động đăng là ưu tiên thị giác chính.
- Theme có xem trước và hỗ trợ bàn phím, độ tương phản, thu nhỏ cửa sổ và giảm chuyển động.
