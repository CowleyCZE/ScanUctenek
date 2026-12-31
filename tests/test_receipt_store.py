from datetime import datetime

from utils.receipt_store import load_receipts, save_receipts


def _receipt():
    return {
        'merchant': 'Test',
        'date': datetime(2026, 12, 31),
        'total': 74.9,
        'currency': 'CZK',
        'category': 'fuel',
        'purpose': 'Pohonné hmoty',
        'payment_method': 'Kartou',
        'exported': False,
        'timestamp': datetime(2026, 12, 31, 7, 0),
    }


def test_receipts_survive_round_trip(tmp_path):
    path = tmp_path / 'receipts.json'
    assert save_receipts([_receipt()], path=path) is True
    loaded = load_receipts(path=path)
    assert len(loaded) == 1
    assert loaded[0]['merchant'] == 'Test'
    assert loaded[0]['date'] == datetime(2026, 12, 31)
    assert loaded[0]['exported'] is False


def test_load_missing_or_broken_file(tmp_path):
    assert load_receipts(path=tmp_path / 'chybi.json') == []
    broken = tmp_path / 'broken.json'
    broken.write_text('toto neni json', encoding='utf-8')
    assert load_receipts(path=broken) == []
