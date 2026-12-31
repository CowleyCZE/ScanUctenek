"""
Hlavní modul aplikace SkenÚčtenek
Tento modul obsahuje hlavní logiku Streamlit aplikace pro skenování a zpracování účtenek
"""

import streamlit as st

from datetime import datetime, time as datetime_time
from PIL import Image
import cv2
import numpy as np
import hashlib
import os
import shutil
from typing import Dict, List, Any, Optional, Tuple, Union
from utils.exceptions import OcrError
from utils.ocr_utils import perform_ocr, preprocess_image
from utils.ocr_utils import auto_ocr_optimize
from utils.ocr_space import fallback_enabled as ocr_space_fallback_enabled
from utils.ocr_space import is_configured as ocr_space_is_configured
from utils.receipt_parser import extract_receipt_info, detect_language
from utils.excel_export import export_to_excel
from utils.receipt_store import load_receipts, save_receipts as persist_receipts
from localization.translations import get_text
from utils.word_lists import (
    add_field,
    remove_field,
    load_user_categories,
)
import io

# Konfigurace logování
import logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

from config import APP_CONFIG


def initialize_session_state() -> None:
    """
    Inicializuje proměnné session state.
    """
    if 'ocr_provider' not in st.session_state:
        st.session_state.ocr_provider = os.environ.get('OCR_PROVIDER', 'tesseract')
    if 'ocr_space_fallback' not in st.session_state:
        st.session_state.ocr_space_fallback = ocr_space_fallback_enabled()
    if 'selected_category' not in st.session_state:
        st.session_state.selected_category = 'all'
    if 'receipts' not in st.session_state:
        # Uložené účtenky přežijí restart aplikace (lokální JSON,
        # jen vytažená data, ne obrázky).
        st.session_state.receipts = load_receipts()
    if 'current_receipt' not in st.session_state:
        st.session_state.current_receipt = None
    if 'excel_file' not in st.session_state:
        st.session_state.excel_file = None
    if 'receipt_categories' not in st.session_state:
        # Načtení výchozích a uživatelských kategorií
        user_categories = load_user_categories()
        default_categories = {
            'fuel': get_text('category_fuel', 'cs'),
            'toll': get_text('category_toll', 'cs'),
            'accommodation': get_text('category_accommodation', 'cs'),
            'food': get_text('category_food', 'cs'),
            'other': get_text('category_other', 'cs')
        }
        # Sloučení kategorií
        st.session_state.receipt_categories = {**default_categories, **user_categories}

    if 'selected_category' not in st.session_state:
        st.session_state.selected_category = 'fuel'
    if 'available_tags' not in st.session_state:
        st.session_state.available_tags = []
    if 'currencies' not in st.session_state:
        st.session_state.currencies = APP_CONFIG['supported_currencies']
    if 'camera_enabled' not in st.session_state:
        st.session_state.camera_enabled = False
    if 'image_source' not in st.session_state:
        st.session_state.image_source = 'upload'
    if 'preview_image' not in st.session_state:
        st.session_state.preview_image = None
    if 'tesseract_cmd' not in st.session_state:
        st.session_state.tesseract_cmd = os.environ.get('TESSERACT_CMD') or shutil.which('tesseract') or ''
    # Nové proměnné pro multi-image workflow
    if 'uploaded_images' not in st.session_state:
        st.session_state.uploaded_images = []  # Seznam nahraných obrázků (bytes)
    if 'image_rotations' not in st.session_state:
        st.session_state.image_rotations = {}  # Rotace pro každý index {index: stupně}
    if 'current_image_index' not in st.session_state:
        st.session_state.current_image_index = 0  # Aktuálně zobrazený obrázek
    if 'analysis_results' not in st.session_state:
        st.session_state.analysis_results = {}  # Výsledky analýzy {index: {'text': ..., 'info': ...}}

def get_svg_content() -> str:
    """
    Získá obsah SVG loga.
    
    Returns:
        str: HTML obsah s logem
    """
    try:
        with open("assets/logo.svg", "r", encoding='utf-8') as f:
            svg_content = f.read()
            return f'<div class="logo-container">{svg_content}</div>'
    except Exception as e:
        logger.error(f"Chyba při načítání SVG: {str(e)}")
        return '<div style="color:#2196F3;font-weight:bold;font-size:24px;margin:10px;">SkenÚčtenek</div>'

def process_receipt_image(image: Image.Image) -> Tuple[str, Dict[str, Any]]:
    """
    Zpracuje obrázek účtenky pomocí OCR.
    
    Args:
        image: Obrázek účtenky (PIL Image)
        
    Returns:
        Tuple[str, Dict[str, Any]]: Extrahovaný text a strukturovaná data
    """
    try:
        # Kontrola, zda je obrázek validní PIL Image
        if not isinstance(image, Image.Image):
            raise OcrError("Vstupní obrázek není platný.")
            
        # Kontrola, zda má obrázek platné rozměry
        if image.size[0] == 0 or image.size[1] == 0:
            raise OcrError("Neplatný obrázek - nulová velikost.")
            
        # Převod na numpy array pro předzpracování
        image_np = np.array(image)
        
        # Převod RGB na BGR pokud je potřeba
        if len(image_np.shape) == 3 and image_np.shape[2] == 3:
            image_np = cv2.cvtColor(image_np, cv2.COLOR_RGB2BGR)  # pylint: disable=no-member
            
        # Předzpracování obrázku
        os.environ['OCR_PROFILE'] = os.environ.get('OCR_PROFILE', 'default')
        processed_image = preprocess_image(image_np)
        
        if processed_image is None:
            raise OcrError("Předzpracování obrázku selhalo.")
            
        # Provedení OCR s nastaveným/override jazykem
        override = os.environ.get('OCR_LANG_OVERRIDE', 'auto')
        lang_map = {'cs': 'ces', 'fr': 'fra', 'de': 'deu'}
        initial_lang = lang_map.get(override, 'ces')
        if initial_lang == 'fra':
            os.environ['OCR_PROFILE'] = 'dotmatrix'
        # Poskytovatel z Nastavení; výchozí lokální Tesseract. OCR.space
        # dostane původní obrázek, Tesseract předzpracovaný.
        try:
            ocr_provider = st.session_state.get('ocr_provider', 'tesseract')
            cloud_fallback = bool(st.session_state.get('ocr_space_fallback', False))
        except Exception:
            ocr_provider = 'tesseract'
            cloud_fallback = False
        extracted_text, structured_data = perform_ocr(
            processed_image,
            initial_lang,
            ocr_provider=ocr_provider,
            original_image=image,
            cloud_fallback=cloud_fallback,
        )

        # Detekce jazyka z extrahovaného textu
        detected_language = detect_language(extracted_text)
        lang_code = APP_CONFIG['ocr_language_codes'].get(detected_language, 'ces')
        # Nastavení profilu pro francouzské účtenky (jehličkový/termo tisk)
        if lang_code == 'fra':
            os.environ['OCR_PROFILE'] = 'dotmatrix'

        # Pokud je override auto a byl detekován jiný jazyk, provedeme OCR
        # znovu. Cloudový výsledek nepřepisujeme ani neplatíme dvakrát.
        used_provider = (structured_data.get('metadata') or {}).get('provider')
        if override == 'auto' and lang_code != initial_lang and used_provider != 'ocr.space':
            extracted_text, structured_data = perform_ocr(
                processed_image,
                lang_code,
                ocr_provider=ocr_provider,
                original_image=image,
                cloud_fallback=cloud_fallback,
            )
        
        return extracted_text, structured_data
        
    except OcrError as e:
        logger.error(f"Chyba při zpracování obrázku: {str(e)}")
        raise
    except Exception as e:
        logger.error(f"Neočekávaná chyba při zpracování obrázku: {str(e)}")
        raise OcrError("Došlo k neočekávané chybě při zpracování obrázku.")

