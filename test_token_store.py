import subprocess
import sys
import unittest
import uuid
from unittest.mock import patch

from token_store import TokenStore, TokenStoreError, pywintypes, win32cred


class TokenStoreTests(unittest.TestCase):
    def test_not_found_is_empty_and_other_failures_are_reported(self):
        store = TokenStore("test-target")
        with patch("token_store.win32cred.CredRead", side_effect=pywintypes.error(1168, "read", "missing")):
            self.assertIsNone(store.load())
        with patch("token_store.win32cred.CredRead", side_effect=pywintypes.error(5, "read", "denied")):
            with self.assertRaisesRegex(TokenStoreError, "mã 5"):
                store.load()

    def test_write_and_delete_errors_are_not_silent(self):
        store = TokenStore("test-target")
        with patch("token_store.win32cred.CredWrite", side_effect=pywintypes.error(5, "write", "denied")):
            with self.assertRaises(TokenStoreError):
                store.save("123:fake")
        with patch("token_store.win32cred.CredDelete", side_effect=pywintypes.error(5, "delete", "denied")):
            with self.assertRaises(TokenStoreError):
                store.delete()

    def test_invalid_stored_token_is_reported(self):
        store = TokenStore("test-target")
        with patch("token_store.win32cred.CredRead", return_value={"CredentialBlob": "bad".encode("utf-16-le")}):
            with self.assertRaises(TokenStoreError):
                store.load()

    def test_windows_credential_survives_a_new_process_and_can_be_deleted(self):
        target = "X Video Downloader/test/" + uuid.uuid4().hex
        store = TokenStore(target)
        self.addCleanup(store.delete)
        self.assertIsNone(store.load())
        store.save("123:fake_test_token")
        code = (
            "from token_store import TokenStore; "
            f"assert TokenStore({target!r}).load() == '123:fake_test_token'"
        )
        subprocess.run([sys.executable, "-c", code], check=True, capture_output=True)
        store.delete()
        self.assertIsNone(store.load())


if __name__ == "__main__":
    unittest.main()
