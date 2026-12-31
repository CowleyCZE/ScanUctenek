
# ScanUctenek

ScanUctenek je open-source aplikace pro automatizované zpracování účtenek a extrakci dat z jejich fotografií pomocí OCR. Umožňuje uživatelům nahrávat účtenky, rozpoznávat položky, exportovat data do Excelu a spravovat vlastní slovníky i kategorie. Projekt je určen pro osobní správu výdajů, digitalizaci účtenek a analýzu nákupů.

---

## Hlavní funkce

- **OCR účtenek:** Automatické rozpoznání textu z obrázků účtenek (výchozí lokální Tesseract OCR; volitelně cloudová záloha OCR.space, viz níže).
- **Parsování a rozpoznávání položek:** Pokročilé parsování textu účtenky, včetně detekce položek, cen, DPH a obchodů.
- **Export do Excelu:** Možnost exportovat zpracovaná data do přehledné tabulky (XLSX).
- **Uživatelské slovníky:** Uživatel může definovat vlastní kategorie a slovníky pro přesnější rozpoznání položek.
- **Lokalizace:** Podpora vícejazyčného rozhraní (čeština, francouzština, němčina).
- **Webové rozhraní:** Streamlit webové UI pro snadnou správu účtenek.
- **Seznam uložených účtenek** s částkou, kategorií a součty na stránce
  skenování i v Exportu; data přežijí restart aplikace (lokální
  `data/receipts.json`, jen vytažená data, ne obrázky).
- **Export do nového i existujícího Excelu:** nové účtenky se přidají
  do souboru z předchozího exportu bez zdvojení už exportovaných;
  k dispozici je i CSV export všech uložených účtenek.
- **Hromadná analýza** více nahraných účtenek najednou a varování
  před uložením duplicity.

---

## Podporované kategorie

- **Pohonné hmoty** – účtenky z čerpacích stanic
- **Mýtné** – dálniční poplatky a mýtné
- **Ubytování** – hotely, penziony, apartmány
- **Stravování** – restaurace, jídlo
- **Ostatní** – vše ostatní

---

## Architektura a složky projektu

- `app.py` – Hlavní Streamlit aplikace.
- `config.py` – Konfigurace aplikace (jazyky, měny, kategorie).
- `utils/` – Pomocné moduly:
  - `ocr.py`, `ocr_utils.py` – Funkce pro zpracování obrázků a OCR.
  - `receipt_parser.py` – Parsování textu účtenek.
  - `excel_export.py` – Export dat do Excelu.
  - `cell_mapping.py` – Mapování kategorií na buňky v Excelu.
  - `word_lists.py` – Práce se slovníky pro rozpoznávání.
  - `exceptions.py` – Vlastní výjimky.
  - `pdf_report.py` – Generování PDF reportů.
- `data/` – Uživatelská data (slovníky, kategorie).
- `localization/` – Překlady a jazykové mutace.
- `styles/` – CSS styly pro webové rozhraní.
- `templates/` – Šablony pro export.
- `assets/` – Obrázky a loga.
- `tests/` – Automatizované testy (pytest).

---

## Jak aplikace funguje

1. **Nahrání účtenky:** Uživatel nahraje fotografii účtenky přes webové rozhraní nebo pořídí snímek kamerou.
2. **OCR a předzpracování:** Obrázek je zpracován pomocí Tesseract OCR, text je očištěn a připraven k parsování.
3. **Parsování a extrakce dat:** Text je analyzován, detekují se položky, ceny, obchod, datum, DPH atd.
4. **Uložení a export:** Výsledná data lze uložit nebo exportovat do Excelu.
5. **Správa slovníků a kategorií:** Uživatel může upravovat slovníky a kategorie přes UI.

---

## Instalace a spuštění

1. **Klonujte repozitář:**
   ```bash
   git clone https://github.com/CowleyCZE/ScanUctenek.git
   cd ScanUctenek
   ```

