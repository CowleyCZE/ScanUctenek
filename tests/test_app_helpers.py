import pytest
from unittest.mock import patch, MagicMock

# Import the functions to be tested from app.py
from app import save_receipt, delete_receipt

@pytest.fixture
def mock_session_state():
    """
    A fixture that patches st.session_state with a MagicMock.
    MagicMock automatically creates attributes on first access,
    which is perfect for simulating st.session_state.
    """
    with patch('app.st.session_state', new_callable=MagicMock) as mock_state:
        # We need to ensure the 'receipts' attribute exists for the tests.
        # We can initialize it here. If a test needs a different initial
        # state, it can just re-assign it.
        mock_state.receipts = []
        yield mock_state

def test_save_receipt_appends_to_list(mock_session_state):
    """Test that save_receipt correctly appends a new receipt."""
    # The fixture initializes mock_session_state.receipts to []
    assert len(mock_session_state.receipts) == 0

    receipt_data = {'id': 1, 'merchant': 'Test'}

    # Call the function to save the receipt
    success = save_receipt(receipt_data)

    assert success is True
    assert len(mock_session_state.receipts) == 1
    assert mock_session_state.receipts[0] == receipt_data

def test_save_receipt_initializes_list_if_none(mock_session_state):
    """Test that save_receipt works even if 'receipts' is None."""
    # Simulate a state where 'receipts' has been set to None
    mock_session_state.receipts = None

    receipt_data = {'id': 1, 'merchant': 'Test'}
    success = save_receipt(receipt_data)

    assert success is True
    assert len(mock_session_state.receipts) == 1

def test_delete_receipt_removes_from_list(mock_session_state):
    """Test that delete_receipt correctly removes a receipt by index."""
    # Setup initial state for this specific test
    mock_session_state.receipts = [{'id': 1}, {'id': 2}, {'id': 3}]

    assert len(mock_session_state.receipts) == 3

    # Delete the item at index 1
    success = delete_receipt(1)

    assert success is True
    assert len(mock_session_state.receipts) == 2
    # Check that the correct item was removed
    assert mock_session_state.receipts[0] == {'id': 1}
    assert mock_session_state.receipts[1] == {'id': 3}

def test_delete_receipt_invalid_index(mock_session_state):
    """Test that delete_receipt handles an out-of-bounds index gracefully."""
    # Setup initial state
    mock_session_state.receipts = [{'id': 1}]

    # Attempt to delete with an invalid index
    success_too_high = delete_receipt(99)
    success_negative = delete_receipt(-1)

    assert success_too_high is False
    assert success_negative is False
    # The list should not have changed
    assert len(mock_session_state.receipts) == 1


def test_purpose_to_category():
    from app import purpose_to_category

    assert purpose_to_category('Pohonné hmoty') == 'fuel'
    assert purpose_to_category('Mýtné') == 'toll'
    assert purpose_to_category('Ubytování') == 'accommodation'
    assert purpose_to_category('Stravování') == 'food'
    assert purpose_to_category('Ostatní') == 'other'
    assert purpose_to_category('neznámý účel') == 'other'


def test_filtered_receipts_keep_original_index(mock_session_state):
    """Mazání z Historie musí trefit původní index, ne filtrovaný."""
    from app import get_filtered_receipts_with_index

    mock_session_state.receipts = [
        {'merchant': 'A', 'category': 'fuel'},
        {'merchant': 'B', 'category': 'food'},
        {'merchant': 'C', 'category': 'fuel'},
    ]
    filtered = get_filtered_receipts_with_index('fuel')
    assert [(index, r['merchant']) for index, r in filtered] == [(0, 'A'), (2, 'C')]


def test_receipts_to_export_skips_exported():
    from app import receipts_to_export

    receipts = [
        {'merchant': 'A', 'exported': True},
        {'merchant': 'B', 'exported': False},
        {'merchant': 'C'},
    ]
    assert [r['merchant'] for r in receipts_to_export(receipts)] == ['B', 'C']
    assert len(receipts_to_export(receipts, include_exported=True)) == 3


def test_saved_receipt_rows_show_amount_and_category():
    from datetime import datetime

    from app import saved_receipt_rows

    rows = saved_receipt_rows(
        [
            {
                'merchant': 'Test',
                'date': datetime(2026, 12, 31),
                'total': 74.9,
                'currency': 'CZK',
                'category': 'fuel',
                'purpose': 'Pohonné hmoty',
                'exported': False,
            }
        ],
        {'fuel': 'Pohonné hmoty'},
    )
    assert rows[0]['Částka'] == 74.9
    assert rows[0]['Kategorie'] == 'Pohonné hmoty'
    assert rows[0]['Datum'] == '31.12.2026'
    assert rows[0]['Export'] == 'k exportu'


def test_find_duplicate_receipt():
    from datetime import datetime

    from app import find_duplicate_receipt

    saved = [{
        'merchant': 'Test Obchod', 'date': datetime(2026, 12, 31),
        'total': 74.9, 'currency': 'CZK',
    }]
    assert find_duplicate_receipt(
        saved, 'test obchod', datetime(2026, 12, 31), 74.9, 'CZK'
    ) is saved[0]
    assert find_duplicate_receipt(
        saved, 'Test Obchod', datetime(2026, 12, 31), 75.0, 'CZK'
    ) is None
    assert find_duplicate_receipt(saved, 'Test Obchod', None, 0.0, 'CZK') is None


def test_receipt_totals_and_csv():
    from datetime import datetime

    from app import receipt_totals, receipts_to_csv

    receipts = [
        {'merchant': 'A', 'date': datetime(2026, 12, 31), 'total': 74.9,
         'currency': 'CZK', 'category': 'fuel', 'purpose': 'Pohonné hmoty',
         'payment_method': 'Kartou', 'exported': True},
        {'merchant': 'B', 'date': datetime(2026, 12, 30), 'total': 10.0,
         'currency': 'EUR', 'category': 'food', 'purpose': 'Stravování',
         'payment_method': 'Hotovost', 'exported': False},
    ]
    assert receipt_totals(receipts) == {'CZK': 74.9, 'EUR': 10.0}
    csv_text = receipts_to_csv(receipts, {'fuel': 'Pohonné hmoty'}).decode('utf-8-sig')
    assert '74,90' in csv_text
    assert 'Pohonné hmoty' in csv_text
