from __future__ import annotations

import importlib.util
import shutil
from io import BytesIO

from app.connectors.base import RawFetchResult, SourceConnector, SourceRef
from app.connectors.files import TextFileConnector
from app.connectors.url import html_to_text


TEXT_SUFFIXES = {"txt", "md", "markdown"}
HTML_SUFFIXES = {"html", "htm"}
PDF_SUFFIXES = {"pdf"}
IMAGE_SUFFIXES = {"png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff"}
SUPPORTED_DOCUMENT_SUFFIXES = TEXT_SUFFIXES | HTML_SUFFIXES | PDF_SUFFIXES | IMAGE_SUFFIXES


class PdfFileConnector(TextFileConnector):
    name = "pdf_file"
    source_type = "user_upload"
    risk_level = "safe"


class ImageOcrConnector(TextFileConnector):
    name = "image_ocr"
    source_type = "user_upload"
    risk_level = "safe"


def extract_document_text(filename: str, raw: bytes) -> tuple[str, str]:
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if suffix in TEXT_SUFFIXES:
        return raw.decode("utf-8", errors="replace"), "text_file"
    if suffix in HTML_SUFFIXES:
        return html_to_text(raw.decode("utf-8", errors="replace")), "text_file"
    if suffix in PDF_SUFFIXES:
        return extract_pdf_text(raw), "pdf_file"
    if suffix in IMAGE_SUFFIXES:
        return extract_image_text(raw), "image_ocr"
    supported = ", ".join(sorted(SUPPORTED_DOCUMENT_SUFFIXES))
    raise ValueError(f"Unsupported file type '{suffix or 'unknown'}'. Supported types: {supported}")


def extract_pdf_text(raw: bytes) -> str:
    errors: list[str] = []
    for module_name in ("pypdf", "PyPDF2"):
        try:
            module = __import__(module_name)
            reader = module.PdfReader(BytesIO(raw))
            text = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
            if text:
                return text
            raise ValueError("PDF text extraction produced no text")
        except ImportError as exc:
            errors.append(f"{module_name}: {exc}")
        except Exception as exc:
            errors.append(f"{module_name}: {exc}")
    raise ValueError(
        "PDF import requires a text-based PDF and the optional dependency 'pypdf' "
        "or 'PyPDF2'. Install one of them, or import OCR/text manually. "
        f"Details: {'; '.join(errors)}"
    )


def extract_image_text(raw: bytes) -> str:
    try:
        from PIL import Image
        import pytesseract
    except ImportError as exc:
        raise ValueError(
            "Image OCR import requires optional dependencies 'Pillow' and 'pytesseract', "
            "plus a local Tesseract OCR installation."
        ) from exc
    text = pytesseract.image_to_string(Image.open(BytesIO(raw))).strip()
    if not text:
        raise ValueError("Image OCR produced no text")
    return text


def document_connector_status(connector_name: str) -> dict:
    if connector_name == "pdf_file":
        has_pypdf = importlib.util.find_spec("pypdf") is not None
        has_pypdf2 = importlib.util.find_spec("PyPDF2") is not None
        return {
            "available": has_pypdf or has_pypdf2,
            "details": "PDF text extraction is available." if has_pypdf or has_pypdf2 else "Install pypdf or PyPDF2 for text-based PDF extraction.",
            "requirements": ["pypdf or PyPDF2"],
        }
    if connector_name == "image_ocr":
        has_pillow = importlib.util.find_spec("PIL") is not None
        has_pytesseract = importlib.util.find_spec("pytesseract") is not None
        has_tesseract = shutil.which("tesseract") is not None
        missing = []
        if not has_pillow:
            missing.append("Pillow")
        if not has_pytesseract:
            missing.append("pytesseract")
        if not has_tesseract:
            missing.append("local Tesseract OCR binary")
        return {
            "available": not missing,
            "details": "Image OCR is available." if not missing else f"Missing: {', '.join(missing)}.",
            "requirements": ["Pillow", "pytesseract", "local Tesseract OCR binary"],
        }
    return {
        "available": True,
        "details": "No optional local extractor dependency required.",
        "requirements": [],
    }


def connector_for_extraction(connector_name: str) -> SourceConnector:
    if connector_name == "pdf_file":
        return PdfFileConnector()
    if connector_name == "image_ocr":
        return ImageOcrConnector()
    return TextFileConnector()


async def fetch_extracted_document(filename: str, text: str, connector_name: str, item_type: str) -> RawFetchResult:
    connector = connector_for_extraction(connector_name)
    return await connector.fetch(
        SourceRef(
            title=filename,
            raw_text=text,
            metadata={"item_type": item_type, "connector": connector_name},
        )
    )