def save_receipt(receipt_data: Dict[str, Any]) -> bool:
    """
    Uloží účtenku do session state.
    
    Args:
        receipt_data: Data účtenky k uložení
        
    Returns:
        bool: Úspěch nebo neúspěch operace
    """
    try:
        if not hasattr(st.session_state, 'receipts') or st.session_state.receipts is None:
            st.session_state.receipts = []
            
        st.session_state.receipts.append(receipt_data)
        persist_receipts(st.session_state.receipts)
        return True
        
    except Exception as e:
        logger.error(f"Chyba při ukládání účtenky: {str(e)}")
        return False

def delete_receipt(index: int) -> bool:
    """
    Smaže účtenku z session state.
    
    Args:
        index: Index účtenky k smazání
        
    Returns:
        bool: Úspěch nebo neúspěch operace
    """
    try:
        if 0 <= index < len(st.session_state.receipts):
            st.session_state.receipts.pop(index)
            persist_receipts(st.session_state.receipts)
            return True
        return False
        
    except Exception as e:
        logger.error(f"Chyba při mazání účtenky: {str(e)}")
        return False

def process_scan_tab(tab: "st.delta_generator.DeltaGenerator") -> None:
    """
    Zpracuje záložku pro skenování účtenek.
    
    Args:
        tab: Streamlit tab element
    """
    with tab:
        st.subheader("Skenování účtenky")
        st.caption("1. Nahrajte nebo vyfoťte účtenku  ·  2. Analyzujte  ·  3. Zkontrolujte údaje a uložte")

        flash_message = st.session_state.pop('flash_message', None)
        if flash_message:
            st.success(flash_message)

        col1, col2 = st.columns([2, 3], gap="large")

        with col1:
            # Výběr zdroje obrázku
            image_source = st.radio(
                "Zdroj obrázku",
                ['upload', 'camera'],
                format_func=lambda x: '📁 Nahrát soubor' if x == 'upload' else '📷 Kamera',
                horizontal=True,
                key='image_source_radio'
            )
            
            if image_source == 'camera':
                if not st.session_state.camera_enabled:
                    if st.button("Zapnout kameru"):
                        st.session_state.camera_enabled = True
                        st.rerun()
                else:
                    camera_image = st.camera_input("Pořídit snímek")
                    if camera_image is not None:
                        image_bytes = camera_image.read()
                        # camera_input vrací stejný snímek i po rerunu;
                        # bez kontroly hashe by se přidával pořád dokola.
                        digest = hashlib.sha256(image_bytes).hexdigest()
                        known = st.session_state.setdefault('camera_digests', set())
                        if digest not in known:
                            known.add(digest)
                            st.session_state.uploaded_images.append(image_bytes)
                            st.session_state.current_image_index = len(st.session_state.uploaded_images) - 1
                            st.rerun()
                    if st.button("Vypnout kameru"):
                        st.session_state.camera_enabled = False
                        st.rerun()
            else:
                uploaded_files = st.file_uploader(
                    "Nahrát obrázky",
                    type=['png', 'jpg', 'jpeg'],
                    accept_multiple_files=True,
                    key='file_uploader'
                )
                
                # Zpracování nahraných souborů
                if uploaded_files:
                    new_images = []
                    for f in uploaded_files:
                        img_bytes = f.read()
                        # Kontrola, zda obrázek již není nahrán (porovnání velikosti)
                        if img_bytes not in st.session_state.uploaded_images:
                            new_images.append(img_bytes)
                    
                    if new_images:
                        st.session_state.uploaded_images.extend(new_images)
                        st.session_state.current_image_index = len(st.session_state.uploaded_images) - len(new_images)
                        st.rerun()

            # Zobrazení náhledu a ovládání, pokud jsou nahrané obrázky
            if st.session_state.uploaded_images:
                total_images = len(st.session_state.uploaded_images)
                current_idx = st.session_state.current_image_index
                
                # Zajištění platného indexu
                if current_idx >= total_images:
                    current_idx = total_images - 1
                    st.session_state.current_image_index = current_idx
                if current_idx < 0:
                    current_idx = 0
                    st.session_state.current_image_index = current_idx
                
                st.markdown(f"**Účtenka {current_idx + 1} z {total_images}**")
                
                # Navigace mezi obrázky
                nav_col1, nav_col2, nav_col3 = st.columns([1, 1, 1])
                with nav_col1:
                    if st.button("◀ Předchozí", disabled=(current_idx == 0)):
                        st.session_state.current_image_index -= 1
                        st.rerun()
                with nav_col3:
                    if st.button("Další ▶", disabled=(current_idx >= total_images - 1)):
                        st.session_state.current_image_index += 1
                        st.rerun()
                
                # Rotace obrázku
                rot_col1, rot_col2 = st.columns([1, 1])
                with rot_col1:
                    if st.button("↻ Otočit o 90°"):
                        current_rotation = st.session_state.image_rotations.get(current_idx, 0)
                        st.session_state.image_rotations[current_idx] = (current_rotation + 90) % 360
                        # Smazat výsledky analýzy při rotaci
                        if current_idx in st.session_state.analysis_results:
                            del st.session_state.analysis_results[current_idx]
                        st.rerun()
                with rot_col2:
                    if st.button("🗑 Odebrat účtenku"):
                        st.session_state.uploaded_images.pop(current_idx)
                        # Aktualizovat rotace a výsledky
                        new_rotations = {}
                        new_results = {}
                        for idx in list(st.session_state.image_rotations.keys()):
                            if idx < current_idx:
                                new_rotations[idx] = st.session_state.image_rotations[idx]
                            elif idx > current_idx:
                                new_rotations[idx - 1] = st.session_state.image_rotations[idx]
                        for idx in list(st.session_state.analysis_results.keys()):
                            if idx < current_idx:
                                new_results[idx] = st.session_state.analysis_results[idx]
                            elif idx > current_idx:
                                new_results[idx - 1] = st.session_state.analysis_results[idx]
                        st.session_state.image_rotations = new_rotations
                        st.session_state.analysis_results = new_results
                        if st.session_state.current_image_index >= len(st.session_state.uploaded_images):
                            st.session_state.current_image_index = max(0, len(st.session_state.uploaded_images) - 1)
                        st.rerun()
                
                # Načtení a zobrazení aktuálního obrázku s rotací
                image_bytes = st.session_state.uploaded_images[current_idx]
                preview = Image.open(io.BytesIO(image_bytes))
                rotation = st.session_state.image_rotations.get(current_idx, 0)
                if rotation != 0:
                    preview = preview.rotate(-rotation, expand=True)  # Záporná hodnota pro clockwise
                st.image(preview, caption=f"Náhled účtenky {current_idx + 1}", use_container_width=True)

        with col2:
            # Tlačítko pro spuštění analýzy
            if st.session_state.uploaded_images:
                current_idx = st.session_state.current_image_index
                
                # Kontrola, zda již existuje výsledek analýzy
                if current_idx in st.session_state.analysis_results:
                    analysis = st.session_state.analysis_results[current_idx]
                    extracted_text = analysis['text']
                    receipt_info = analysis['info']
                    saved_ocr_metadata = analysis.get('ocr_metadata') or {}
                else:
                    extracted_text = None
                    receipt_info = None
                    saved_ocr_metadata = {}
                
                # Tlačítko pro analýzu
                unanalyzed = [
                    idx for idx in range(len(st.session_state.uploaded_images))
                    if idx not in st.session_state.analysis_results
                ]
                if len(unanalyzed) > 1 and st.button(
                    f"🔍 Analyzovat všechny zbývající účtenky ({len(unanalyzed)})",
                    use_container_width=True,
                ):
                    progress = st.progress(0.0)
                    failures = 0
                    for position, idx in enumerate(unanalyzed):
                        try:
                            batch_image = Image.open(
                                io.BytesIO(st.session_state.uploaded_images[idx])
                            )
                            batch_rotation = st.session_state.image_rotations.get(idx, 0)
                            if batch_rotation:
                                batch_image = batch_image.rotate(-batch_rotation, expand=True)
                            batch_text, batch_data = process_receipt_image(batch_image)
                            if batch_text:
                                st.session_state.analysis_results[idx] = {
                                    'text': batch_text,
                                    'info': extract_receipt_info(batch_text),
                                    'ocr_metadata': batch_data.get('metadata') or {},
                                }
                            else:
                                failures += 1
                        except Exception:
                            failures += 1
                        progress.progress((position + 1) / len(unanalyzed))
                    st.session_state.flash_message = (
                        f"Hromadná analýza hotová: "
                        f"{len(unanalyzed) - failures} z {len(unanalyzed)} účtenek rozpoznáno"
                        + (f", {failures} se nepodařilo." if failures else ".")
                    )
                    st.rerun()

                if st.button("🔍 Analyzovat vybranou účtenku", type="primary", use_container_width=True):
                    with st.spinner('Zpracovávám obrázek...'):
                        # Načtení obrázku s rotací
                        image_bytes = st.session_state.uploaded_images[current_idx]
                        image = Image.open(io.BytesIO(image_bytes))
                        rotation = st.session_state.image_rotations.get(current_idx, 0)
                        if rotation != 0:
                            image = image.rotate(-rotation, expand=True)
                        
                        # OCR parametry
                        if 'ocr_params' in st.session_state:
                            used = st.session_state.ocr_params
                            os.environ['OCR_PSM'] = str(used.get('psm', os.environ.get('OCR_PSM','6')))
                            os.environ['OCR_SCALE'] = str(used.get('scale', os.environ.get('OCR_SCALE','1.0')))
                            lang_map_rev = {'ces': 'cs', 'fra': 'fr', 'deu': 'de'}
                            os.environ['OCR_LANG_OVERRIDE'] = lang_map_rev.get(used.get('lang','ces'), os.environ.get('OCR_LANG_OVERRIDE','auto'))
                        
                        try:
                            extracted_text, ocr_data = process_receipt_image(image)
                        except OcrError as exc:
                            st.error(str(exc))
                            return
                        ocr_metadata = ocr_data.get('metadata') or {}

                        # Auto OCR optimalizace (jen lokální; cloudový
                        # výsledek nepřepisujeme horším lokálním pokusem)
                        auto_enabled = os.environ.get('OCR_MULTIPASS', '0') in ['1', 'true', 'yes']
                        if auto_enabled and ocr_metadata.get('provider') != 'ocr.space':
                            override = os.environ.get('OCR_LANG_OVERRIDE', 'auto')
                            lang_map = {'cs': 'ces', 'fr': 'fra', 'de': 'deu'}
                            init_lang = lang_map.get(override, 'ces')
                            try:
                                det_lang = detect_language(extracted_text)
                                init_lang = lang_map.get(det_lang, init_lang)
                            except Exception:
                                pass
                            if init_lang == 'fra':
                                os.environ['OCR_PROFILE'] = 'dotmatrix'
                            optimized_text, used = auto_ocr_optimize(preprocess_image(np.array(image)), init_lang)
                            if optimized_text.strip():
                                extracted_text = optimized_text
                                os.environ['OCR_PSM'] = str(used['psm'])
                                os.environ['OCR_SCALE'] = str(used['scale'])
                                st.session_state.ocr_params = used
                        
                        if extracted_text:
                            receipt_info = extract_receipt_info(extracted_text)
                            # Uložit výsledky analýzy
                            st.session_state.analysis_results[current_idx] = {
                                'text': extracted_text,
                                'info': receipt_info,
                                'ocr_metadata': ocr_metadata
                            }
                            st.rerun()
                        else:
                            fallback_error = ocr_metadata.get('fallback_error')
                            if fallback_error:
                                st.warning(f"Nepodařilo se extrahovat žádný text. Záloha OCR.space: {fallback_error}")
                            else:
                                st.warning("Nepodařilo se extrahovat žádný text. Zkuste účtenku otočit nebo použít jiný obrázek.")
                
                # Zobrazení výsledků analýzy
                if extracted_text and receipt_info:
                    st.subheader("Extrahované informace")
                    with st.expander("Zobrazení OCR textu"):
                        st.text(extracted_text)
                        used_lang = os.environ.get('OCR_LANG_OVERRIDE','auto')
                        if 'ocr_params' in st.session_state:
                            rev = {'ces':'cs','fra':'fr','deu':'de'}
                            used_lang = rev.get(st.session_state.ocr_params.get('lang', used_lang), used_lang)
                        provider = saved_ocr_metadata.get('provider', 'tesseract')
                        st.caption(f"Použité OCR: {provider}, PSM={os.environ.get('OCR_PSM','')}, scale={os.environ.get('OCR_SCALE','')}, lang={used_lang}")
                    
                    payment_options = ['Kartou', 'Hotovost', 'Neznámý']
                    purpose_options = ['Pohonné hmoty', 'Mýtné', 'Ubytování', 'Stravování', 'Ostatní']
                    detected_payment = receipt_info.get('payment_method') or 'Kartou'
                    detected_purpose = receipt_info.get('purpose') or 'Ostatní'
                    duplicate = find_duplicate_receipt(
                        st.session_state.receipts,
                        receipt_info.get('merchant', ''),
                        receipt_info.get('date'),
                        float(receipt_info.get('total', 0.0) or 0.0),
                        receipt_info.get('currency', APP_CONFIG['default_currency']),
                    )
                    if duplicate is not None:
                        st.warning(
                            "Podobná účtenka už je uložená "
                            f"({duplicate.get('merchant', '')}, "
                            f"{float(duplicate.get('total', 0.0) or 0.0):.2f} "
                            f"{duplicate.get('currency', '')}). "
                            "Zkontrolujte, zda ji neukládáte podruhé."
                        )

                    with st.form(f"receipt_form_{current_idx}"):
                        merchant = st.text_input("Obchodník", value=receipt_info.get('merchant', ''))
                        form_col1, form_col2 = st.columns(2)
                        with form_col1:
                            date = st.date_input("Datum", value=receipt_info.get('date', datetime.now()))
                            currency = st.selectbox("Měna", options=APP_CONFIG['supported_currencies'],
                                                    index=APP_CONFIG['supported_currencies'].index(receipt_info.get('currency', APP_CONFIG['default_currency'])))
                            payment_method = st.selectbox(
                                "Způsob platby", options=payment_options,
                                index=payment_options.index(detected_payment) if detected_payment in payment_options else 0,
                            )
                        with form_col2:
                            total = st.number_input(
                                "Celková částka", min_value=0.0, step=0.01, format="%.2f",
                                value=float(receipt_info.get('total', 0.0) or 0.0),
                            )
                            purpose = st.selectbox(
                                "Účel / kategorie", options=purpose_options,
                                index=purpose_options.index(detected_purpose) if detected_purpose in purpose_options else len(purpose_options) - 1,
                            )
                            receipt_number = st.text_input(
                                "Číslo účtenky (nepovinné)",
                                value=receipt_info.get('receipt_number', '') or '',
                            )
                        save_anyway = True
                        if duplicate is not None:
                            save_anyway = st.checkbox(
                                "Uložit i tak, není to duplicita", value=False
                            )

                        if st.form_submit_button("💾 Uložit účtenku", type="primary", use_container_width=True):
                            if total <= 0:
                                st.error("Celková částka musí být větší než 0. Doplňte ji prosím ručně.")
                            elif duplicate is not None and not save_anyway:
                                st.error("Účtenka vypadá jako duplicita. Zaškrtněte prosím potvrzení, nebo ji neukládejte.")
                            else:
                                # st.date_input vrací datetime.date; ukládáme
                                # datetime, ať datum sedí i exportu do Excelu.
                                receipt_date = (
                                    date
                                    if isinstance(date, datetime)
                                    else datetime.combine(date, datetime_time.min)
                                )
                                category = purpose_to_category(purpose)
                                receipt_data = {
                                    'merchant': merchant, 'date': receipt_date, 'total': total, 'currency': currency,
                                    'category': category, 'payment_method': payment_method,
                                    'purpose': purpose, 'timestamp': datetime.now(),
                                    'receipt_number': receipt_number,
                                    'specific_data': receipt_info.get('specific_data') or {},
                                    'exported': False,
                                }
                                if save_receipt(receipt_data):
                                    # Hláška musí přežít rerun, jinak účtenka
                                    # zdánlivě zmizí bez potvrzení uložení.
                                    st.session_state.flash_message = (
                                        f"Účtenka byla uložena do kategorie "
                                        f"{st.session_state.receipt_categories.get(category, category)}. "
                                        f"Najdete ji v seznamu níže, v Historii a v Exportu "
                                        f"(celkem uloženo: {len(st.session_state.receipts)})."
                                    )
                                    st.session_state.selected_category = category
                                    # Starý export už neodpovídá uloženým datům.
                                    st.session_state.excel_file = None
                                    # Smazat pouze výsledek analýzy, ne obrázek
                                    if current_idx in st.session_state.analysis_results:
                                        del st.session_state.analysis_results[current_idx]
                                    # Přejít na další obrázek, pokud existuje
                                    if current_idx < len(st.session_state.uploaded_images) - 1:
                                        st.session_state.current_image_index += 1
                                    st.rerun()
                                else:
                                    st.error("Chyba při ukládání účtenky.")
                elif current_idx not in st.session_state.analysis_results:
                    st.info("Klikněte na tlačítko 'Analyzovat vybranou účtenku' pro spuštění OCR analýzy.")

        st.divider()
        render_saved_receipts_list()

