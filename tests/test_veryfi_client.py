"""Testy volitelného Veryfi enginu – jen mock HTTP a syntetická data.

Žádné živé volání ani skutečné účtenky; klíče v testech jsou falešné.
"""
import io
import json
import urllib.error
from datetime import date, datetime

import pytest

from utils.veryfi_client import (
    FREE_MONTHLY_LIMIT,
    VeryfiAuthError,
    VeryfiConfig,
    VeryfiError,
    VeryfiNotConfigured,
    VeryfiQuotaExceeded,
    VeryfiRateLimitError,
    load_dotenv,
    map_document,
    monthly_usage,
    process_receipt_bytes,
)

CONFIG = VeryfiConfig(client_id="test-client", api_key="test-key")
TODAY = date(2026, 12, 31)

SYNTHETIC_DOCUMENT = {
    "id": 12345,
    "vendor": {"name": "Syntetický obchod s.r.o."},
    "date": "2026-12-30 10:15:00",
    "total": 242.0,
    "currency_code": "CZK",
    "payment": {"type": "card"},
    "invoice_number": "SYN-001",
    "ocr_text": "Syntetický obchod\nCELKEM 242,00 Kč",
    "line_items": [
        {"description": "Zboží A", "quantity": 1, "price": 121.0,
         "total": 121.0, "tax_rate": 21},
        {"description": "Zboží B", "quantity": 2, "price": 60.5,
         "total": 121.0, "tax_rate": 0.12},
    ],
    "tax_lines": [
        {"rate": 21, "base": 100.0, "total": 21.0, "total_inclusive": 121.0},
        {"rate": 12, "base": 108.04, "total": 12.96, "total_inclusive": 121.0},
    ],
}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def fake_opener(document=None, captured=None):
    def opener(request, timeout=None):
        if captured is not None:
            captured["request"] = request
            captured["timeout"] = timeout
            captured["payload"] = json.loads(request.data.decode("utf-8"))
        body = json.dumps(document or SYNTHETIC_DOCUMENT).encode("utf-8")
        return FakeResponse(body)
    return opener


def test_map_document_items_and_vat():
    info = map_document(SYNTHETIC_DOCUMENT)
    assert info["merchant"] == "Syntetický obchod s.r.o."
    assert info["date"] == datetime(2026, 12, 30, 10, 15)
    assert info["total"] == 242.0
    assert info["currency"] == "CZK"
    assert info["payment_method"] == "card"
    assert info["receipt_number"] == "SYN-001"
    assert [item["tax_rate"] for item in info["items"]] == [21.0, 12.0]
    assert info["items"][1]["quantity"] == 2.0
    assert info["vat_rates"] == [
        {"rate": 21.0, "base": 100.0, "vat": 21.0, "gross": 121.0},
        {"rate": 12.0, "base": 108.04, "vat": 12.96, "gross": 121.0},
    ]
    assert info["specific_data"]["items"] == info["items"]
    assert "CELKEM" in info["ocr_text"]


def test_map_document_missing_fields_and_unsupported_currency():
    info = map_document({"currency_code": "USD"})
    assert info["merchant"] == ""
    assert info["date"] is None
    assert info["total"] == 0.0
    assert info["currency"] == ""
    assert info["specific_data"]["original_currency"] == "USD"
    assert info["items"] == []
    assert info["vat_rates"] == []


def test_process_sends_auto_delete_and_bearer_header(tmp_path):
    captured = {}
    usage = tmp_path / "usage.json"
    info = process_receipt_bytes(
        b"fake-jpeg-bytes", "uctenka.jpg", config=CONFIG,
        opener=fake_opener(captured=captured), usage_path=usage, today=TODAY,
    )
    assert info["merchant"] == "Syntetický obchod s.r.o."
    assert captured["payload"]["auto_delete"] is True
    assert captured["payload"]["file_name"] == "uctenka.jpg"
    assert captured["payload"]["file_data"]
    headers = {k.lower(): v for k, v in captured["request"].header_items()}
    assert headers["client-id"] == "test-client"
    assert headers["authorization"] == "Bearer test-key"
    assert captured["timeout"] == 30
    assert monthly_usage(usage, TODAY) == 1


def test_process_legacy_apikey_header(tmp_path):
    captured = {}
    config = VeryfiConfig(client_id="cid", api_key="key", username="user")
    process_receipt_bytes(
        b"bytes", config=config, opener=fake_opener(captured=captured),
        usage_path=tmp_path / "usage.json", today=TODAY,
    )
    headers = {k.lower(): v for k, v in captured["request"].header_items()}
    assert headers["authorization"] == "apikey user:key"


def test_missing_keys_sends_nothing(tmp_path):
    def opener(request, timeout=None):  # pragma: no cover - nesmí se zavolat
        raise AssertionError("bez klíčů se nesmí nic odeslat")

    with pytest.raises(VeryfiNotConfigured):
        process_receipt_bytes(
            b"bytes", config=VeryfiConfig(), opener=opener,
            usage_path=tmp_path / "usage.json", today=TODAY,
        )


def _http_error(code):
    def opener(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url, code, "error", hdrs=None, fp=None)
    return opener


@pytest.mark.parametrize("code,error", [
    (401, VeryfiAuthError),
    (429, VeryfiRateLimitError),
    (500, VeryfiError),
])
def test_http_errors_are_friendly(tmp_path, code, error):
    with pytest.raises(error):
        process_receipt_bytes(
            b"bytes", config=CONFIG, opener=_http_error(code),
            usage_path=tmp_path / "usage.json", today=TODAY,
        )


def test_timeout_is_friendly(tmp_path):
    def opener(request, timeout=None):
        raise TimeoutError("timed out")

    with pytest.raises(VeryfiError, match="Tesseract"):
        process_receipt_bytes(
            b"bytes", config=CONFIG, opener=opener,
            usage_path=tmp_path / "usage.json", today=TODAY,
        )


def test_quota_hard_stop_at_100(tmp_path):
    usage = tmp_path / "usage.json"
    usage.write_text(json.dumps({"2026-12": FREE_MONTHLY_LIMIT}), encoding="utf-8")

    def opener(request, timeout=None):  # pragma: no cover - nesmí se zavolat
        raise AssertionError("nad limit se nesmí nic odeslat")

    with pytest.raises(VeryfiQuotaExceeded, match="Tesseract"):
        process_receipt_bytes(
            b"bytes", config=CONFIG, opener=opener,
            usage_path=usage, today=TODAY,
        )


def test_load_dotenv_does_not_overwrite(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# komentář\nVERYFI_CLIENT_ID=z-env-souboru\nVERYFI_API_KEY='klic'\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("VERYFI_CLIENT_ID", "z-prostredi")
    monkeypatch.delenv("VERYFI_API_KEY", raising=False)
    load_dotenv(env_file)
    config = VeryfiConfig.from_env(load_env_file=False)
    assert config.client_id == "z-prostredi"
    assert config.api_key == "klic"
    assert config.configured
