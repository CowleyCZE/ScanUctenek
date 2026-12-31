"""Volitelný cloudový OCR engine Veryfi (opt-in, výchozí je Tesseract).

Obrázek účtenky se odesílá z paměti přes REST API
``POST /api/v8/partner/documents/`` s ``auto_delete=true``, takže se
dokument po extrakci na straně Veryfi smaže. Modul používá jen
standardní knihovnu (žádná nová závislost) a klíče čte výhradně
z proměnných prostředí, případně z lokálního ``.env`` v kořeni
projektu (soubor je v ``.gitignore``, klíče nikdy nepatří do kódu,
logů ani gitu).

Pojistka rozpočtu 0 €: lokální měsíční počítadlo odeslaných
dokumentů tvrdě zastaví odesílání na 100 dokumentech za měsíc
(limit bezplatného plánu). POST se nikdy automaticky neopakuje,
aby se dokument nezapočítal dvakrát.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

API_URL = "https://api.veryfi.com/api/v8/partner/documents/"
FREE_MONTHLY_LIMIT = 100
DEFAULT_TIMEOUT = 30
SUPPORTED_CURRENCIES = ("CZK", "EUR")
USAGE_FILENAME = ".veryfi-usage.json"

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class VeryfiError(Exception):
    """Obecná chyba Veryfi; zpráva je určená uživateli (česky)."""


class VeryfiNotConfigured(VeryfiError):
    """Chybí VERYFI_CLIENT_ID / VERYFI_API_KEY."""


class VeryfiAuthError(VeryfiError):
    """HTTP 401/403 – neplatné klíče."""


class VeryfiRateLimitError(VeryfiError):
    """HTTP 429 – vyčerpaná kvóta nebo rate limit."""


class VeryfiQuotaExceeded(VeryfiError):
    """Lokální měsíční pojistka 100 dokumentů byla dosažena."""


def load_dotenv(path: Optional[Path] = None) -> None:
    """Načte jednoduchý ``.env`` (KEY=VALUE), existující proměnné nepřepisuje."""
    candidates = [path] if path is not None else [
        Path.cwd() / ".env",
        _PROJECT_ROOT / ".env",
    ]
    for candidate in candidates:
        if candidate is None or not candidate.is_file():
            continue
        for raw_line in candidate.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
        return


@dataclass(frozen=True)
class VeryfiConfig:
    client_id: str = ""
    api_key: str = ""
    username: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.api_key)

    @classmethod
    def from_env(cls, load_env_file: bool = True) -> "VeryfiConfig":
        if load_env_file:
            load_dotenv()
        return cls(
            client_id=os.environ.get("VERYFI_CLIENT_ID", "").strip(),
            api_key=os.environ.get("VERYFI_API_KEY", "").strip(),
            username=os.environ.get("VERYFI_USERNAME", "").strip(),
        )

    def authorization_header(self) -> str:
        # Client-scoped klíč: Bearer. Legacy klíč: apikey username:klíč.
        if self.username:
            return f"apikey {self.username}:{self.api_key}"
        return f"Bearer {self.api_key}"


def is_configured() -> bool:
    return VeryfiConfig.from_env().configured


# --- Lokální měsíční počítadlo (pojistka rozpočtu 0 €) --------------------

def _usage_path(path: Optional[Path] = None) -> Path:
    if path is not None:
        return path
    env_path = os.environ.get("VERYFI_USAGE_FILE", "").strip()
    return Path(env_path) if env_path else _PROJECT_ROOT / USAGE_FILENAME


def _month_key(today: Optional[date] = None) -> str:
    return (today or date.today()).strftime("%Y-%m")


def monthly_usage(path: Optional[Path] = None, today: Optional[date] = None) -> int:
    """Počet dokumentů odeslaných v aktuálním měsíci podle lokálního počítadla."""
    usage_file = _usage_path(path)
    try:
        data = json.loads(usage_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(data, dict):
        return 0
    value = data.get(_month_key(today), 0)
    return value if isinstance(value, int) and value > 0 else 0


def _record_usage(path: Optional[Path] = None, today: Optional[date] = None) -> int:
    usage_file = _usage_path(path)
    try:
        data = json.loads(usage_file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    key = _month_key(today)
    data[key] = monthly_usage(path, today) + 1
    # Držíme jen aktuální a předchozí měsíc, soubor zůstává malý.
    data = {k: v for k, v in data.items() if k >= _previous_month_key(today)}
    tmp_file = usage_file.with_suffix(usage_file.suffix + ".tmp")
    tmp_file.write_text(json.dumps(data), encoding="utf-8")
    tmp_file.replace(usage_file)
    return data[key]


def _previous_month_key(today: Optional[date] = None) -> str:
    current = today or date.today()
    year, month = (current.year - 1, 12) if current.month == 1 else (current.year, current.month - 1)
    return f"{year:04d}-{month:02d}"


# --- Mapování odpovědi na stávající tvar aplikace --------------------------

def _to_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _normalize_rate(value: Any) -> Optional[float]:
    """Sazbu DPH vrátí v procentech (0.21 i 21 -> 21.0)."""
    rate = _to_float(value)
    if rate is None or rate <= 0:
        return None
    if rate <= 1:
        rate = round(rate * 100, 2)
    return rate if rate <= 30 else None


def _parse_date(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:19] if "T" in text else text, fmt)
        except ValueError:
            continue
    return None


def _vendor_name(vendor: Any) -> str:
    if isinstance(vendor, dict):
        return str(vendor.get("name") or "").strip()
    return str(vendor or "").strip()


def _payment_method(document: Dict[str, Any]) -> str:
    payment = document.get("payment")
    if isinstance(payment, dict):
        value = payment.get("type") or payment.get("method") or ""
    else:
        value = document.get("payment_method") or ""
    return str(value or "").strip()


def map_document(document: Dict[str, Any]) -> Dict[str, Any]:
    """Namapuje odpověď Veryfi na tvar ``extract_receipt_info`` + položky/DPH.

    Chybějící pole zůstávají prázdná/None, hodnoty se nikdy nevymýšlejí.
    Měna mimo CZK/EUR se do ``currency`` nepřenese (původní kód zůstane
    v ``specific_data['original_currency']`` ke kontrole uživatelem).
    """
    if not isinstance(document, dict):
        raise VeryfiError("Veryfi vrátilo neočekávanou odpověď.")

    currency_code = str(document.get("currency_code") or "").strip().upper()
    currency = currency_code if currency_code in SUPPORTED_CURRENCIES else ""

    items: List[Dict[str, Any]] = []
    for raw_item in document.get("line_items") or []:
        if not isinstance(raw_item, dict):
            continue
        items.append({
            "description": str(raw_item.get("description") or "").strip(),
            "quantity": _to_float(raw_item.get("quantity")),
            "price": _to_float(raw_item.get("price")),
            "total": _to_float(raw_item.get("total")),
            "tax_rate": _normalize_rate(raw_item.get("tax_rate")),
        })

    vat_rates: List[Dict[str, Any]] = []
    for raw_tax in document.get("tax_lines") or []:
        if not isinstance(raw_tax, dict):
            continue
        rate = _normalize_rate(raw_tax.get("rate"))
        if rate is None:
            continue
        vat_rates.append({
            "rate": rate,
            "base": _to_float(raw_tax.get("base")),
            "vat": _to_float(raw_tax.get("total")),
            "gross": _to_float(raw_tax.get("total_inclusive")),
        })
    vat_rates.sort(key=lambda row: row["rate"], reverse=True)

    total = _to_float(document.get("total"))
    specific_data: Dict[str, Any] = {"engine": "veryfi", "items": items}
    if currency_code and not currency:
        specific_data["original_currency"] = currency_code
    if document.get("id") is not None:
        specific_data["veryfi_document_id"] = document["id"]

    return {
        "merchant": _vendor_name(document.get("vendor")),
        "date": _parse_date(document.get("date")),
        "total": total if total is not None else 0.0,
        "payment_method": _payment_method(document),
        "receipt_number": str(
            document.get("invoice_number") or document.get("receipt_number") or ""
        ).strip(),
        "currency": currency,
        "purpose": "",
        "specific_data": specific_data,
        "items": items,
        "vat_rates": vat_rates,
        "ocr_text": str(document.get("ocr_text") or ""),
    }


# --- Odeslání dokumentu -----------------------------------------------------

def build_payload(image_bytes: bytes, file_name: str) -> Dict[str, Any]:
    return {
        "file_data": base64.b64encode(image_bytes).decode("ascii"),
        "file_name": file_name or "uctenka.jpg",
        "auto_delete": True,
    }


def process_receipt_bytes(
    image_bytes: bytes,
    file_name: str = "uctenka.jpg",
    config: Optional[VeryfiConfig] = None,
    opener: Optional[Callable[..., Any]] = None,
    usage_path: Optional[Path] = None,
    timeout: int = DEFAULT_TIMEOUT,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Odešle obrázek z paměti do Veryfi a vrátí namapovaná data účtenky.

    Volající musí předem získat výslovný souhlas uživatele s odesláním
    do cloudu. Bez klíčů nebo po dosažení 100 dokumentů/měsíc se nic
    neodesílá a vyhodí se srozumitelná chyba s nabídkou Tesseractu.
    """
    config = config or VeryfiConfig.from_env()
    if not config.configured:
        raise VeryfiNotConfigured(
            "Veryfi není nastavené: chybí VERYFI_CLIENT_ID nebo VERYFI_API_KEY "
            "v proměnných prostředí / lokálním .env. Účtenku lze zpracovat "
            "lokálně Tesseractem."
        )
    if not image_bytes:
        raise VeryfiError("Obrázek účtenky je prázdný, nic se neodeslalo.")
    if monthly_usage(usage_path, today) >= FREE_MONTHLY_LIMIT:
        raise VeryfiQuotaExceeded(
            f"Byl dosažen lokální limit {FREE_MONTHLY_LIMIT} dokumentů za měsíc "
            "(bezplatný plán Veryfi). Další účtenky zpracujte lokálně "
            "Tesseractem; placený plán se automaticky neaktivuje."
        )

    request = urllib.request.Request(
        API_URL,
        data=json.dumps(build_payload(image_bytes, file_name)).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "CLIENT-ID": config.client_id,
            "AUTHORIZATION": config.authorization_header(),
        },
        method="POST",
    )
    open_url = opener or urllib.request.urlopen
    attempted = False
    try:
        attempted = True
        with open_url(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise VeryfiAuthError(
                "Veryfi odmítlo přihlášení (HTTP "
                f"{exc.code}). Zkontrolujte klíče v .env, nebo účtenku "
                "zpracujte lokálně Tesseractem."
            ) from exc
        if exc.code == 429:
            raise VeryfiRateLimitError(
                "Veryfi vrátilo HTTP 429 (vyčerpaná kvóta nebo rate limit). "
                "Nic se neplatí automaticky; účtenku zpracujte lokálně "
                "Tesseractem."
            ) from exc
        raise VeryfiError(
            f"Veryfi vrátilo chybu HTTP {exc.code}. Účtenku lze zpracovat "
            "lokálně Tesseractem."
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise VeryfiError(
            "Nepodařilo se spojit s Veryfi (síť nebo timeout). Účtenku lze "
            "zpracovat lokálně Tesseractem."
        ) from exc
    finally:
        # Počítáme každý odeslaný pokus: při timeoutu nevíme, zda Veryfi
        # dokument započítalo, a pojistka rozpočtu má být konzervativní.
        if attempted:
            try:
                _record_usage(usage_path, today)
            except OSError:
                pass

    try:
        document = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise VeryfiError("Veryfi vrátilo nečitelnou odpověď.") from exc
    return map_document(document)
