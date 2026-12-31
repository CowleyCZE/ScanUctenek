import pytest
from datetime import datetime
import openpyxl

from utils.excel_export import export_to_excel, validate_receipt
from utils.cell_mapping import get_cell_range, find_next_empty_cell

# --- Testy pro validaci účtenky ---

@pytest.fixture
def valid_receipt_data():
    """Poskytuje validní data účtenky pro testy."""
    return {
        'merchant': 'Testovací Obchod',
        'date': datetime(2024, 7, 30),
        'total': 150.75,
        'currency': 'CZK',
        'payment_method': 'Kartou',
        'purpose': 'Pohonné hmoty',
        'receipt_number': '12345'
    }

def test_validate_receipt_valid(valid_receipt_data):
    """Testuje validaci s kompletními a správnými daty."""
    assert validate_receipt(valid_receipt_data) is True

def test_validate_receipt_invalid_missing_field(valid_receipt_data):
    """Testuje validaci, když chybí povinné pole."""
    del valid_receipt_data['total']
    assert validate_receipt(valid_receipt_data) is False

def test_validate_receipt_invalid_data_type(valid_receipt_data):
    """Testuje validaci s nesprávným datovým typem."""
    valid_receipt_data['total'] = 'sto padesát'
    assert validate_receipt(valid_receipt_data) is False

def test_validate_receipt_invalid_value(valid_receipt_data):
    """Testuje validaci s neplatnou hodnotou (např. záporná částka)."""
    valid_receipt_data['total'] = -100
    assert validate_receipt(valid_receipt_data) is False

    valid_receipt_data['total'] = 100
    valid_receipt_data['currency'] = 'USD' # Nepodporovaná měna
    assert validate_receipt(valid_receipt_data) is False

# --- Testy pro export do Excelu ---

def test_export_to_excel_single_receipt(valid_receipt_data):
    """Testuje export jedné účtenky a ověřuje obsah buňky a komentáře."""
    receipts = [valid_receipt_data]
    column_mapping = {
        'date': 'Datum', 'merchant': 'Obchodník', 'total': 'Celková částka',
        'payment_method': 'Způsob platby', 'purpose': 'Účel', 'currency': 'Měna'
    }

    excel_bytes = export_to_excel(receipts, column_mapping)
    assert excel_bytes is not None

    # Načtení workbooku z paměti pro ověření obsahu
    workbook = openpyxl.load_workbook(excel_bytes)
    sheet = workbook.active

    # Očekávaná buňka pro ('Pohonné hmoty', 'CZK', 'Kartou') je D12
    target_cell = 'D12'
    cell = sheet[target_cell]

    assert cell.value == valid_receipt_data['total']
    assert cell.comment is not None
    assert valid_receipt_data['merchant'] in cell.comment.text
    assert valid_receipt_data['receipt_number'] in cell.comment.text

def test_export_to_excel_multiple_receipts(valid_receipt_data):
    """Testuje export více účtenek a ověřuje, že se zapisují do správných buněk."""
    receipt1 = valid_receipt_data
    receipt2 = {
        'merchant': 'Jiný Obchod', 'date': datetime(2024, 7, 31), 'total': 2500.0,
        'currency': 'EUR', 'payment_method': 'Hotovost', 'purpose': 'Mýtné', 'receipt_number': '67890'
    }
    receipts = [receipt1, receipt2]
    column_mapping = {
        'date': 'Datum', 'merchant': 'Obchodník', 'total': 'Celková částka',
        'payment_method': 'Způsob platby', 'purpose': 'Účel', 'currency': 'Měna'
    }

    excel_bytes = export_to_excel(receipts, column_mapping)
    workbook = openpyxl.load_workbook(excel_bytes)
    sheet = workbook.active

    # Ověření první účtenky
    cell1 = sheet['D12'] # Pohonné hmoty, CZK, Kartou
    assert cell1.value == receipt1['total']

    # Ověření druhé účtenky
    cell2 = sheet['C20'] # Mýtné, EUR, Hotovost
    assert cell2.value == receipt2['total']
    assert receipt2['merchant'] in cell2.comment.text

def test_export_to_excel_ubytovani_is_mapped(valid_receipt_data):
    """
    Ověřuje, že 'Ubytování' je správně mapováno v CELL_MAPPINGS
    a export zapisuje částku do očekávané buňky.
    """
    receipt = valid_receipt_data
    receipt['purpose'] = 'Ubytování'
    receipt['currency'] = 'EUR'
    receipt['payment_method'] = 'Kartou'

    # Očekáváme, že get_cell_range vrátí rozsah pro Ubytování/EUR/Kartou
    cell_range = get_cell_range(receipt['purpose'], receipt['currency'], receipt['payment_method'])
    assert cell_range is not None

    excel_bytes = export_to_excel([receipt], {})
    workbook = openpyxl.load_workbook(excel_bytes)
    sheet = workbook.active

    # Očekávaná startovní buňka pro Ubytování/EUR/Kartou je B27
    assert sheet['B27'].value == receipt['total']


def test_validate_and_export_accepts_plain_date(valid_receipt_data):
    """Regrese: st.date_input vrací datetime.date, ne datetime.

    Účtenka uložená z UI proto dřív neprošla validací a export
    vrátil prázdný soubor.
    """
    from datetime import date

    valid_receipt_data['date'] = date(2026, 12, 31)
    assert validate_receipt(valid_receipt_data) is True

    excel_bytes = export_to_excel([valid_receipt_data], {})
    assert len(excel_bytes.getvalue()) > 0
    workbook = openpyxl.load_workbook(excel_bytes)
    assert workbook.active['D12'].value == valid_receipt_data['total']


def test_export_without_receipts_raises():
    with pytest.raises(ValueError):
        export_to_excel([], {})


def test_export_with_only_invalid_receipts_raises(valid_receipt_data):
    valid_receipt_data['date'] = '31.12.2026'
    with pytest.raises(ValueError):
        export_to_excel([valid_receipt_data], {})


def test_export_appends_to_existing_workbook(valid_receipt_data):
    """Nové účtenky se přidají do Excelu z minula za ty stávající."""
    first = export_to_excel([valid_receipt_data], {}).getvalue()

    second_receipt = dict(valid_receipt_data)
    second_receipt['merchant'] = 'Druhý Obchod'
    second_receipt['total'] = 200.0
    combined = export_to_excel(
        [second_receipt], {}, existing_workbook=first
    ).getvalue()

    workbook = openpyxl.load_workbook(__import__('io').BytesIO(combined))
    sheet = workbook.active
    # Pohonné hmoty / CZK / Kartou: D12 první, D13 přidaná
    assert sheet['D12'].value == valid_receipt_data['total']
    assert sheet['D13'].value == 200.0
    assert 'Druhý Obchod' in sheet['D13'].comment.text


def test_export_invalid_existing_workbook_raises(valid_receipt_data):
    with pytest.raises(ValueError):
        export_to_excel(
            [valid_receipt_data], {}, existing_workbook=b'toto neni excel'
        )
