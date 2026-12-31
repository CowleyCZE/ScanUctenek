"""Testy integrace OCR.space (bez skutečného volání API)."""

import io
import json
import urllib.error
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from utils.exceptions import (
    OcrError,
    OcrSpaceError,
    OcrSpaceNotConfiguredError,
    OcrSpaceQuotaError,
)
from utils.ocr_space import (
    OcrSpaceConfig,
    clear_cache,
    encode_image_for_upload,
    fallback_enabled,
    map_language,
    perform_ocr_space,
)
from utils.ocr_utils import perform_ocr


@pytest.fixture(autouse=True)
def _clean_ocr_space_state(monkeypatch, tmp_path):
    import utils.ocr_space as ocr_space_module

    clear_cache()
    ocr_space_module._usage_in_memory.clear()
    monkeypatch.setenv("OCR_SPACE_USAGE_FILE", str(tmp_path / "usage.json"))
    monkeypatch.delenv("OCR_SPACE_FALLBACK", raising=False)
    monkeypatch.delenv("OCR_SPACE_API_KEY", raising=False)
    yield
    clear_cache()
    ocr_space_module._usage_in_memory.clear()


def _config(tmp_path, **overrides):
    values = {
        "api_key": "test-key",
        "usage_file": str(tmp_path / "usage.json"),
    }
    values.update(overrides)
    return OcrSpaceConfig(**values)


def _image(size=(200, 100), color=(255, 255, 255)):
    return Image.new("RGB", size, color=color)


class _FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _success_payload(text="CELKEM 123,45 Kč"):
    return {
        "ParsedResults": [{"ParsedText": text, "FileParseExitCode": 1}],
        "OCRExitCode": 1,
        "IsErroredOnProcessing": False,
        "ErrorMessage": "",
        "ProcessingTimeInMilliseconds": "321",
    }


def test_fallback_is_opt_in():
    assert fallback_enabled({}) is False
    assert fallback_enabled({"OCR_SPACE_FALLBACK": "0"}) is False
    assert fallback_enabled({"OCR_SPACE_FALLBACK": "1"}) is True


def test_language_mapping():
    assert map_language("ces", engine=2) == "auto"
    assert map_language("ces", engine=3) == "auto"
    assert map_language("ces", engine=1) == "cze"
    assert map_language("fra", engine=1) == "fre"
    assert map_language("deu", engine=1) == "ger"


def test_missing_api_key_never_calls_network(tmp_path):
    with patch("utils.ocr_space.urllib.request.urlopen") as urlopen:
        with pytest.raises(OcrSpaceNotConfiguredError):
            perform_ocr_space(_image(), config=_config(tmp_path, api_key=""))
    urlopen.assert_not_called()


def test_non_https_endpoint_rejected(tmp_path):
    with pytest.raises(OcrSpaceError):
        perform_ocr_space(
            _image(),
            config=_config(tmp_path, endpoint="http://api.ocr.space/parse/image"),
        )


def test_successful_call_sends_key_in_header_not_url(tmp_path):
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.header_items())
        captured["body"] = request.data
        captured["timeout"] = timeout
        return _FakeResponse(_success_payload())

    with patch("utils.ocr_space.urllib.request.urlopen", side_effect=fake_urlopen):
        result = perform_ocr_space(_image(), language="ces", config=_config(tmp_path))

    assert result.text == "CELKEM 123,45 Kč"
    assert result.processing_time_ms == 321
    assert "test-key" not in captured["url"]
    assert captured["headers"].get("Apikey") == "test-key"
    assert b'name="OCREngine"' in captured["body"]
    assert b'name="isTable"' in captured["body"]
    assert b"auto" in captured["body"]


def test_second_identical_call_uses_cache(tmp_path):
    with patch(
        "utils.ocr_space.urllib.request.urlopen",
        return_value=_FakeResponse(_success_payload()),
    ) as urlopen:
        first = perform_ocr_space(_image(), config=_config(tmp_path))
        second = perform_ocr_space(_image(), config=_config(tmp_path))

    assert urlopen.call_count == 1
    assert first.from_cache is False
    assert second.from_cache is True
    assert second.text == first.text


def test_api_error_message_is_reported(tmp_path):
    payload = {
        "ParsedResults": [],
        "OCRExitCode": 3,
        "IsErroredOnProcessing": True,
        "ErrorMessage": "Unable to parse the file",
    }
    with patch(
        "utils.ocr_space.urllib.request.urlopen",
        return_value=_FakeResponse(payload),
    ):
        with pytest.raises(OcrSpaceError, match="Unable to parse"):
            perform_ocr_space(_image(), config=_config(tmp_path))


def test_http_429_is_quota_error(tmp_path):
    error = urllib.error.HTTPError(
        "https://api.ocr.space/parse/image", 429, "Too Many", {}, None
    )
    with patch("utils.ocr_space.urllib.request.urlopen", side_effect=error):
        with pytest.raises(OcrSpaceQuotaError):
            perform_ocr_space(_image(), config=_config(tmp_path))