PURPOSE_TO_CATEGORY = {
    'Pohonné hmoty': 'fuel',
    'Mýtné': 'toll',
    'Ubytování': 'accommodation',
    'Stravování': 'food',
    'Ostatní': 'other',
}


def purpose_to_category(purpose: str) -> str:
    """Kategorie účtenky podle účelu zvoleného ve formuláři.

    Dřív se ukládala kategorie vybraná v postranním panelu, takže
    účtenka mohla skončit v jiné kategorii, než odpovídá jejímu účelu,
    a v Historii/Exportu pak nebyla vidět.
    """
    return PURPOSE_TO_CATEGORY.get(purpose, 'other')


def get_filtered_receipts_with_index(
    category: str,
) -> List[Tuple[int, Dict[str, Any]]]:
    """Účtenky kategorie včetně původního indexu v session seznamu."""
    if not st.session_state.receipts:
        return []
    return [
        (index, receipt)
        for index, receipt in enumerate(st.session_state.receipts)
        if receipt.get('category') == category
    ]


def get_filtered_receipts(category: str) -> List[Dict[str, Any]]:
    """
    Filtruje účtenky podle kategorie.

    Args:
        category: Kategorie pro filtrování

    Returns:
        Seznam filtrovaných účtenek
    """
    return [receipt for _index, receipt in get_filtered_receipts_with_index(category)]


