"""Extrakce sazeb DPH z OCR textu účtenky (SCA-02).

Dosavadní parser (`receipt_parser.extract_receipt_info`) sazby DPH vůbec
neextrahoval, přestože README detekci DPH slibuje. Tahle funkce je malá,
samostatně testovatelná a vrací seznam řádků rekapitulace DPH.
"""
import re
from typing import Any, Dict, List

_NUM = r"(\d{1,3}(?:[ .]\d{3})*(?:[,.]\d{1,2})?|\d+(?:[,.]\d{1,2})?)"

# Řádek rekapitulace: "DPH 21 %  základ 100,00  daň 21,00  celkem 121,00"
# i volnější varianty bez popisků: "21% 100,00 21,00 121,00"
_LINE = re.compile(
    r"(?:dph|vat|mwst)?\s*(\d{1,2}(?:[,.]\d+)?)\s*%"
    r"(?:[^\d\n]*" + _NUM + r")?"
    r"(?:[^\d\n]*" + _NUM + r")?"
    r"(?:[^\d\n]*" + _NUM + r")?",
    re.IGNORECASE,
)


def _to_float(value: str | None) -> float | None:
    if not value:
        return None
    cleaned = value.replace(" ", "").replace(".", "").replace(",", ".") \
        if "," in value else value.replace(" ", "")
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return None


def extract_vat_rates(text: str) -> List[Dict[str, Any]]:
    """Vrátí [{'rate': 21.0, 'base': .., 'vat': .., 'gross': ..}, ...].

    Berou se jen řádky, které zmiňují DPH/VAT/MwSt nebo jsou v bloku
    rekapitulace; samotné procento v názvu položky nestačí.
    """
    results: List[Dict[str, Any]] = []
    seen = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        lowered = line.lower()
        if "%" not in line:
            continue
        if not any(k in lowered for k in ("dph", "vat", "mwst", "základ", "zaklad", "daň", "dan ")):
            continue
        match = _LINE.search(line)
        if not match:
            continue
        rate = _to_float(match.group(1))
        if rate is None or rate <= 0 or rate > 30 or rate in seen:
            continue
        seen.add(rate)
        results.append({
            "rate": rate,
            "base": _to_float(match.group(2)),
            "vat": _to_float(match.group(3)),
            "gross": _to_float(match.group(4)),
        })
    return sorted(results, key=lambda r: r["rate"], reverse=True)
