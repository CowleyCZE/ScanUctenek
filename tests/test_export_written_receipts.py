"""Regrese z Codex review PR #14: přeskočená účtenka nesmí být
označená jako exportovaná.

Když je rozsah buněk pro účel/měnu/platbu v existujícím Excelu plný,
export_to_excel účtenku přeskočí, ale vrátí soubor s ostatními.
Volající proto smí označit jako exportované jen účtenky ze seznamu
written_receipts.
"""

import io
from datetime import datetime

import openpyxl

from utils.excel_export import export_to_excel


def _receipt(merchant, purpose, total=100.0):
    return {
        'merchant': merchant,
        'date': datetime(2026, 12, 31),
        'total': total,
        'currency': 'CZK',
        'payment_method': 'Kartou',
        'purpose': purpose,
        'receipt_number': merchant,
    }


def test_written_receipts_excludes_skipped_when_range_full():
    # Ubytování / CZK / Kartou má rozsah D27:D31 (5 buněk).
    fillers = [_receipt(f'Hotel {i}', 'Ubytování') for i in range(5)]
    existing = export_to_excel(fillers, {}).getvalue()

    skipped = _receipt('Hotel navíc', 'Ubytování', total=999.0)
    written_ok = _receipt('Benzínka', 'Pohonné hmoty', total=500.0)
    written = []
    result = export_to_excel(
        [skipped, written_ok], {},
        existing_workbook=existing,
        written_receipts=written,
    ).getvalue()

    assert written == [written_ok]
    sheet = openpyxl.load_workbook(io.BytesIO(result)).active
    assert sheet['D12'].value == 500.0
    assert all(sheet[f'D{row}'].value != 999.0 for row in range(27, 32))


def test_written_receipts_excludes_invalid_receipt():
    invalid = _receipt('Špatné datum', 'Pohonné hmoty')
    invalid['date'] = '31.12.2026'
    ok = _receipt('Benzínka', 'Pohonné hmoty')
    written = []
    export_to_excel([invalid, ok], {}, written_receipts=written)
    assert written == [ok]
