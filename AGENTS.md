# AGENTS.md – ScanUctenek

> Stav: **pozastavený projekt** (audit 26. 12. 2026), jen minimální hygiena.

OCR účtenek: Streamlit UI (`app.py`), Tesseract + OpenCV
(`utils/ocr_utils.py`), parsování položek/DPH (`utils/receipt_parser.py`,
`utils/vat.py`), export XLSX/PDF, uživatelské slovníky a kategorie.

## Příkazy

```bash
pip install -r requirements.txt   # + systémový Tesseract (ces/fra/deu)
streamlit run app.py              # webové UI
python cli.py uctenka.jpg         # CLI, JSON na stdout
python cli.py --text uctenka.txt  # parsování textu bez OCR
pytest -q                         # testy včetně syntetických účtenek
```

## Pravidla

- Závislosti OCR: Tesseract musí být nainstalovaný v systému, Python
  balíčky samy nestačí. Verze v `requirements.txt` jsou připnuté.
- Soukromí: nahrané obrázky jen v paměti session, OCR ve výchozím
  stavu lokálně, dočasné soubory jen přes
  `utils/temp_files.temporary_file`. Jediná externí výjimka je opt-in
  záloha OCR.space (`utils/ocr_space.py`, `OCR_SPACE_FALLBACK=1` +
  `OCR_SPACE_API_KEY`); bez výslovného zapnutí se nic neodesílá.
  Detail: `docs/SOUKROMI-A-SOUBORY.md`, `docs/OCR-SPACE.md`.
- Testovací data: jen syntetické účtenky
  (`tests/fixtures/synthetic_receipts.json`), nikdy skutečné účtenky
  s osobními údaji. Přesnost parseru se měří v
  `tests/test_synthetic_receipts.py`.
- JSON výstup CLI má `schema_version`; při změně tvaru ji zvyš.
