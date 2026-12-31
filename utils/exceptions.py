# -*- coding: utf-8 -*-
"""
Vlastní výjimky pro aplikaci SkenÚčtenek.
"""


class OcrError(Exception):
    """Výjimka pro chyby související s OCR."""


class OcrSpaceError(OcrError):
    """Chyba volání externího OCR.space API."""


class OcrSpaceNotConfiguredError(OcrSpaceError):
    """OCR.space není nakonfigurované (chybí API klíč)."""


class OcrSpaceQuotaError(OcrSpaceError):
    """Byl vyčerpán lokální nebo vzdálený limit OCR.space."""
