"""Layout-Erkennung mit PyMuPDF Layout (KI-Modell, läuft lokal über onnxruntime).

Die OCR liefert Wörter Zeile für Zeile; Spalten und Tabellenzeilen fallen dabei oft
auseinander (z. B. steht ein Rechnungsposten in drei einzelnen Zeilen). Die Layout-
Erkennung fasst Absätze, Überschriften, Listen und Tabellen wieder zusammen und
liefert den Seiteninhalt in Lesereihenfolge als Markdown. Diesen Text bekommen das
Trennen und das Verschlagworten.

Steht das Modell nicht zur Verfügung oder schlägt die Erkennung fehl, bleibt es beim
reinen OCR-Text – die Verarbeitung läuft dann wie bisher weiter.
"""

from __future__ import annotations

import io
import logging
import threading
from contextlib import redirect_stderr, redirect_stdout

import pymupdf

log = logging.getLogger(__name__)

_lock = threading.Lock()
_engine = None          # Modul pymupdf4llm, sobald geladen
_unavailable = False    # Laden einmal fehlgeschlagen → nicht erneut versuchen


def _load():
    global _engine, _unavailable
    if _engine is not None or _unavailable:
        return _engine
    try:
        import pymupdf.layout  # noqa: F401  (aktiviert die Layout-Erkennung)
        pymupdf.layout.activate()
        import pymupdf4llm
        _engine = pymupdf4llm
        log.info("Layout-Erkennung aktiv (PyMuPDF Layout %s)", getattr(pymupdf4llm, "__version__", "?"))
    except Exception as e:  # fehlende Bibliothek, defektes Modell …
        _unavailable = True
        log.warning("Layout-Erkennung nicht verfügbar, es wird der reine OCR-Text verwendet: %s", e)
    return _engine


def available() -> bool:
    with _lock:
        return _load() is not None


def page_texts(pdf_bytes: bytes, pages: list[int]) -> dict[int, str]:
    """Liefert für die angegebenen Seiten (0-basiert) den Text in Lesereihenfolge.

    Seiten ohne verwertbares Ergebnis fehlen im Rückgabewert; der Aufrufer nimmt für
    sie den OCR-Text. Eine eigene OCR macht die Layout-Erkennung nicht – die Textebene
    stammt bereits aus unserer Tesseract-OCR.
    """
    if not pages:
        return {}
    with _lock:
        engine = _load()
        if engine is None:
            return {}
        result: dict[int, str] = {}
        try:
            with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
                # Die Bibliothek schreibt Hinweise (z. B. zu fehlender eigener OCR) auf die
                # Konsole; im Dienst gibt es keine, deshalb abfangen.
                sink = io.StringIO()
                with redirect_stdout(sink), redirect_stderr(sink):
                    chunks = engine.to_markdown(doc, pages=list(pages), page_chunks=True,
                                                use_ocr=False, show_progress=False)
            for pos, chunk in enumerate(chunks):
                meta = chunk.get("metadata") or {}
                number = meta.get("page_number", meta.get("page"))
                idx = number - 1 if isinstance(number, int) and number >= 1 else pages[pos]
                text = (chunk.get("text") or "").strip()
                if text:
                    result[idx] = text
        except Exception as e:
            log.warning("Layout-Erkennung fehlgeschlagen, es wird der reine OCR-Text verwendet: %s", e)
            return {}
        return result
