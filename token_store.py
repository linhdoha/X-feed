from win32ctypes.pywin32 import pywintypes, win32cred

from telegram_upload import validate_telegram_token


TARGET = "X Video Downloader/Telegram Bot"
ERROR_NOT_FOUND = 1168


class TokenStoreError(Exception):
    pass


class TokenStore:
    def __init__(self, target=TARGET, validator=validate_telegram_token):
        self.target = target
        self.validator = validator

    def load(self):
        try:
            credential = win32cred.CredRead(self.target, win32cred.CRED_TYPE_GENERIC)
        except pywintypes.error as exc:
            if exc.winerror == ERROR_NOT_FOUND:
                return None
            raise TokenStoreError(f"Windows không đọc được token (mã {exc.winerror}).") from None
        try:
            return self.validator(credential["CredentialBlob"].decode("utf-16-le"))
        except (KeyError, UnicodeDecodeError, ValueError):
            raise TokenStoreError("Token đã lưu không hợp lệ. Hãy lưu lại token mới.") from None

    def save(self, token):
        token = self.validator(token)
        try:
            win32cred.CredWrite({
                "Type": win32cred.CRED_TYPE_GENERIC,
                "TargetName": self.target,
                "CredentialBlob": token,
                "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
                "UserName": "Telegram bot",
            })
        except pywintypes.error as exc:
            raise TokenStoreError(f"Windows không lưu được token (mã {exc.winerror}).") from None
        return token

    def delete(self):
        try:
            win32cred.CredDelete(self.target, win32cred.CRED_TYPE_GENERIC)
        except pywintypes.error as exc:
            if exc.winerror != ERROR_NOT_FOUND:
                raise TokenStoreError(f"Windows không xóa được token (mã {exc.winerror}).") from None