def receipts_to_export(
    receipts: List[Dict[str, Any]], include_exported: bool = False
) -> List[Dict[str, Any]]:
    """Účtenky, které se mají vložit do Excelu.

    Už exportované se znovu nevkládají, jinak by se při přidávání
    do souboru z minula zdvojily.
    """
    if include_exported:
        return list(receipts)
    return [r for r in receipts if not r.get('exported')]


def saved_receipt_rows(
    receipts: List[Dict[str, Any]], category_labels: Dict[str, str]
) -> List[Dict[str, Any]]:
    """Řádky seznamu uložených účtenek pro zobrazení v UI."""
    rows = []
    for receipt in receipts:
        receipt_date = receipt.get('date')
        rows.append(
            {
                'Obchodník': receipt.get('merchant', ''),
                'Datum': (
                    receipt_date.strftime('%d.%m.%Y')
                    if hasattr(receipt_date, 'strftime')
                    else str(receipt_date or '')
                ),
                'Částka': float(receipt.get('total', 0.0) or 0.0),
                'Měna': receipt.get('currency', ''),
                'Kategorie': category_labels.get(
                    receipt.get('category'), receipt.get('purpose', '')
                ),
                'Účel': receipt.get('purpose', ''),
                'Export': 'exportováno' if receipt.get('exported') else 'k exportu',
            }
        )
    return rows


