"""Dočasné soubory s garantovaným smazáním (SCA-03).

Nahrané účtenky se v aplikaci drží jen v paměti (session state); na disk
se dostane pouze dočasný PNG ve fallbacku OCR. Tenhle kontextový manažer
zaručí smazání i při výjimce.
"""
import os
import tempfile
from contextlib import contextmanager
from typing import Iterator


@contextmanager
def temporary_file(suffix: str = ".png") -> Iterator[str]:
    fd, path = tempfile.mkstemp(suffix=suffix, prefix="scanuctenek-")
    os.close(fd)
    try:
        yield path
    finally:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