2. **Nainstalujte závislosti:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Nainstalujte Tesseract OCR:**

   **Windows (PowerShell jako administrátor):**
   ```powershell
   # Instalace Tesseract
   winget install UB-Mannheim.TesseractOCR
   
   # Stažení jazykových balíčků (čeština, francouzština, němčina)
   $tessdata = "C:\Program Files\Tesseract-OCR\tessdata"
   @("ces", "fra", "deu") | ForEach-Object { Invoke-WebRequest -Uri "https://github.com/tesseract-ocr/tessdata/raw/main/$_.traineddata" -OutFile "$tessdata\$_.traineddata" }
   ```

   **Linux:**
   ```bash
   sudo apt install tesseract-ocr tesseract-ocr-ces tesseract-ocr-fra tesseract-ocr-deu
   ```

   **macOS:**
   ```bash
   brew install tesseract tesseract-lang
   ```

4. **Spusťte aplikaci:**
   ```bash
   streamlit run app.py
   ```

---

## Volitelná záloha OCR.space

Když lokální Tesseract z fotografie nic nerozpozná, může aplikace
zkusit bezplatné OCR.space API. Je to **opt-in**: bez nastavení se
nic neodesílá a vše běží lokálně. Obrázek účtenky se při zapnutí
odesílá na servery OCR.space.

```bash
export OCR_SPACE_API_KEY="vas-klic"   # zdarma: https://ocr.space/ocrapi/freekey
export OCR_SPACE_FALLBACK=1
streamlit run app.py
# nebo v CLI:
python cli.py --ocr-space-fallback uctenka.jpg
```

Bezplatný tarif (ověřeno 31. 12. 2026 v oficiální dokumentaci):
25 000 požadavků/měsíc, 500/den/IP, soubor do 1 MB. Detail,
všechny proměnné prostředí a chování při limitech popisuje
[docs/OCR-SPACE.md](docs/OCR-SPACE.md), ukázková konfigurace je
v `.env.example`.

---

## Požadavky

- Python 3.10+ (ověřeno pro 3.10 v CI a 3.11 v Dockeru; viz připnuté verze v `requirements.txt`)
- Tesseract OCR s jazykovými balíčky (ces, fra, deu)
- Knihovny viz `requirements.txt`

---

## Testování

Testy jsou ve složce `tests/` a lze je spustit příkazem:

```bash
pytest -v
```

---

## Aktualizace závislostí

Verze v `requirements.txt` jsou připnuté (`==`), aby byla instalace
reprodukovatelná. Při aktualizaci:

1. Změňte verzi vždy jen u jednoho balíčku (nebo jedné související skupiny,
   např. streamlit + Pillow + pandas + numpy).
2. Ověřte, že sada jde rozřešit: `pip install --dry-run -r requirements.txt`.
3. Nainstalujte do čistého virtuálního prostředí a spusťte testy: `pytest -v`.
4. Ověřte spuštění aplikace: `streamlit run app.py`.
5. Teprve pak změnu commitněte. Nepřidávejte závislosti bez připnuté verze.

---

## Přispívání

Příspěvky jsou vítány! Pro úpravy doporučujeme forknout repozitář, vytvořit větev a poslat pull request. Před odesláním změn spusťte testy.

---

## Licence

Projekt je dostupný pod licencí MIT.

---

## Návrhy dalších funkcí

- Import PDF účtenek (faktury z e-mailu) vedle fotografií.
- Měsíční přehled výdajů podle kategorií s grafem a porovnáním měsíců.
- Úprava už uložené účtenky v Historii (teď jde jen smazat a uložit znovu).
- Párování účtenek s bankovním výpisem (CSV z banky).
- Automatické předvyplnění účelu a způsobu platby podle obchodníka
  z předchozích účtenek.
- Záloha a obnova dat účtenek (export/import JSON) pro přesun na jiný počítač.