def render_saved_receipts_list() -> None:
    """Seznam uložených účtenek (částka a kategorie) pro Sken i Export."""
    receipts = st.session_state.receipts or []
    st.subheader(f"Uložené účtenky ({len(receipts)})")
    if not receipts:
        st.info("Zatím žádné uložené účtenky. Rozpoznanou účtenku uložte tlačítkem „Uložit účtenku“.")
        return
    totals = receipt_totals(receipts)
    pending = len(receipts_to_export(receipts))
    metric_cols = st.columns(2 + max(len(totals), 1))
    metric_cols[0].metric("Uloženo účtenek", len(receipts))
    metric_cols[1].metric("K exportu", pending)
    for offset, (currency, amount) in enumerate(sorted(totals.items())):
        metric_cols[2 + offset].metric(
            f"Součet {currency}", f"{amount:,.2f} {currency}".replace(',', ' ')
        )
    st.dataframe(
        saved_receipt_rows(receipts, st.session_state.receipt_categories),
        use_container_width=True,
        hide_index=True,
    )


def find_duplicate_receipt(
    receipts: List[Dict[str, Any]],
    merchant: str,
    receipt_date: Any,
    total: float,
    currency: str,
) -> Optional[Dict[str, Any]]:
    """Už uložená účtenka se stejným obchodníkem, datem a částkou."""
    if not total:
        return None
    target_day = receipt_date.date() if isinstance(receipt_date, datetime) else receipt_date
    for receipt in receipts or []:
        existing_date = receipt.get('date')
        existing_day = (
            existing_date.date() if isinstance(existing_date, datetime) else existing_date
        )
        if (
            (receipt.get('merchant') or '').strip().lower()
            == (merchant or '').strip().lower()
            and existing_day == target_day
            and abs(float(receipt.get('total', 0.0) or 0.0) - float(total)) < 0.005
            and receipt.get('currency') == currency
        ):
            return receipt
    return None


def receipt_totals(receipts: List[Dict[str, Any]]) -> Dict[str, float]:
    """Součty uložených účtenek podle měny."""
    totals: Dict[str, float] = {}
    for receipt in receipts or []:
        currency = receipt.get('currency') or ''
        totals[currency] = totals.get(currency, 0.0) + float(
            receipt.get('total', 0.0) or 0.0
        )
    return totals


