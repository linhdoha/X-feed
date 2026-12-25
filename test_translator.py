import json
import unittest
from unittest.mock import patch

from translator import TranslationError, translate_to_english, validate_translator_credentials


class Response:
    status = 200
    body = b""

    def read(self, size):
        return self.body


class Connection:
    def __init__(self):
        self.response = Response()
        self.closed = False

    def request(self, method, path, body, headers):
        self.request_args = method, path, body, headers

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


class TranslatorTests(unittest.TestCase):
    def setUp(self):
        self.connection = Connection()
        patcher = patch("translator.http.client.HTTPSConnection", return_value=self.connection)
        patcher.start()
        self.addCleanup(patcher.stop)

    def response(self, language, text):
        self.connection.response.body = json.dumps([{
            "detectedLanguage": {"language": language},
            "translations": [{"text": text}],
        }]).encode("utf-8")

    def test_detects_and_translates_non_english(self):
        self.response("vi", "Hello\nworld")
        self.assertEqual(translate_to_english("Xin chào\nthế giới", "region:secret"), "Hello\nworld")
        method, path, body, headers = self.connection.request_args
        self.assertEqual(method, "POST")
        self.assertIn("to=en", path)
        self.assertEqual(json.loads(body), [{"text": "Xin chào\nthế giới"}])
        self.assertEqual(headers["Ocp-Apim-Subscription-Region"], "region")
        self.assertTrue(self.connection.closed)

    def test_english_original_is_preserved(self):
        self.response("en", "Changed text")
        self.assertEqual(translate_to_english("Original\ntext", "region:secret"), "Original\ntext")

    def test_errors_are_explicit_and_do_not_leak_key(self):
        self.connection.response.status = 401
        self.connection.response.body = b"secret"
        with self.assertRaises(TranslationError) as error:
            translate_to_english("text", "region:secret")
        self.assertNotIn("secret", str(error.exception))
        self.connection.response.status = 200
        self.connection.response.body = b'[]'
        with self.assertRaises(TranslationError):
            translate_to_english("text", "region:secret")
        with self.assertRaises(ValueError):
            validate_translator_credentials("region:bad\nheader")


if __name__ == "__main__":
    unittest.main()
