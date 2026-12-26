# Nakládání s nahranými soubory a lokální zpracování (SCA-03)

Ověřeno v kódu 26. 12. 2026:

- **Nahrané obrázky se neukládají na disk.** `app.py` je drží jako bajty
  v `st.session_state.uploaded_images` (paměť procesu Streamlitu).
  Tlačítko „Odebrat účtenku“ je ze session odstraní; po skončení session
  zmizí. Uložená účtenka (`save_receipt`) ukládá jen vytažená data do
  session, ne obrázek.
- **OCR běží lokálně** přes Tesseract (`utils/ocr_utils.py`), žádná
  externí služba se nevolá. Pokud Streamlit běží na serveru, obrázek
  pochopitelně putuje na ten server – „lokální“ znamená bez třetí strany,
  ne bez serveru.
- **Jediný zápis obrázku na disk** je fallback v
  `extract_text_blocks`: dočasný PNG přes `utils/temp_files.temporary_file`,
  který se maže i při výjimce (test
  `test_temporary_file_deleted_on_success_and_error`). Funkce se
  v současné aplikaci ani nevolá.
- Export do Excelu vzniká v paměti (`BytesIO`), PDF report zapisuje jen
  na cestu, kterou si uživatel sám zvolí.

Pravidlo pro další úpravy: nahrané soubory nikdy neukládat mimo session /
dočasný soubor s garantovaným smazáním a nepřidávat externí OCR API bez
výslovného rozhodnutí uživatele.
