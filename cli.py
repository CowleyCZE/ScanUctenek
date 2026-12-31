#!/usr/bin/env python3
"""CLI pro zpracování účtenky s JSON výstupem (SCA-04).

Použití:
    python cli.py uctenka.jpg            # OCR obrázku (Tesseract)
    python cli.py --ocr-space-fallback uctenka.jpg
                                         # při selhání Tesseractu OCR.space
                                         # (vyžaduje OCR_SPACE_API_KEY;
                                         # obrázek se odešle třetí straně)
    python cli.py --ocr-provider ocr.space uctenka.jpg
                                         # přímo OCR.space
    python cli.py --text uctenka.txt     # už rozpoznaný text, bez OCR
    python cli.py --text -               # text ze stdin

Výstup je jeden JSON objekt na stdout; chyby jdou na stderr, návratový
kód 1. Tvar výstupu (schema_version 1):
    {"schema_version": 1, "merchant": str, "date": "YYYY-MM-DD"|null,
     "total": float, "currency": str, "payment_method": str,
     "receipt_number": str, "purpose": str,
     "vat_rates": [{"rate": float, "base": float|null,
                    "vat": float|null, "gross": float|null}],
     "specific_data": {...}, "ocr_text": str}
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from utils.receipt_parser import extract_receipt_info
from utils.vat import extract_vat_rates

SCHEMA_VERSION = 1


def receipt_to_json(text: str) -> dict:
    info = extract_receipt_info(text)
    date = info.get("date")
    return {
        "schema_version": SCHEMA_VERSION,
        "merchant": info.get("merchant", ""),
        "date": date.strftime("%Y-%m-%d") if isinstance(date, datetime) else None,
        "total": info.get("total", 0.0),
        "currency": info.get("currency", ""),
        "payment_method": info.get("payment_method", ""),
        "receipt_number": info.get("receipt_number", ""),
        "purpose": info.get("purpose", ""),
        "vat_rates": extract_vat_rates(text),
        "specific_data": info.get("specific_data", {}),
        "ocr_text": text,
    }


def ocr_image(
    path: Path,
    language: str,
    ocr_provider: str = "tesseract",
    cloud_fallback: bool | None = None,
) -> str:
    # Import až tady: --text režim nesmí vyžadovat OpenCV/Tesseract.
    import numpy as np
    from PIL import Image

    from utils.ocr_utils import perform_ocr, preprocess_image

    with Image.open(path) as opened:
        image = opened.copy()
    text, _meta = perform_ocr(
        preprocess_image(np.array(image)),
        language=language,
        ocr_provider=ocr_provider,
        original_image=image,
        cloud_fallback=cloud_fallback,
    )
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zpracuje účtenku a vypíše JSON.")
    parser.add_argument("file", help="obrázek účtenky, nebo s --text textový soubor / -")
    parser.add_argument("--text", action="store_true",
                        help="vstup je už rozpoznaný text, OCR se přeskočí")
    parser.add_argument("--language", default="ces",
                        help="jazyk OCR pro Tesseract (ces/fra/deu)")
    parser.add_argument("--ocr-provider", default="tesseract",
                        choices=["tesseract", "ocr.space"],
                        help="OCR poskytovatel (výchozí lokální tesseract; "
                             "ocr.space odesílá obrázek třetí straně a "
                             "vyžaduje OCR_SPACE_API_KEY)")
    parser.add_argument("--ocr-space-fallback", action="store_true",
                        help="při selhání lokálního OCR zkusit OCR.space "
                             "(vyžaduje OCR_SPACE_API_KEY)")
    args = parser.parse_args(argv)

    try:
        if args.text:
            text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
        else:
            text = ocr_image(
                Path(args.file),
                args.language,
                args.ocr_provider,
                cloud_fallback=True if args.ocr_space_fallback else None,
            )
    except Exception as exc:  # noqa: BLE001 - CLI hlásí chybu a končí
        print(f"chyba: {exc}", file=sys.stderr)
        return 1

    json.dump(receipt_to_json(text), sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
