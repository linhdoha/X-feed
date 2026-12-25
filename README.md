# X Video Downloader

Ứng dụng Windows tải video từ bài viết X công khai. Chỉ tải nội dung bạn có quyền lưu; X có thể yêu cầu đăng nhập hoặc hạn chế truy cập.

## Sử dụng

Tải `X.Video.Downloader.exe` từ mục Releases và mở ứng dụng. Dán link bài viết X, chọn thư mục lưu, rồi nhấn **Tải video xuống**. Sau khi tải xong, đường dẫn tệp cuối được hiển thị; nhấn **Hiện tệp** để chọn tệp đó trong Explorer.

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