def receipts_to_csv(
    receipts: List[Dict[str, Any]], category_labels: Dict[str, str]
) -> bytes:
    """Uložené účtenky jako CSV (středník, desetinná čárka pro Excel)."""
    import csv

    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=';')
    writer.writerow(
        ['Datum', 'Obchodník', 'Částka', 'Měna', 'Kategorie', 'Účel',
         'Způsob platby', 'Číslo účtenky', 'Exportováno']
    )
    for receipt in receipts or []:
        receipt_date = receipt.get('date')
        writer.writerow(
            [
                receipt_date.strftime('%d.%m.%Y')
                if hasattr(receipt_date, 'strftime')
                else str(receipt_date or ''),
                receipt.get('merchant', ''),
                f"{float(receipt.get('total', 0.0) or 0.0):.2f}".replace('.', ','),
                receipt.get('currency', ''),
                category_labels.get(receipt.get('category'), receipt.get('purpose', '')),
                receipt.get('purpose', ''),
                receipt.get('payment_method', ''),
                receipt.get('receipt_number', ''),
                'ano' if receipt.get('exported') else 'ne',
            ]
        )
    return buffer.getvalue().encode('utf-8-sig')


def process_history_tab(tab: "st.delta_generator.DeltaGenerator") -> None:
    """
    Zpracuje záložku s historií účtenek.
    
    Args:
        tab: Streamlit tab element
    """
    with tab:
        st.subheader("Historie účtenek")
        
        search = st.text_input(
            "Hledat v účtenkách (obchodník, účel, číslo účtenky)",
            key='history_search',
        ).strip().lower()
        if st.session_state.selected_category == 'all':
            filtered_receipts = list(enumerate(st.session_state.receipts or []))
        else:
            filtered_receipts = get_filtered_receipts_with_index(
                st.session_state.selected_category
            )
        if search:
            filtered_receipts = [
                (i, r) for i, r in filtered_receipts
                if search in ' '.join(
                    str(r.get(field, ''))
                    for field in ('merchant', 'purpose', 'receipt_number')
                ).lower()
            ]

        if not filtered_receipts:
            st.info("Žádné účtenky neodpovídají zvolené kategorii a hledání.")
            return

        # Zobrazení účtenek; i je původní index v celém seznamu,
        # jinak by smazání trefilo jinou účtenku.
        for i, receipt in filtered_receipts:
            with st.expander(
                f"{receipt.get('merchant', 'Neznámý obchod')} - "
                f"{receipt.get('date', 'Neznámé datum')}"
            ):
                col1, col2, col3 = st.columns([2, 1, 1])
                
                with col1:
                    st.write(f"**Obchodník:** {receipt.get('merchant', '')}")
                    st.write(f"**Datum:** {receipt.get('date', '')}")
                    st.write(f"**Způsob platby:** {receipt.get('payment_method', '')}")
                    st.write(f"**Účel:** {receipt.get('purpose', '')}")
                    
                with col2:
                    st.write(
                        f"**Celková částka:** "
                        f"{receipt.get('total', 0.0)} {receipt.get('currency', '')}"
                    )
                    
                with col3:
                    if st.button("Smazat", key=f"delete_{i}"):
                        st.session_state.receipt_to_delete = i
                        st.rerun()

        if 'receipt_to_delete' in st.session_state:
            receipt_index = st.session_state.receipt_to_delete
            st.warning(f"Opravdu chcete smazat účtenku? Tato akce je nevratná.")
            col1, col2 = st.columns(2)
            with col1:
                if st.button("Ano, smazat"):
                    if delete_receipt(receipt_index):
                        st.success("Účtenka byla smazána")
                        st.session_state.excel_file = None
                        del st.session_state.receipt_to_delete
                        st.rerun()
                    else:
                        st.error("Chyba při mazání účtenky")
            with col2:
                if st.button("Zrušit"):
                    del st.session_state.receipt_to_delete
                    st.rerun()


