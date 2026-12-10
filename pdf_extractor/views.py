# import fitz  # PyMuPDF
# from django.shortcuts import render
# from .models import UploadedPDF

# def upload_and_extract(request):
#     extracted_text = ""
    
#     if request.method == 'POST' and request.FILES.get('pdf_file'):
#         uploaded_file = request.FILES['pdf_file']
        
#         # Open the PDF directly from the in-memory upload stream
#         with fitz.open(stream=uploaded_file.read(), filetype="pdf") as doc:
#             for page in doc:
#                 extracted_text += page.get_text("text") + "\n"
        
#         # Reset file pointer if you also want to save the file to the model
#         uploaded_file.seek(0)
        
#         # Save both the file and extracted data to the database
#         UploadedPDF.objects.create(
#             file=uploaded_file,
#             extracted_text=extracted_text
#         )

#     return render(request, 'upload.html', {'extracted_text': extracted_text})
import json
import re
from pathlib import Path
import pymupdf
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.shortcuts import render


KNOWN_HEADINGS = {
    "abstract",
    "introduction",
    "background",
    "literature review",
    "related work",
    "methodology",
    "research methodology",
    "methods",
    "materials and methods",
    "experiment",
    "experiments",
    "results",
    "findings",
    "discussion",
    "analysis",
    "conclusion",
    "conclusions",
    "summary",
    "recommendations",
    "acknowledgements",
    "acknowledgments",
    "references",
    "appendix",
}


def detect_section_title(raw_page_text: str) -> str | None:
    """Detect a likely section heading (e.g., Abstract, Research Methodology) on a page."""
    lines = [re.sub(r"\s+", " ", line).strip() for line in raw_page_text.splitlines()]
    lines = [line for line in lines if line]

    for line in lines:
        normalized = re.sub(
            r"^(?:\d+(?:\.\d+)*|[IVXLCDM]+)\s*[:.)-]?\s*",
            "",
            line,
            flags=re.IGNORECASE,
        ).strip()
        if not normalized:
            continue

        lower = normalized.lower().rstrip(":")
        if lower in KNOWN_HEADINGS:
            return normalized.rstrip(":").title() if normalized.isupper() else normalized.rstrip(":")

        words = normalized.split()
        if (
            1 <= len(words) <= 6
            and len(normalized) <= 65
            and not normalized.endswith((".", "?", "!", ";", ","))
            and (normalized.istitle() or normalized.isupper())
            and not re.fullmatch(r"[\d\W]+", normalized)
        ):
            return normalized.title() if normalized.isupper() else normalized

    return None


def clean_readable_text(raw_text: str) -> str:
    """Normalize whitespace and join accidental single-line wraps into readable text."""
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(\w+)-\s*\n\s*(\w+)", r"\1\2", text)
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_paragraphs(cleaned_text: str) -> list[str]:
    return [p.strip() for p in cleaned_text.split("\n\n") if p.strip()]


def get_document_paragraph_name(doc_metadata: dict, uploaded_filename: str) -> str:
    """Use PDF metadata title if present, otherwise derive a clean name from the filename."""
    raw_title = (doc_metadata.get("title") or "").strip()
    if raw_title and raw_title.lower() not in {"untitled", "microsoft word - document"}:
        return re.sub(r"\s+", " ", raw_title)

    stem = Path(uploaded_filename).stem
    cleaned_stem = re.sub(r"[_-]+", " ", stem).strip()
    return cleaned_stem.title() if cleaned_stem else "Extracted Document"


def upload_and_extract(request):
    extracted_text = ""
    saved_json_path = None
    saved_json_url = None
    saved_txt_path = None
    saved_txt_url = None

    if request.method == "POST" and request.FILES.get("pdf_file"):
        uploaded_file = request.FILES["pdf_file"]
        pages = []
        readable_chunks = []

        with pymupdf.open(stream=uploaded_file.read(), filetype="pdf") as doc:
            meta = doc.metadata or {}
            doc_title = get_document_paragraph_name(meta, uploaded_file.name)
            current_section = None

            for page_number, page in enumerate(doc, start=1):
                raw_page_text = page.get_text("text") or ""
                detected_title = detect_section_title(raw_page_text)
                if detected_title:
                    current_section = detected_title

                clean_text = clean_readable_text(raw_page_text)
                paragraphs = split_paragraphs(clean_text)

                if current_section:
                    paragraph_section_name = f"{doc_title} - Page {page_number} - {current_section}"
                else:
                    paragraph_section_name = f"{doc_title} - Page {page_number}"

                pages.append({
                    "page": page_number,
                    "section_title": current_section or "",
                    "paragraph_name": paragraph_section_name,
                    "paragraphs": paragraphs,
                    "text": "\n\n".join(paragraphs),
                })

                if clean_text:
                    readable_chunks.append(
                        f"--- {paragraph_section_name} ---\n" + "\n\n".join(paragraphs)
                    )

        extracted_text = "\n\n".join(readable_chunks)

        pdf_data = {
            "source_filename": uploaded_file.name,
            "document_name": doc_title,
            "total_pages": len(pages),
            "pages": pages,
        }

        base_name = Path(uploaded_file.name).stem

        json_filename = f"extracted/{base_name}.json"
        saved_json_path = default_storage.save(
            json_filename,
            ContentFile(json.dumps(pdf_data, indent=2, ensure_ascii=False).encode("utf-8")),
        )
        saved_json_url = default_storage.url(saved_json_path)

        txt_filename = f"extracted/{base_name}.txt"
        saved_txt_path = default_storage.save(
            txt_filename,
            ContentFile(extracted_text.encode("utf-8")),
        )
        saved_txt_url = default_storage.url(saved_txt_path)

    return render(
        request,
        "upload.html",
        {
            "extracted_text": extracted_text,
            "saved_json_path": saved_json_path,
            "saved_json_url": saved_json_url,
            "saved_txt_path": saved_txt_path,
            "saved_txt_url": saved_txt_url,
        },
    )