"""
Excel export utility for receipt data
Exports receipts to Excel file with metadata as comments
"""

import pandas as pd
from io import BytesIO
from datetime import date, datetime
import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.comments import Comment
from typing import List, Dict, Any, Optional
import os
import logging
from .cell_mapping import get_cell_range, find_next_empty_cell

# Configure logging
logger = logging.getLogger(__name__)

def validate_receipt(receipt: Dict[str, Any]) -> bool:
    """
    Validuje data účtenky před exportem.
    
    Args:
        receipt: Slovník s daty účtenky
        
    Returns:
        bool: True pokud jsou data validní, False jinak
    """
    required_fields = ['merchant', 'date', 'total', 'currency', 'payment_method', 'purpose']
    
    try:
        # Kontrola povinných polí
        for field in required_fields:
            if field not in receipt:
                logger.error(f"Chybí povinné pole: {field}")
                return False
                
        # Validace datových typů
        if not isinstance(receipt['merchant'], str):
            logger.error("Obchodník musí být text")
            return False
            
        # Streamlit st.date_input vrací datetime.date, parser datetime;
        # obojí je platné datum účtenky.
        if not isinstance(receipt['date'], date):
            logger.error("Datum musí být date nebo datetime objekt")
            return False
            
        if not isinstance(receipt['total'], (int, float)):
            logger.error("Celková částka musí být číslo")
            return False
            
        if receipt['total'] < 0:
            logger.error("Celková částka nemůže být záporná")
            return False
            
        if receipt['currency'] not in ['EUR', 'CZK']:
            logger.error("Neplatná měna")
            return False
            
        if receipt['payment_method'] not in ['Kartou', 'Hotovost', 'Neznámý']:
            logger.error("Neplatný způsob platby")
            return False

        if receipt['purpose'] not in ['Pohonné hmoty', 'Mýtné', 'Ubytování', 'Stravování', 'Ostatní']:
            logger.error("Neplatný účel")
            return False
            
        return True
        
    except Exception as e:
        logger.error(f"Chyba při validaci účtenky: {str(e)}")
        return False

def safe_path_join(*paths: str) -> str:
    """
    Bezpečné spojení cest k souborům.
    
    Args:
        *paths: Cesty k souborům
        
    Returns:
        Absolutní cesta k souboru
    """
    return os.path.abspath(os.path.join(*paths))

def export_to_excel(
    receipts: List[Dict[str, Any]],
    column_mapping: Dict[str, str],
    template_path: Optional[str] = None,
    existing_workbook: Optional[bytes] = None,
    written_receipts: Optional[List[Dict[str, Any]]] = None,
) -> BytesIO:
    """
    Exportuje účtenky do Excel souboru.

    Args:
        receipts: Seznam účtenek k exportu
        column_mapping: Mapování sloupců
        template_path: Volitelná cesta k šabloně
        existing_workbook: Bajty existujícího .xlsx (např. exportu
            z minula). Nové účtenky se přidají do volných buněk
            za ty, které už v souboru jsou.
        written_receipts: Volitelný seznam, do kterého se přidají
            jen účtenky skutečně zapsané do tabulky. Přeskočené
            (neplatné nebo bez volné buňky) v něm nejsou, aby je
            volající neoznačil jako exportované.

    Returns:
        BytesIO objekt s Excel souborem

    Raises:
        ValueError: Když není co exportovat. Dřív se vracel prázdný
            BytesIO, který UI vyhodnotilo jako úspěch a uživatel si
            stáhl prázdný soubor.
    """
    # Inicializace výstupního bufferu
    output = BytesIO()

    try:
        # Validace vstupních dat
        if not receipts:
            raise ValueError("Žádné účtenky k exportu")

        # Validace každé účtenky
        valid_receipts = [r for r in receipts if validate_receipt(r)]
        if not valid_receipts:
            raise ValueError(
                "Žádná z účtenek nemá platná data pro export "
                "(zkontrolujte datum, částku, měnu, platbu a účel)"
            )
            
        # Vytvoření nebo načtení workbooku
        if existing_workbook:
            try:
                workbook = openpyxl.load_workbook(BytesIO(existing_workbook))
            except Exception as e:
                logger.error(f"Chyba při načítání existujícího Excelu: {e}")
                raise ValueError(
                    "Vybraný soubor se nepodařilo otevřít jako Excel (.xlsx). "
                    "Vyberte prosím soubor z předchozího exportu."
                ) from e
        elif template_path and os.path.exists(template_path):
            try:
                workbook = openpyxl.load_workbook(template_path)
            except Exception as e:
                logger.error(f"Chyba při načítání šablony: {str(e)}")
                workbook = openpyxl.Workbook()
        else:
            workbook = openpyxl.Workbook()
            
        # Použití prvního listu nebo vytvoření nového
        if 'List1' in workbook.sheetnames:
            sheet = workbook['List1']
        else:
            sheet = workbook.active
            sheet.title = 'List1'
            
        # Nastavení hlaviček pro nový list
        if sheet['B11'].value is None:
            sheet['B11'] = 'EUR Karta'
            sheet['C11'] = 'EUR Hotově'
            sheet['D11'] = 'CZK Karta'
            sheet['E11'] = 'CZK Hotově'
            
            sheet['A12'] = 'Pohonné hmoty'
            sheet['A20'] = 'Mýtné'
            sheet['A27'] = 'Ubytování'
            sheet['A32'] = 'Ostatní'
            sheet['A40'] = 'Stravování'
            
        # Zpracování každé účtenky
        written = 0
        for receipt in valid_receipts:
            try:
                # Získání rozsahu buněk
                cell_range = get_cell_range(
                    receipt.get('purpose', 'Ostatní'),
                    receipt.get('currency', 'CZK'),
                    receipt.get('payment_method', 'Hotovost')
                )
                
                if not cell_range:
                    logger.warning(f"Nenalezen rozsah buněk pro účtenku: {receipt.get('merchant')}")
                    continue
                    
                # Hledání další prázdné buňky
                cell = find_next_empty_cell(sheet, cell_range)
                if not cell:
                    logger.warning(f"Žádná prázdná buňka v rozsahu pro účtenku: {receipt.get('merchant')}")
                    continue
                    
                # Zápis částky
                sheet[cell] = float(receipt['total'])
                
                # Přidání komentáře s detaily
                comment_text = (
                    f"Datum: {receipt['date'].strftime('%d.%m.%Y')}\n"
                    f"Obchodník: {receipt.get('merchant', '')}\n"
                    f"Číslo účtenky: {receipt.get('receipt_number', '')}"
                )
                comment = Comment(comment_text, "Detaily účtenky")
                sheet[cell].comment = comment
                written += 1
                if written_receipts is not None:
                    written_receipts.append(receipt)
                
            except Exception as e:
                logger.error(f"Chyba při zpracování účtenky: {str(e)}")
                continue
                
        if written == 0:
            raise ValueError(
                "Do tabulky se nepodařilo zapsat žádnou účtenku "
                "(rozsahy buněk pro zvolené účely jsou plné)"
            )

        # Uložení workbooku
        workbook.save(output)
        output.seek(0)
        return output
        
    except Exception as e:
        logger.error(f"Chyba při vytváření Excel souboru: {str(e)}")
        raise
