# -*- coding: utf-8 -*-
"""Volitelný záložní OCR engine OCR.space (https://ocr.space/ocrapi).

Modul záměrně používá jen standardní knihovnu a Pillow, který už projekt
má v závislostech, takže nepřidává žádný nový balíček. Volání API je
opt-in: bez ``OCR_SPACE_API_KEY`` se nic neodesílá a fallback se zapíná
až proměnnou ``OCR_SPACE_FALLBACK=1`` (viz ``utils.ocr_utils.perform_ocr``).

Ověřeno v oficiální dokumentaci 31. 12. 2026: bezplatný tarif má
25 000 požadavků/měsíc, 500 požadavků/den/IP, soubor do 1 MB a PDF do
3 stran; Engine 3 má navíc limit 1 000 konverzí. Výchozí Engine 2
podporuje češtinu, jazyk si detekuje sám a podle privacy policy běží
na vlastních serverech OCR.space v EU a obrázek maže hned po zpracování.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import threading
import urllib.error
import urllib.request
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Optional, Tuple, Union

from PIL import Image

from utils.exceptions import (
    OcrSpaceError,
    OcrSpaceNotConfiguredError,
    OcrSpaceQuotaError,
)

logger = logging.getLogger(__name__)

DEFAULT_ENDPOINT = "https://api.ocr.space/parse/image"
# Bezpečně pod limitem 1 MB bezplatného tarifu (včetně multipart režie).
DEFAULT_MAX_UPLOAD_BYTES = 950_000
DEFAULT_DAILY_LIMIT = 500
DEFAULT_TIMEOUT_SECONDS = 30.0
_CACHE_MAX_ENTRIES = 32

_PLACEHOLDER_KEYS = {"", "your-api-key", "your_api_key", "changeme", "xxx"}

# Kódy Tesseractu / UI -> kódy OCR.space Engine 1. Engine 2 a 3 si jazyk
# detekují samy (language=auto), staré třípísmenné kódy jsou pro ně
# v dokumentaci označené jako deprecated.
_ENGINE1_LANGUAGE_CODES = {
    "ces": "cze",
    "cs": "cze",
    "cze": "cze",
    "fra": "fre",
    "fr": "fre",
    "fre": "fre",
    "deu": "ger",
    "de": "ger",
    "ger": "ger",
    "eng": "eng",
    "en": "eng",
}


def _env_bool(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def fallback_enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    """True, když uživatel výslovně povolil cloudový fallback."""
    env = os.environ if env is None else env
    return _env_bool(env.get("OCR_SPACE_FALLBACK"))


@dataclass(frozen=True)
class OcrSpaceConfig:
    """Konfigurace OCR.space načtená z proměnných prostředí."""

    api_key: str = ""
    endpoint: str = DEFAULT_ENDPOINT
    engine: int = 2
    timeout: float = DEFAULT_TIMEOUT_SECONDS
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES
    # 0 = lokální denní pojistka vypnutá (limit API samozřejmě platí dál).
    daily_limit: int = DEFAULT_DAILY_LIMIT
    # Prázdný řetězec = počítadlo jen v paměti procesu, bez souboru.
    usage_file: str = field(
        default_factory=lambda: str(
            Path.home() / ".cache" / "scanuctenek" / "ocr-space-usage.json"
        )
    )

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "OcrSpaceConfig":
        env = os.environ if env is None else env

        def _int(name: str, default: int) -> int:
            try:
                return int(env.get(name, "") or default)
            except ValueError:
                logger.warning("Neplatná hodnota %s, používám %s", name, default)
                return default

        def _float(name: str, default: float) -> float:
            try:
                return float(env.get(name, "") or default)
            except ValueError:
                logger.warning("Neplatná hodnota %s, používám %s", name, default)
                return default

        defaults = cls()
        return cls(
            api_key=(env.get("OCR_SPACE_API_KEY") or "").strip(),
            endpoint=(env.get("OCR_SPACE_ENDPOINT") or DEFAULT_ENDPOINT).strip(),
            engine=_int("OCR_SPACE_ENGINE", defaults.engine),
            timeout=_float("OCR_SPACE_TIMEOUT", defaults.timeout),
            max_upload_bytes=_int(
                "OCR_SPACE_MAX_UPLOAD_BYTES", defaults.max_upload_bytes
            ),
            daily_limit=_int("OCR_SPACE_DAILY_LIMIT", defaults.daily_limit),
            usage_file=env.get("OCR_SPACE_USAGE_FILE", defaults.usage_file),
        )

    @property
    def is_configured(self) -> bool:
        return self.api_key.lower() not in _PLACEHOLDER_KEYS

    def validate(self) -> None:
        if not self.is_configured:
            raise OcrSpaceNotConfiguredError(
                "OCR.space není nakonfigurované: nastavte proměnnou prostředí "
                "OCR_SPACE_API_KEY (bezplatný klíč: https://ocr.space/ocrapi/freekey)."
            )
        if not self.endpoint.lower().startswith("https://"):
            raise OcrSpaceError(
                "OCR_SPACE_ENDPOINT musí být HTTPS adresa, obrázek účtenky "
                "se nesmí posílat nešifrovaně."
            )
        if self.engine not in (1, 2, 3):
            raise OcrSpaceError(
                f"OCR_SPACE_ENGINE musí být 1, 2 nebo 3, ne {self.engine}."
            )
        if self.timeout <= 0:
            raise OcrSpaceError("OCR_SPACE_TIMEOUT musí být kladné číslo.")
        if self.max_upload_bytes <= 0:
            raise OcrSpaceError("OCR_SPACE_MAX_UPLOAD_BYTES musí být kladné číslo.")


@dataclass(frozen=True)
class OcrSpaceResult:
    text: str
    exit_code: Optional[int] = None
    processing_time_ms: Optional[float] = None
    engine: int = 2
    from_cache: bool = False


def is_configured(env: Optional[Mapping[str, str]] = None) -> bool:
    """True, když je nastavený použitelný API klíč (hodnotu nevrací)."""
    return OcrSpaceConfig.from_env(env).is_configured


def map_language(language: str, engine: int) -> str:
    """Jazykový parametr pro API podle zvoleného enginu."""
    if engine in (2, 3):
        return "auto"
    return _ENGINE1_LANGUAGE_CODES.get((language or "").strip().lower(), "eng")


def _to_pil_image(image: Union[Image.Image, bytes, Any]) -> Image.Image:
    if isinstance(image, Image.Image):
        return image
    if isinstance(image, (bytes, bytearray)):
        with Image.open(io.BytesIO(bytes(image))) as opened:
            return opened.copy()
    # numpy array bez importu numpy (duck typing přes shape/dtype).
    if hasattr(image, "shape") and hasattr(image, "dtype"):
        return Image.fromarray(image)
    raise OcrSpaceError("Nepodporovaný formát obrázku pro OCR.space.")


def encode_image_for_upload(
    image: Union[Image.Image, bytes, Any],
    max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
) -> Tuple[bytes, str, str]:
    """Zakóduje obrázek tak, aby se vešel do limitu bezplatného tarifu.

    Vrací (bajty, název souboru, content-type). Šedé/prahované obrázky
    jdou jako PNG (ostré hrany textu), fotografie jako JPEG; při
    překročení limitu se postupně snižuje kvalita a rozlišení.
    """
    pil = _to_pil_image(image)
    if pil.size[0] == 0 or pil.size[1] == 0:
        raise OcrSpaceError("Neplatný obrázek - nulová velikost.")

    if pil.mode in ("1", "L", "LA"):
        buffer = io.BytesIO()
        pil.convert("L").save(buffer, format="PNG", optimize=True)
        data = buffer.getvalue()
        if len(data) <= max_bytes:
            return data, "receipt.png", "image/png"

    if pil.mode in ("RGBA", "LA", "P"):
        background = Image.new("RGB", pil.size, (255, 255, 255))
        rgba = pil.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        rgb = background
    else:
        rgb = pil.convert("RGB")

    current = rgb
    for quality in (85, 75, 65, 55):
        while True:
            buffer = io.BytesIO()
            current.save(buffer, format="JPEG", quality=quality, optimize=True)
            data = buffer.getvalue()
            if len(data) <= max_bytes:
                return data, "receipt.jpg", "image/jpeg"
            if min(current.size) <= 400:
                break
            current = current.resize(
                (
                    max(1, int(current.size[0] * 0.8)),
                    max(1, int(current.size[1] * 0.8)),
                ),
                Image.LANCZOS,
            )
    raise OcrSpaceError(
        "Obrázek se nepodařilo zmenšit pod limit " f"{max_bytes} bajtů pro OCR.space."
    )


# --- Lokální denní pojistka proti vyčerpání bezplatného limitu ---------

_usage_lock = threading.Lock()
_usage_in_memory: dict = {}


def _read_usage_file(path: str, today: str) -> int:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("date") == today:
            return int(data.get("count", 0))
    except Exception:
        pass
    return 0


def _write_usage_file(path: str, today: str, count: int) -> None:
    try:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps({"date": today, "count": count}), encoding="utf-8")
        tmp.replace(target)
    except Exception:
        # Počítadlo je jen pojistka; jeho selhání nesmí shodit OCR.
        logger.debug("Nepodařilo se zapsat počítadlo OCR.space", exc_info=True)


def _reserve_daily_call(config: OcrSpaceConfig) -> None:
    """Započítá volání; při dosažení lokálního limitu vyvolá výjimku."""
    if config.daily_limit <= 0:
        return
    today = date.today().isoformat()
    with _usage_lock:
        count = _usage_in_memory.get(today, 0)
        if config.usage_file:
            count = max(count, _read_usage_file(config.usage_file, today))
        if count >= config.daily_limit:
            raise OcrSpaceQuotaError(
                f"Lokální denní limit OCR.space ({config.daily_limit} volání) "
                "byl dosažen; další volání dnes neposílám. Limit lze změnit "
                "proměnnou OCR_SPACE_DAILY_LIMIT."
            )
        count += 1
        _usage_in_memory.clear()
        _usage_in_memory[today] = count
        if config.usage_file:
            _write_usage_file(config.usage_file, today, count)


# --- Cache výsledků v paměti procesu ------------------------------------

_cache: "OrderedDict[str, OcrSpaceResult]" = OrderedDict()
_cache_lock = threading.Lock()


def clear_cache() -> None:
    """Vyprázdní cache výsledků (hlavně pro testy)."""
    with _cache_lock:
        _cache.clear()


def _cache_get(key: str) -> Optional[OcrSpaceResult]:
    with _cache_lock:
        result = _cache.get(key)
        if result is not None:
            _cache.move_to_end(key)
        return result


def _cache_put(key: str, result: OcrSpaceResult) -> None:
    with _cache_lock:
        _cache[key] = result
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_MAX_ENTRIES:
            _cache.popitem(last=False)


# --- Samotné volání API ---------------------------------------------------


def _multipart_body(
    fields: Mapping[str, str],
    file_field: str,
    filename: str,
    content_type: str,
    data: bytes,
) -> Tuple[bytes, str]:
    boundary = f"----ScanUctenek{uuid.uuid4().hex}"
    chunks = []
    for name, value in fields.items():
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    chunks.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; '
        f'filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8")
    )
    chunks.append(data)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _error_text(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return "; ".join(str(item) for item in value if item)
    return str(value or "").strip()


def _parse_response(payload: Any, engine: int) -> OcrSpaceResult:
    if not isinstance(payload, dict):
        raise OcrSpaceError("OCR.space vrátilo neočekávanou odpověď (ne JSON objekt).")

    exit_code = payload.get("OCRExitCode")
    try:
        exit_code = int(exit_code) if exit_code is not None else None
    except (TypeError, ValueError):
        exit_code = None

    texts = []
    page_errors = []
    for page in payload.get("ParsedResults") or []:
        if not isinstance(page, dict):
            continue
        text = (page.get("ParsedText") or "").strip()
        if text:
            texts.append(text)
        page_error = _error_text(page.get("ErrorMessage"))
        if page_error:
            page_errors.append(page_error)

    error_message = _error_text(payload.get("ErrorMessage")) or "; ".join(page_errors)
    if payload.get("IsErroredOnProcessing") or exit_code in (3, 4) or not texts:
        detail = error_message or "OCR.space nerozpoznalo žádný text."
        lowered = detail.lower()
        if any(word in lowered for word in ("limit", "quota", "429", "too many")):
            raise OcrSpaceQuotaError(f"OCR.space limit: {detail}")
        raise OcrSpaceError(f"OCR.space chyba: {detail}")

    processing_time = payload.get("ProcessingTimeInMilliseconds")
    try:
        processing_time = (
            float(processing_time) if processing_time is not None else None
        )
    except (TypeError, ValueError):
        processing_time = None

    return OcrSpaceResult(
        text="\n".join(texts).strip(),
        exit_code=exit_code,
        processing_time_ms=processing_time,
        engine=engine,
    )


def perform_ocr_space(
    image: Union[Image.Image, bytes, Any],
    language: str = "ces",
    config: Optional[OcrSpaceConfig] = None,
) -> OcrSpaceResult:
    """Rozpozná text obrázku přes OCR.space.

    Obrázek se odesílá na servery OCR.space, proto se tahle funkce smí
    volat jen po výslovném zapnutí uživatelem (přímá volba poskytovatele
    nebo ``OCR_SPACE_FALLBACK=1``). API klíč jde v hlavičce ``apikey``,
    nikdy do URL ani do logů.
    """
    config = config or OcrSpaceConfig.from_env()
    config.validate()

    data, filename, content_type = encode_image_for_upload(
        image, max_bytes=config.max_upload_bytes
    )
    cache_key = hashlib.sha256(
        data + f"|{language}|{config.engine}|{config.endpoint}".encode("utf-8")
    ).hexdigest()
    cached = _cache_get(cache_key)
    if cached is not None:
        logger.info("OCR.space: výsledek z cache, API se nevolá")
        return OcrSpaceResult(
            text=cached.text,
            exit_code=cached.exit_code,
            processing_time_ms=cached.processing_time_ms,
            engine=cached.engine,
            from_cache=True,
        )

    _reserve_daily_call(config)

    fields = {
        "language": map_language(language, config.engine),
        "isOverlayRequired": "false",
        "scale": "true",
        "isTable": "true",
        "detectOrientation": "true",
        "OCREngine": str(config.engine),
        "filetype": "PNG" if content_type == "image/png" else "JPG",
    }
    body, multipart_type = _multipart_body(fields, "file", filename, content_type, data)
    request = urllib.request.Request(
        config.endpoint,
        data=body,
        method="POST",
        headers={
            "apikey": config.api_key,
            "Content-Type": multipart_type,
            "User-Agent": "ScanUctenek (OCR.space fallback)",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=config.timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise OcrSpaceQuotaError(
                "OCR.space odmítlo požadavek (HTTP 429): pravděpodobně "
                "vyčerpaný bezplatný limit. Zkuste to později, lokální "
                "Tesseract zůstává k dispozici."
            ) from exc
        if exc.code in (401, 403):
            raise OcrSpaceError(
                f"OCR.space odmítlo API klíč (HTTP {exc.code}). "
                "Zkontrolujte OCR_SPACE_API_KEY."
            ) from exc
        raise OcrSpaceError(
            f"OCR.space vrátilo HTTP {exc.code}. Zkuste to prosím později."
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OcrSpaceError(
            "OCR.space není dostupné (síť/timeout). "
            "Lokální Tesseract zůstává k dispozici."
        ) from exc

    try:
        payload = json.loads(raw.decode("utf-8", errors="replace"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise OcrSpaceError("OCR.space vrátilo neplatnou JSON odpověď.") from exc

    result = _parse_response(payload, config.engine)
    _cache_put(cache_key, result)
    logger.info(
        "OCR.space: hotovo (engine=%s, exit=%s, %s ms)",
        result.engine,
        result.exit_code,
        result.processing_time_ms,
    )
    return result
