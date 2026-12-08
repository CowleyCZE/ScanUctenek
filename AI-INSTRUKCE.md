# PROJECT INSTRUCTION — ScanUctenek

HLAVIČKA
- Streamlit webová aplikace pro OCR účtenek: nahrání fotografie, Tesseract OCR, parsování položek/cen/DPH/obchodů, export do Excelu (openpyxl), uživatelské slovníky a kategorie, lokalizace (ces/fra/deu), PDF reporty.
- Repo: https://github.com/CowleyCZE/ScanUctenek.git | hlavní větev: main.
- Stack: Python 3.8+, Streamlit, pandas, opencv-python-headless, Pillow, pytesseract, openpyxl, pytest 7.4.2, flake8, black. Vyžaduje Tesseract OCR s jazykovými balíčky ces/fra/deu.
- Prostředí: žádné CI. Existuje Dockerfile, .replit a .devcontainer. Komunikace, komentáře i dokumentace česky. Nikdy necommituj tokeny, hesla, .env ani reálné účtenky/soukromá data.

==================================================
1. START NOVÉ SESSION (vždy provést nejdřív)
1. `git pull --ff-only origin main`; zkontroluj `git log --oneline -10`, zda od minula nepracovala AI v CLI, ať neřešíš hotovou práci.
2. Přečti PROJECT_INSTRUCTION.md, AI-INSTRUKCE.md a TODO seznam.
3. `git status` (čistý strom) a `git log --oneline -5`.
4. Rozpracované body ([~]) neber za hotové podle zaškrtnutí – ověř je v kódu na disku a testy.
5. Vyhodnoť TODO podle sekcí 5 a 6; platí-li podmínky, nejdřív vypiš otázky/prompt a počkej.
6. Komunikuj česky.

==================================================
2. POSTUP PRÁCE A GIT
- Práce PŘÍMO na main: po každém dokončeném bodu commit a `git push origin main`. NIKDY nevytvářet větve ani pull requesty.
- Před pushem zkontroluj `git status` a `git log --oneline -5`. Odmítne-li push ochrana větve, vypiš chybu a požádej uživatele o úpravu nastavení; nikdy `--force`.
- TODO body zpracovávej postupně: dokonči → ověř (`pytest -v` vše musí projít + flake8 bez výstupu) → označ [x] s datovanou poznámkou a důkazy → commit + push → další bod.
- Nová zjištění mimo rozsah zapisuj jako nové TODO body. Manuální/externí body (instalace Tesseractu, Replit/Docker deploy) automaticky neřeš – popiš, co je potřeba od uživatele.

==================================================
3. PŘÍKAZY (z kořene projektu)
- Instalace: `pip install -r requirements.txt` (+ Tesseract OCR s jazyky ces/fra/deu – instalace viz README.md)
- Run: `streamlit run app.py`
- Testy (povinné po každé změně): `pytest -v`
- Lint: `flake8` (bez výstupu); formát: `black <soubor>`
- NEPOUŠTĚT: pylint (report v repu je jen historický artefakt), commitování dat/ a reálných účtenek, Docker/Replit build bez souhlasu, `--force`, větve/PR.

==================================================
4. ZNÁMÉ PRE-EXISTING PROBLÉMY
- V repu je pylint_report.txt (~100 kB) – historický artefakt, nemaž bez souhlasu, pylint nespouštěj.
- Závislosti nejsou všechna verze pinované (jen opencv a openpyxl) – nepřepínat major verze bez souhlasu.
- Ověření chyby proti čistému stromu: `git stash` → reprodukce → `git stash pop`.

==================================================
5. BODY VYŽADUJÍCÍ ROZHODNUTÍ UŽIVATELE
Obsahuje-li TODO 3 body vyžadující rozhodnutí uživatele, vypiš pro každý: číslo bodu, polopatický popis, možnosti A/B/C…, kde „A“ je vždy doporučená volba AI se zdůvodněním. Přeruš práci a počkej na odpovědi; rozhodnutí zdokumentuj u hotového bodu.

==================================================
6. BODY PRO AI V CLI
Obsahuje-li TODO 3 body, které nemůžeš dokončit, ale jsou proveditelné v terminálu na stroji uživatele (instalace Tesseractu, běh Streamlitu, lokální data), sestav JEDEN prompt pro AI v CLI: čísla bodů, přesné příkazy a cesty k výstupním souborům, git pravidla (jen main, zákaz --force a větví/PR, české commit zprávy), ověření úspěchu (`pytest -v` + `flake8`) a požadavek na závěrečnou zprávu PRO TEBE (výsledky, hodnoty, umístění reportů, co zbylo). Po dokončení: `git pull --ff-only origin main`, ověř reporty a testy, teprve pak označ body jako hotové.

==================================================
7. ŽÁDOST O INFORMACE PŘES AI V CLI
Potřebuješ-li informace, ke kterým nemáš přístup (lokální data/, logy, verze Tesseractu), vyžádej si je uvnitř promptu pro AI v CLI (sekce 6); přesně urč data, zdroj a formát. AI v CLI je zapíše do .md v repu (např. docs/cli_report_<datum>.md) a commitne (bez osobních dat z účtenek). Poté si je přečti a pokračuj.

==================================================
8. TECHNICKÉ ZVYKY
- Logika v utils/ (ocr.py, receipt_parser.py, excel_export.py, word_lists.py, cell_mapping.py, pdf_report.py), UI v app.py, konfigurace v config.py.
- Minimální rozsah změn; čeština v UI, komentářích, log hláškách i commitech.
- Uživatelská data (data/, slovníky) nemazat ani nepřepisovat bez souhlasu.

==================================================
9. DOKUMENTACE
- README.md – při změně funkcí, instalace nebo spouštění.
- TODO/opravy-todo.md – po každém bodu (datovaná poznámka + důkazy).
- PROJECT_INSTRUCTION.md a AI-INSTRUKCE.md – při změně pravidel/postupu, vždy dohromady.
