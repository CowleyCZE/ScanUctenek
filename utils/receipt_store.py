"""Lokální uložení dat uložených účtenek do JSON souboru.

Ukládají se jen vytažená data (obchodník, datum, částka, kategorie,
stav exportu), nikdy obrázky účtenek. Soubor leží na disku uživatele
a je v .gitignore, takže se nedostane do repozitáře. Cestu lze změnit
proměnnou prostředí SCANUCTENEK_RECEIPTS_FILE; prázdná hodnota
ukládání na disk vypne (účtenky pak žijí jen v session).
"""

import json
import logging
import os
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "receipts.json"


def receipts_file_path() -> Optional[Path]:
    """Cesta k souboru s účtenkami, nebo None při vypnutém ukládání."""
    configured = os.environ.get("SCANUCTENEK_RECEIPTS_FILE")
    if configured is None:
        return DEFAULT_PATH
    if not configured.strip():
        return None
    return Path(configured).expanduser()


def _serialize(receipt: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(receipt)
    for key in ("date", "timestamp"):
        value = data.get(key)
        if isinstance(value, (datetime, date)):
            data[key] = value.isoformat()
    return data


def _deserialize(data: Dict[str, Any]) -> Dict[str, Any]:
    receipt = dict(data)
    for key in ("date", "timestamp"):
        value = receipt.get(key)
        if isinstance(value, str) and value:
            try:
                receipt[key] = datetime.fromisoformat(value)
            except ValueError:
                logger.warning("Neplatné datum v uložené účtence: %r", value)
    receipt.setdefault("exported", False)
    return receipt


def load_receipts(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Načte uložené účtenky; při chybě vrátí prázdný seznam."""
    target = path if path is not None else receipts_file_path()
    if target is None or not target.exists():
        return []
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error("Uložené účtenky se nepodařilo načíst: %s", exc)
        return []
    if not isinstance(raw, list):
        logger.error("Soubor s účtenkami nemá očekávaný tvar seznamu")
        return []
    return [_deserialize(item) for item in raw if isinstance(item, dict)]


def save_receipts(
    receipts: List[Dict[str, Any]], path: Optional[Path] = None
) -> bool:
    """Atomicky uloží účtenky na disk. Vrací úspěch operace."""
    target = path if path is not None else receipts_file_path()
    if target is None:
        return False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            [_serialize(r) for r in receipts], ensure_ascii=False, indent=2
        )
        fd, tmp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=".receipts-", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_name, target)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        return True
    except OSError as exc:
        logger.error("Účtenky se nepodařilo uložit na disk: %s", exc)
        return False