def process_export_tab(tab: "st.delta_generator.DeltaGenerator") -> None:
    """
    Zpracuje záložku pro export účtenek.

    Args:
        tab: Streamlit tab element
    """
    with tab:
        st.subheader("Export účtenek")

        export_flash = st.session_state.pop('export_flash_message', None)
        if export_flash:
            st.success(export_flash)
        export_warning = st.session_state.pop('export_flash_warning', None)
        if export_warning:
            st.warning(export_warning)

        render_saved_receipts_list()

        receipts = st.session_state.receipts or []
        if not receipts:
            return

        target = st.radio(
            "Kam účtenky vložit",
            options=['new', 'existing'],
            format_func=lambda x: (
                "Nový Excel soubor"
                if x == 'new'
                else "Přidat do existujícího Excel souboru z minula"
            ),
            key='export_target',
        )

        existing_bytes = None
        existing_name = None
        if target == 'existing':
            uploaded_excel = st.file_uploader(
                "Vyberte Excel soubor z předchozího exportu",
                type=['xlsx'],
                key='existing_excel_uploader',
            )
            if uploaded_excel is not None:
                existing_bytes = uploaded_excel.getvalue()
                existing_name = uploaded_excel.name
                st.info(
                    f"Nové účtenky se přidají do souboru {existing_name} "
                    f"za ty, které už v něm jsou."
                )

        include_exported = st.checkbox(
            "Zahrnout i již exportované účtenky",
            value=False,
            key='export_include_exported',
            help="Bez zaškrtnutí se vloží jen účtenky, které ještě "
            "nebyly exportované, aby se v souboru z minula nezdvojily.",
        )
        to_export = receipts_to_export(receipts, include_exported)
        st.write(f"K vložení do Excelu: {len(to_export)} účtenek.")

        if st.button("📗 Exportovat do Excelu", type="primary", use_container_width=True):
            if target == 'existing' and not existing_bytes:
                st.error("Nejdřív vyberte existující Excel soubor, nebo zvolte nový Excel soubor.")
            elif not to_export:
                st.info(
                    "Všechny uložené účtenky už byly exportované. "
                    "Pro opakovaný export zaškrtněte „Zahrnout i již exportované účtenky“."
                )
            else:
                try:
                    column_mapping = {
                        'date': 'Datum',
                        'merchant': 'Obchodník',
                        'total': 'Celková částka',
                        'payment_method': 'Způsob platby',
                        'purpose': 'Účel',
                        'currency': 'Měna'
                    }
                    written_receipts = []
                    excel_file = export_to_excel(
                        to_export,
                        column_mapping,
                        existing_workbook=existing_bytes,
                        written_receipts=written_receipts,
                    )
                    excel_bytes = excel_file.getvalue()
                    if excel_bytes:
                        # Bajty, ne BytesIO: opakované stažení nesmí
                        # narazit na vyčerpaný buffer.
                        st.session_state.excel_file = excel_bytes
                        st.session_state.excel_file_name = (
                            existing_name
                            or f"receipts_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
                        )
                        # Jen skutečně zapsané: přeskočené (plný rozsah
                        # buněk, neplatná data) zůstávají k exportu.
                        for receipt in written_receipts:
                            receipt['exported'] = True
                        persist_receipts(receipts)
                        # Seznam účtenek se vykreslil před exportem,
                        # takže by v něm dál svítilo „k exportu“.
                        # Rerun ho překreslí na „exportováno“;
                        # hláška i tlačítko ke stažení ho přežijí
                        # přes session state.
                        st.session_state.export_flash_message = (
                            f"Do Excelu bylo vloženo {len(written_receipts)} účtenek. "
                            f"Stáhněte si soubor tlačítkem níže."
                        )
                        skipped = len(to_export) - len(written_receipts)
                        if skipped:
                            st.session_state.export_flash_warning = (
                                f"{skipped} účtenek se do tabulky nevešlo "
                                f"(plný rozsah buněk nebo neplatná data) "
                                f"a zůstává označených k exportu."
                            )
                        st.rerun()
                    else:
                        st.session_state.excel_file = None
                        st.error("Export vytvořil prázdný soubor, nic se nestahuje.")
                except Exception as e:
                    logger.error(f"Chyba při exportu do Excelu: {str(e)}")
                    st.session_state.excel_file = None
                    st.error(f"Chyba při exportu do Excelu: {e}")

        # Stažení souboru
        if st.session_state.excel_file:
            st.download_button(
                label="⬇️ Stáhnout Excel soubor",
                type="primary",
                use_container_width=True,
                data=st.session_state.excel_file,
                file_name=st.session_state.get(
                    'excel_file_name',
                    f"receipts_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
                ),
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
        st.download_button(
            label="⬇️ Stáhnout všechny uložené účtenky jako CSV",
            data=receipts_to_csv(receipts, st.session_state.receipt_categories),
            file_name=f"uctenky_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
            mime="text/csv",
            use_container_width=True,
        )


def process_settings_tab(tab: "st.delta_generator.DeltaGenerator") -> None:
    """
    Zpracuje záložku s nastavením aplikace.
    
    Args:
        tab: Streamlit tab element
    """
    with tab:
        st.subheader("Nastavení")
        
        st.caption(
            "Rozhraní je česky; OCR umí češtinu, francouzštinu a němčinu "
            "a jazyk účtenky pozná samo."
        )
        lang_options = ['auto', 'cs', 'fr', 'de']
        current_lang = os.environ.get('OCR_LANG_OVERRIDE', 'auto')
        lang_override = st.selectbox(
            "OCR jazyk", options=lang_options,
            index=lang_options.index(current_lang) if current_lang in lang_options else 0,
            format_func=lambda x: {'auto': 'Automaticky', 'cs': 'Čeština', 'fr': 'Francouzština', 'de': 'Němčina'}[x],
        )
        os.environ['OCR_LANG_OVERRIDE'] = lang_override
        
        # Nastavení OCR. Výchozí Tesseract běží lokálně; OCR.space je
        # externí služba a obrázek účtenky se při jejím použití odešle
        # na její servery, proto je jen na výslovnou volbu uživatele.
        provider_options = ['tesseract', 'ocr.space']
        current_provider = st.session_state.ocr_provider
        ocr_provider = st.radio(
            "OCR poskytovatel",
            provider_options,
            index=provider_options.index(current_provider) if current_provider in provider_options else 0,
            format_func=lambda x: 'Tesseract (lokálně)' if x == 'tesseract' else 'OCR.space (cloud)',
            horizontal=True
        )

        if ocr_provider != st.session_state.ocr_provider:
            st.session_state.ocr_provider = ocr_provider
            st.rerun()

        ocr_space_fallback = st.checkbox(
            "Při selhání Tesseractu zkusit OCR.space (záloha)",
            value=bool(st.session_state.get('ocr_space_fallback', False)),
            help="Obrázek účtenky se v takovém případě odešle na servery "
                 "OCR.space. Vyžaduje proměnnou prostředí OCR_SPACE_API_KEY."
        )
        if ocr_space_fallback != st.session_state.get('ocr_space_fallback', False):
            # Jen pro tuto session, ne globálně přes prostředí procesu.
            st.session_state.ocr_space_fallback = ocr_space_fallback
            st.rerun()
        if ocr_provider == 'ocr.space' or ocr_space_fallback:
            if ocr_space_is_configured():
                st.info("OCR.space: API klíč je nastavený v prostředí. "
                        "Obrázky účtenek se budou odesílat na ocr.space.")
            else:
                st.warning("OCR.space: chybí proměnná prostředí "
                           "OCR_SPACE_API_KEY. Bezplatný klíč získáte na "
                           "https://ocr.space/ocrapi/freekey")

        if st.session_state.tesseract_cmd and os.path.exists(st.session_state.tesseract_cmd):
            st.success(f"Lokální Tesseract nalezen: {st.session_state.tesseract_cmd}")
        elif ocr_provider == 'tesseract' and not ocr_space_fallback:
            st.warning(
                "Lokální Tesseract nebyl nalezen. Nainstalujte ho "
                "(sudo apt install tesseract-ocr tesseract-ocr-ces), "
                "nebo v Nastavení zvolte OCR.space."
            )
        with st.expander("Pokročilé: cesta k Tesseractu"):
            tesseract_cmd_input = st.text_input(
                "Cesta k Tesseract OCR (prázdné = hledat v systému)",
                value=st.session_state.tesseract_cmd,
            )
            if tesseract_cmd_input != st.session_state.tesseract_cmd:
                st.session_state.tesseract_cmd = tesseract_cmd_input
                if tesseract_cmd_input:
                    os.environ['TESSERACT_CMD'] = tesseract_cmd_input
                st.rerun()

        st.subheader("Pokročilé OCR parametry")
        st.caption("Výchozí hodnoty stačí pro běžné účtenky; měňte jen když rozpoznávání zlobí.")
        psm_value = st.selectbox("PSM (Page Segmentation Mode)", options=[6, 4, 11], index=0)
        conf_thr = st.slider("Confidence threshold", min_value=0, max_value=100, value=40)
        if os.environ.get('OCR_PSM') != str(psm_value) or os.environ.get('OCR_CONF_THRESH') != str(conf_thr):
            os.environ['OCR_PSM'] = str(psm_value)
            os.environ['OCR_CONF_THRESH'] = str(conf_thr)

        scale_value = st.select_slider("Zvětšení (scale)", options=[1.0, 1.5, 2.0], value=1.0)
        deskew_enable = st.checkbox("Odskevení (narovnání textu)", value=True)
        multipass_enable = st.checkbox(
            "Multipass OCR (zkusit více jazyků/PSM, pomalejší)",
            value=os.environ.get('OCR_MULTIPASS', '0') in ['1', 'true', 'yes'],
        )
        os.environ['OCR_SCALE'] = str(scale_value)
        os.environ['OCR_DESKEW'] = '1' if deskew_enable else '0'
        os.environ['OCR_MULTIPASS'] = '1' if multipass_enable else '0'
        log_level = st.selectbox("Úroveň logování", options=['INFO', 'DEBUG', 'WARNING'], index=0)
        os.environ['LOG_LEVEL'] = log_level
        try:
            logger.setLevel(getattr(logging, log_level))
        except Exception:
            pass

        # Správa kategorií
        st.subheader("Správa kategorií")

        user_categories = load_user_categories()

        # Formulář pro přidání nové kategorie
        with st.form("new_category_form"):
            new_category_name = st.text_input("Název nové kategorie")
            new_category_keywords = st.text_area("Klíčová slova (oddělená čárkou)")

            if st.form_submit_button("Přidat kategorii"):
                if new_category_name and new_category_keywords:
                    keywords = [k.strip() for k in new_category_keywords.split(',')]
                    # Přidání kategorie pro všechny podporované jazyky
                    words_dict = {lang: keywords for lang in APP_CONFIG['supported_languages']}
                    if add_field(new_category_name.lower(), words_dict):
                        st.success(f"Kategorie '{new_category_name}' byla přidána.")
                        st.rerun()
                    else:
                        st.error(f"Kategorie '{new_category_name}' již existuje.")
                else:
                    st.warning("Název kategorie a klíčová slova jsou povinná.")

        # Zobrazení a správa uživatelských kategorií
        st.write("Uživatelské kategorie:")
        for category_name in user_categories.keys():
            col1, col2 = st.columns([3, 1])
            with col1:
                st.write(category_name)
            with col2:
                if st.button(f"Smazat {category_name}", key=f"delete_{category_name}"):
                    if remove_field(category_name):
                        st.success(f"Kategorie '{category_name}' byla smazána.")
                        st.rerun()
                    else:
                        st.error(f"Chyba při mazání kategorie '{category_name}'.")


def main():
    """
    Hlavní funkce aplikace.
    """
    # Inicializace session state
    initialize_session_state()
    
    # Nastavení stránky
    st.set_page_config(
        page_title="SkenÚčtenek",
        page_icon="🧾",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    
    # Načtení CSS
    try:
        with open("styles/main.css", "r", encoding='utf-8') as f:
            st.markdown(f'<style>{f.read()}</style>', unsafe_allow_html=True)
    except Exception as e:
        logger.error(f"Chyba při načítání CSS: {str(e)}")
    
    # Sidebar
    with st.sidebar:
        try:
            st.markdown(get_svg_content(), unsafe_allow_html=True)
        except Exception as e:
            logger.error(f"Chyba při zobrazování SVG: {str(e)}")
            st.write("SkenÚčtenek")
        st.title("🧾 SkenÚčtenek")
        st.caption("Rozpoznávání účtenek a export do Excelu")

        receipts = st.session_state.receipts or []
        st.metric("Uloženo účtenek", len(receipts))
        st.metric("K exportu", len(receipts_to_export(receipts)))
        for currency, amount in sorted(receipt_totals(receipts).items()):
            st.metric(
                f"Součet {currency}",
                f"{amount:,.2f} {currency}".replace(',', ' '),
            )

        st.divider()
        # Kategorie účtenek (filtr pro záložku Historie)
        st.subheader("Historie: kategorie")

        all_categories = ['all'] + list(st.session_state.receipt_categories.keys())

        # Bez key: index řídí selected_category, takže uložení účtenky
        # může kategorii přepnout programově (stav widgetu s key by
        # po jeho vytvoření v témže běhu měnit nešel).
        selected = st.session_state.selected_category
        category = st.radio(
            "Vyberte kategorii účtenky",
            options=all_categories,
            index=all_categories.index(selected) if selected in all_categories else 0,
            format_func=lambda x: 'Všechny kategorie' if x == 'all' else st.session_state.receipt_categories.get(x, x),
        )
        
        if category != st.session_state.selected_category:
            st.session_state.selected_category = category
            st.rerun()
    
    # Hlavní nadpis
    st.title("🧾 SkenÚčtenek")
    
    # Navigace
    tabs = st.tabs([
        "📷 Skenování",
        "🗂️ Historie",
        "📗 Export",
        "⚙️ Nastavení",
    ])
    
    # Zpracování jednotlivých záložek
    process_scan_tab(tabs[0])
    process_history_tab(tabs[1])
    process_export_tab(tabs[2])
    process_settings_tab(tabs[3])
    
    # Patička
    st.markdown("---")
    st.markdown(f"<p style='text-align: center; color: gray;'>SkenÚčtenek © {datetime.now().year}</p>", 
                unsafe_allow_html=True)

if __name__ == "__main__":
    main()
