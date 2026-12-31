#!/usr/bin/env python3
"""CLI pro zpracování účtenky s JSON výstupem (SCA-04).

Použití:
    python cli.py uctenka.jpg            # OCR obrázku (Tesseract)
    python cli.py --text uctenka.txt     # už rozpoznaný text, bez OCR
    python cli.py --text -               # text ze stdin
    python cli.py --engine veryfi --veryfi-consent uctenka.jpg
        # volitelný cloud Veryfi; bez --veryfi-consent se nic neodesílá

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


def veryfi_to_json(path: Path) -> dict:
    """Zpracuje obrázek přes Veryfi; tvar výstupu je stejný jako u Tesseractu.

    Položky účtenky jsou v specific_data['items'], rekapitulace DPH
    v vat_rates. Volající musí mít výslovný souhlas uživatele s odesláním
    účtenky do cloudu (viz --veryfi-consent).
    """
    from utils.veryfi_client import process_receipt_bytes

    info = process_receipt_bytes(path.read_bytes(), path.name)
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
        "vat_rates": info.get("vat_rates", []),
        "specific_data": info.get("specific_data", {}),
        "ocr_text": info.get("ocr_text", ""),
    }


def ocr_image(path: Path, language: str) -> str:
    # Import až tady: --text režim nesmí vyžadovat OpenCV/Tesseract.
    import numpy as np
    from PIL import Image

    from utils.ocr_utils import perform_ocr, preprocess_image

    image = Image.open(path)
    text, _meta = perform_ocr(preprocess_image(np.array(image)), language=language)
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zpracuje účtenku a vypíše JSON.")
    parser.add_argument("file", help="obrázek účtenky, nebo s --text textový soubor / -")
    parser.add_argument("--text", action="store_true",
                        help="vstup je už rozpoznaný text, OCR se přeskočí")
    parser.add_argument("--language", default="ces",
                        help="jazyk OCR pro Tesseract (ces/fra/deu)")
    parser.add_argument("--engine", choices=["tesseract", "veryfi"],
                        default="tesseract",
                        help="OCR engine (výchozí lokální tesseract)")
    parser.add_argument("--veryfi-consent", action="store_true",
                        help="souhlas s odesláním účtenky do cloudu Veryfi "
                             "(povinný pro --engine veryfi)")
    args = parser.parse_args(argv)

    try:
        if args.engine == "veryfi":
            if args.text:
                raise ValueError("--engine veryfi nelze kombinovat s --text")
            if not args.veryfi_consent:
                raise ValueError(
                    "Veryfi odesílá účtenku do cloudu; pro odeslání přidejte "
                    "--veryfi-consent, nebo použijte výchozí lokální Tesseract")
            result = veryfi_to_json(Path(args.file))
        elif args.text:
            text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
            result = receipt_to_json(text)
        else:
            result = receipt_to_json(ocr_image(Path(args.file), args.language))
    except Exception as exc:  # noqa: BLE001 - CLI hlásí chybu a končí
        print(f"chyba: {exc}", file=sys.stderr)
        return 1

    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