def test_network_failure_is_ocr_error(tmp_path):
    with patch(
        "utils.ocr_space.urllib.request.urlopen",
        side_effect=urllib.error.URLError("offline"),
    ):
        with pytest.raises(OcrSpaceError, match="není dostupné"):
            perform_ocr_space(_image(), config=_config(tmp_path))


def test_daily_limit_blocks_before_network(tmp_path):
    config = _config(tmp_path, daily_limit=1)
    with patch(
        "utils.ocr_space.urllib.request.urlopen",
        return_value=_FakeResponse(_success_payload()),
    ) as urlopen:
        perform_ocr_space(_image(color=(255, 255, 255)), config=config)
        clear_cache()
        with pytest.raises(OcrSpaceQuotaError):
            perform_ocr_space(_image(color=(0, 0, 0)), config=config)
    assert urlopen.call_count == 1


def test_large_image_is_compressed_under_limit():
    rng = np.random.default_rng(42)
    noisy = Image.fromarray(rng.integers(0, 256, (1200, 900, 3), dtype=np.uint8))
    data, filename, content_type = encode_image_for_upload(noisy, max_bytes=100_000)
    assert len(data) <= 100_000
    assert filename.endswith(".jpg")
    assert content_type == "image/jpeg"
    with Image.open(io.BytesIO(data)) as reopened:
        assert reopened.size[0] > 0


def test_grayscale_image_goes_as_png():
    data, filename, content_type = encode_image_for_upload(
        Image.new("L", (100, 50), color=255)
    )
    assert filename == "receipt.png"
    assert content_type == "image/png"
    assert data.startswith(b"\x89PNG")


def _blank_array():
    return np.full((50, 100), 255, dtype=np.uint8)


def test_perform_ocr_without_fallback_never_calls_cloud(monkeypatch):
    monkeypatch.delenv("OCR_SPACE_FALLBACK", raising=False)
    with patch("pytesseract.image_to_string", return_value=""), patch(
        "pytesseract.image_to_data", return_value={"conf": [], "text": []}
    ), patch("utils.ocr_space.perform_ocr_space") as cloud:
        text, data = perform_ocr(_blank_array(), language="ces")
    assert text == ""
    assert data["metadata"]["provider"] == "tesseract"
    cloud.assert_not_called()


def test_perform_ocr_fallback_on_empty_tesseract(monkeypatch):
    monkeypatch.setenv("OCR_SPACE_FALLBACK", "1")
    monkeypatch.setenv("OCR_SPACE_API_KEY", "test-key")
    original = _image()
    with patch("pytesseract.image_to_string", return_value=""), patch(
        "pytesseract.image_to_data", return_value={"conf": [], "text": []}
    ), patch(
        "utils.ocr_space.urllib.request.urlopen",
        return_value=_FakeResponse(_success_payload("OBCHOD\nCELKEM 10,00")),
    ):
        text, data = perform_ocr(
            _blank_array(), language="ces", original_image=original
        )
    assert "CELKEM" in text
    assert data["metadata"]["provider"] == "ocr.space"
    assert data["metadata"]["fallback_reason"] == "empty_text"


def test_perform_ocr_fallback_failure_keeps_tesseract_result(monkeypatch):
    monkeypatch.setenv("OCR_SPACE_FALLBACK", "1")
    monkeypatch.delenv("OCR_SPACE_API_KEY", raising=False)
    with patch("pytesseract.image_to_string", return_value=""), patch(
        "pytesseract.image_to_data", return_value={"conf": [], "text": []}
    ):
        text, data = perform_ocr(_blank_array(), language="ces")
    assert text == ""
    assert "OCR_SPACE_API_KEY" in data["metadata"]["fallback_error"]


def test_perform_ocr_direct_cloud_provider(monkeypatch):
    monkeypatch.setenv("OCR_SPACE_API_KEY", "test-key")
    with patch(
        "utils.ocr_space.urllib.request.urlopen",
        return_value=_FakeResponse(_success_payload()),
    ):
        text, data = perform_ocr(
            _blank_array(), language="ces", ocr_provider="ocr.space"
        )
    assert text == "CELKEM 123,45 Kč"
    assert data["metadata"]["provider"] == "ocr.space"


def test_explicit_cloud_fallback_overrides_env(monkeypatch):
    monkeypatch.setenv("OCR_SPACE_FALLBACK", "1")
    monkeypatch.setenv("OCR_SPACE_API_KEY", "test-key")
    with patch("pytesseract.image_to_string", return_value=""), patch(
        "pytesseract.image_to_data", return_value={"conf": [], "text": []}
    ), patch("utils.ocr_space.urllib.request.urlopen") as urlopen:
        text, _data = perform_ocr(_blank_array(), language="ces", cloud_fallback=False)
    assert text == ""
    urlopen.assert_not_called()


def test_perform_ocr_rejects_unknown_provider():
    with pytest.raises(OcrError, match="Nepodporovaný"):
        perform_ocr(_blank_array(), ocr_provider="google")
