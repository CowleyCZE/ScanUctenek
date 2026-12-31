# OCR.space jako záložní OCR engine

ScanUctenek dál používá jako výchozí **lokální Tesseract**. OCR.space je
volitelná cloudová záloha pro případ, že lokální OCR vrátí prázdný text
(nebo, po nastavení, text s nízkou jistotou), případně ho lze zvolit
přímo jako poskytovatele v Nastavení / v CLI.

> **Soukromí:** při použití OCR.space se obrázek účtenky odesílá na
> servery OCR.space. Proto je záloha ve výchozím stavu **vypnutá** a
> zapíná se jen výslovně. Bez API klíče se nic neodesílá.

## Ověřené údaje o službě (oficiální dokumentace, 31. 12. 2026)

- Dokumentace: https://ocr.space/ocrapi
- Bezplatný klíč: https://ocr.space/ocrapi/freekey (stačí e-mail)
- Bezplatný tarif: 25 000 požadavků/měsíc, 500 požadavků/den/IP,
  soubor do 1 MB, PDF do 3 stran. Engine 3 má navíc limit
  1 000 konverzí.
- Endpoint: `POST https://api.ocr.space/parse/image`, API klíč
  v hlavičce `apikey`.
- Výchozí Engine 2 podporuje češtinu, jazyk detekuje automaticky a
  podle https://ocr.space/privacypolicy zpracovává na vlastních
  serverech v EU a obrázek maže hned po zpracování; data nepoužívá
  k trénování AI. Engine 3 běží u externích partnerů, proto není
  výchozí.
- Podle https://ocr.space/faq lze bezplatné API používat i
  v komerčním projektu, ovšem bez garance dostupnosti. Samostatné
  podmínky licence k výstupům dokumentace neuvádí.

Limity se mohou změnit; před spoléháním na ně je ověřte v dokumentaci.

## Nastavení

1. Získejte bezplatný klíč na https://ocr.space/ocrapi/freekey.
2. Nastavte proměnné prostředí (viz `.env.example` v kořenu repozitáře):

   ```bash
   export OCR_SPACE_API_KEY="vas-klic"
   export OCR_SPACE_FALLBACK=1
   streamlit run app.py
   ```

   Aplikace sama `.env` nenačítá; soubor `.env` si můžete načíst
   do prostředí shellu (`set -a; . ./.env; set +a`). `.env` je
   v `.gitignore`, klíč nikdy necommitujte.

3. Ve Streamlitu lze zálohu zapnout i v záložce Nastavení
   („Při selhání Tesseractu zkusit OCR.space“) a poskytovatele
   přepnout na „OCR.space (cloud)“. Klíč se v UI nezadává, čte se
   jen z prostředí.

CLI:

```bash
python cli.py --ocr-space-fallback uctenka.jpg   # záloha při selhání
python cli.py --ocr-provider ocr.space uctenka.jpg  # přímo cloud
```

## Proměnné prostředí

| Proměnná | Výchozí | Význam |
| --- | --- | --- |
| `OCR_SPACE_API_KEY` | – | API klíč; bez něj se OCR.space nikdy nevolá |
| `OCR_SPACE_FALLBACK` | `0` | `1` zapne zálohu při prázdném výsledku Tesseractu |
| `OCR_SPACE_FALLBACK_MIN_CONFIDENCE` | `0` | záloha i při průměrné jistotě Tesseractu pod touto hodnotou (%) |
| `OCR_SPACE_ENGINE` | `2` | 1, 2 nebo 3 (viz limity výše) |
| `OCR_SPACE_TIMEOUT` | `30` | timeout volání v sekundách |
| `OCR_SPACE_DAILY_LIMIT` | `500` | lokální denní pojistka počtu volání, `0` = vypnutá |
| `OCR_SPACE_MAX_UPLOAD_BYTES` | `950000` | strop velikosti nahrávaného obrázku |
| `OCR_SPACE_ENDPOINT` | `https://api.ocr.space/parse/image` | musí být HTTPS |
| `OCR_SPACE_USAGE_FILE` | `~/.cache/scanuctenek/ocr-space-usage.json` | počítadlo denních volání; prázdná hodnota = jen v paměti |

## Chování při chybách a limitech

- Obrázek se před odesláním zmenší pod 1 MB (JPEG/PNG), původní
  fotografie se posílá bez lokálního prahování.
- Stejný obrázek se v rámci procesu neposílá dvakrát (cache výsledků
  v paměti, max. 32 položek). Auto-optimalizace Tesseractu cloud
  nikdy nevolá.
- Lokální denní pojistka (`OCR_SPACE_DAILY_LIMIT`) zastaví volání
  před dosažením limitu bezplatného tarifu. Počítadlo ukládá jen
  datum a počet volání, žádná data účtenek.
- Výpadek sítě, timeout, HTTP 429 (limit), odmítnutý klíč i chyba
  API se při záloze projeví jen jako `fallback_error` v metadatech
  a v UI varováním; workflow pokračuje s výsledkem Tesseractu.
  Při přímé volbě poskytovatele se chyba zobrazí jako chyba OCR.
- Použitý poskytovatel je vidět v UI u OCR textu a v metadatech
  (`metadata.provider`, případně `fallback_reason`).
