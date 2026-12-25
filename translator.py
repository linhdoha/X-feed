import http.client
import json
import re


class TranslationError(Exception):
    pass


def validate_translator_credentials(value):
    value = value.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}:[A-Za-z0-9_-]{1,256}", value):
        raise ValueError("Nhập vùng Azure và khóa Translator hợp lệ.")
    return value


def translate_to_english(text, credentials):
    if not text.strip():
        return text
    credentials = validate_translator_credentials(credentials)
    region, key = credentials.split(":", 1)
    connection = None
    try:
        connection = http.client.HTTPSConnection("api.cognitive.microsofttranslator.com", timeout=30)
        body = json.dumps([{"text": text}], ensure_ascii=False).encode("utf-8")
        connection.request("POST", "/translate?api-version=3.0&to=en", body, {
            "Content-Type": "application/json; charset=UTF-8",
            "Ocp-Apim-Subscription-Key": key,
            "Ocp-Apim-Subscription-Region": region,
        })
        response = connection.getresponse()
        payload = response.read(1024 * 1024)
        if response.status != 200:
            raise TranslationError(f"Dịch thất bại (HTTP {response.status}). Kiểm tra khóa, vùng và hạn mức Azure.")
        try:
            result = json.loads(payload)
            detected = result[0]["detectedLanguage"]["language"]
            translated = result[0]["translations"][0]["text"]
            if not isinstance(detected, str) or not detected or not isinstance(translated, str) or not translated:
                raise ValueError
        except (ValueError, KeyError, IndexError, TypeError, UnicodeDecodeError):
            raise TranslationError("Dịch thất bại: phản hồi Azure không hợp lệ.") from None
        return text if detected.lower().split("-")[0] == "en" else translated
    except (OSError, http.client.HTTPException):
        raise TranslationError("Không kết nối được Azure Translator. Hãy thử lại.") from None
    finally:
        if connection is not None:
            connection.close()
