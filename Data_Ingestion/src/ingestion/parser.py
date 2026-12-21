import os
from typing import List
from bs4 import BeautifulSoup
from src.models.acquisition import RawDocument
from src.models.schema import DoclingBlock


def parse_html_content(html_text: str) -> List[DoclingBlock]:
    """Parse structured HTML (from TargetedCrawlingEngine) into DoclingBlocks without requiring Docling."""
    soup = BeautifulSoup(html_text or "", "html.parser")
    blocks: List[DoclingBlock] = []

    elements = soup.find_all(["h1", "h2", "h3", "h4", "p", "li"])
    if not elements:
        return parse_plain_text(soup.get_text("\n"))

    for el in elements:
        text = " ".join(el.get_text(" ", strip=True).split())
        if len(text) < 3:
            continue

        tag = el.name.lower()
        if tag == "h1":
            blocks.append(DoclingBlock(text=text, font_size=22.0, bbox=(0, 0, 0, 0), page_number=1, label="title"))
        elif tag == "h2":
            blocks.append(DoclingBlock(text=text, font_size=16.0, bbox=(0, 0, 0, 0), page_number=1, label="section_header"))
        elif tag in ("h3", "h4"):
            blocks.append(DoclingBlock(text=text, font_size=13.0, bbox=(0, 0, 0, 0), page_number=1, label="section_header"))
        else:
            blocks.append(DoclingBlock(text=text, font_size=12.0, bbox=(0, 0, 0, 0), page_number=1, label="text"))

    return blocks


def parse_plain_text(text: str, default_title: str = "Medical Reference") -> List[DoclingBlock]:
    """Parse plain text or XML-stripped lines into clean DoclingBlocks."""
    blocks: List[DoclingBlock] = []
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return blocks

    blocks.append(
        DoclingBlock(text=default_title, font_size=22.0, bbox=(0, 0, 0, 0), page_number=1, label="title")
    )
    for line in lines:
        if len(line) <= 80 and line.endswith(":"):
            blocks.append(
                DoclingBlock(text=line.rstrip(":"), font_size=16.0, bbox=(0, 0, 0, 0), page_number=1, label="section_header")
            )
        else:
            blocks.append(
                DoclingBlock(text=line, font_size=12.0, bbox=(0, 0, 0, 0), page_number=1, label="text")
            )
    return blocks


def parse_raw_document(raw_doc: RawDocument) -> List[DoclingBlock]:
    """Parse a RawDocument (HTML, XML, TXT, or local PDF/DOCX path) into DoclingBlocks."""
    if raw_doc.file_type in ("pdf", "docx") and raw_doc.raw_blob_path and os.path.exists(raw_doc.raw_blob_path):
        return parse_and_clean_document(raw_doc.raw_blob_path)
    if raw_doc.file_type == "html":
        blocks = parse_html_content(raw_doc.content)
        # Ensure root H1 exists for clean tree building
        if blocks and not any(b.label == "title" for b in blocks):
            blocks.insert(
                0,
                DoclingBlock(
                    text=raw_doc.title or raw_doc.topic,
                    font_size=22.0,
                    bbox=(0, 0, 0, 0),
                    page_number=1,
                    label="title",
                ),
            )
        return blocks
    return parse_plain_text(raw_doc.content, default_title=raw_doc.title or raw_doc.topic)


def parse_and_clean_document(file_path: str) -> List[DoclingBlock]:
    """
    Step 1 & 2: Parses local PDF/DOCX/HTML file to extract text and physical layouts.
    Applies Semantic Normalization (discards text within 20px of top/bottom pages).
    """
    print(f"[Parser] Processing {file_path}...")

    if file_path.lower().endswith((".html", ".htm")):
        with open(file_path, "r", encoding="utf-8", errors="ignore") as fh:
            return parse_html_content(fh.read())
    if file_path.lower().endswith(".txt"):
        with open(file_path, "r", encoding="utf-8", errors="ignore") as fh:
            return parse_plain_text(fh.read(), default_title=os.path.basename(file_path))

    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    os.environ["HF_HUB_DISABLE_SYMLINKS"] = "1"
    from docling.document_converter import DocumentConverter

    print(f"[Parser] Processing {file_path} using live Docling...")
    converter = DocumentConverter()
    result = converter.convert(file_path)
    document = result.document

    raw_blocks = []
    text_items = getattr(document, "texts", [])
    if not text_items:
        text_items = [item for item in document.iterate_items() if hasattr(item, "text")]

    print(f"[Parser] Docling extracted {len(tuple(text_items)) if hasattr(text_items, '__iter__') and not isinstance(text_items, list) else len(list(text_items))} text blocks.")

    text_items = getattr(document, "texts", []) or [item for item in document.iterate_items() if hasattr(item, "text")]

    for item in text_items:
        if hasattr(item, "text") and item.text:
            bbox = (0, 0, 0, 0)
            page_no = 1

            if hasattr(item, "prov") and getattr(item, "prov", None):
                prov_list = item.prov
                if len(prov_list) > 0 and hasattr(prov_list[0], "bbox"):
                    bbox_data = prov_list[0].bbox
                    if hasattr(bbox_data, "l"):
                        bbox = (bbox_data.l, bbox_data.t, bbox_data.r, bbox_data.b)
                    page_no = getattr(prov_list[0], "page_no", 1)

            label_str = str(getattr(item, "label", "text")).lower()
            inferred_font_size = abs(bbox[3] - bbox[1])

            if len(item.text) > 120:
                inferred_font_size = 12.0

            if inferred_font_size == 0:
                if "title" in label_str:
                    inferred_font_size = 22.0
                elif "section_header" in label_str or "heading" in label_str:
                    inferred_font_size = 18.0
                else:
                    inferred_font_size = 12.0

            raw_blocks.append(
                DoclingBlock(
                    text=item.text,
                    font_size=inferred_font_size,
                    bbox=bbox,
                    page_number=page_no,
                    label=label_str,
                )
            )

    cleaned_blocks = []
    for b in raw_blocks:
        if b.bbox != (0, 0, 0, 0):
            if b.bbox[1] < 20 or b.bbox[3] > 822:
                continue
        cleaned_blocks.append(b)

    return cleaned_blocks
