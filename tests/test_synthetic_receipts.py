"""Měření přesnosti na syntetických účtenkách (SCA-02) + CLI (SCA-04)
+ mazání dočasných souborů (SCA-03).

Přesnost se počítá přes pole merchant/total/currency/vat_rates všech
vzorků a vypíše se; test padá, když klesne pod práh. Po změně parseru
porovnej vypsané číslo s předchozím během.
"""
import json
from pathlib import Path

import pytest

from cli import receipt_to_json
from utils.receipt_parser import extract_receipt_info
from utils.temp_files import temporary_file
from utils.vat import extract_vat_rates

FIXTURES = Path(__file__).parent / "fixtures" / "synthetic_receipts.json"
RECEIPTS = json.loads(FIXTURES.read_text(encoding="utf-8"))["receipts"]


def _checks(receipt):
    info = extract_receipt_info(receipt["text"])
    expected = receipt["expected"]
    return {
        "merchant": expected["merchant_contains"].lower() in (info["merchant"] or "").lower(),
        "total": info["total"] == pytest.approx(expected["total"]),
        "currency": info["currency"] == expected["currency"],
        "vat_rates": [r["rate"] for r in extract_vat_rates(receipt["text"])]
        == expected["vat_rates"],
    }


def test_synthetic_accuracy(capsys):
    total = passed = 0
    for receipt in RECEIPTS:
        for field, ok in _checks(receipt).items():
            total += 1
            passed += ok
            if not ok:
                print(f"CHYBA {receipt['id']}: pole {field}")
    accuracy = passed / total
    print(f"Přesnost syntetických účtenek: {passed}/{total} = {accuracy:.0%}")
    assert accuracy >= 0.75


def test_vat_line_amounts():
    rates = extract_vat_rates(RECEIPTS[0]["text"])
    by_rate = {r["rate"]: r for r in rates}
    assert by_rate[21.0]["vat"] == pytest.approx(32.80)
    assert by_rate[12.0]["base"] == pytest.approx(57.77)


def test_cli_json_shape():
    payload = receipt_to_json(RECEIPTS[0]["text"])
    assert payload["schema_version"] == 1
    assert payload["total"] == pytest.approx(253.80)
    assert [r["rate"] for r in payload["vat_rates"]] == [21.0, 12.0]
    json.dumps(payload)  # musí jít serializovat


def test_temporary_file_deleted_on_success_and_error():
    with temporary_file() as path:
        assert Path(path).exists()
    assert not Path(path).exists()

    with pytest.raises(RuntimeError):
        with temporary_file() as path2:
            raise RuntimeError("simulovaná chyba OCR")
    assert not Path(path2).exists()
