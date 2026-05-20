from typing import List
from src.models.schema import DoclingBlock

def parse_and_clean_document(file_path: str) -> List[DoclingBlock]:
    """
    Step 1 & 2: Parses the document to extract text and physical layouts.
    Applies Semantic Normalization (discards text within 20px of top/bottom pages).
    """
    print(f"[Parser] Processing {file_path}...")
    
    import os
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    os.environ["HF_HUB_DISABLE_SYMLINKS"] = "1"
    from docling.document_converter import DocumentConverter
    
    print(f"[Parser] Processing {file_path} using live Docling...")
    
    # Actually run Docling against the PDF
    converter = DocumentConverter()
    result = converter.convert(file_path)
    document = result.document
    
    raw_blocks = []
    
    # Extract all text items reliably from Docling v2+
    text_items = getattr(document, 'texts', [])
    if not text_items:
        # Fallback if texts attribute isn't directly exposed
        text_items = [item for item in document.iterate_items() if hasattr(item, 'text')]
        
    print(f"[Parser] Docling extracted {len(tuple(text_items)) if hasattr(text_items, '__iter__') and not isinstance(text_items, list) else len(list(text_items))} text blocks.")
    
    # We must regenerate the iterator if we consumed it with len()
    text_items = getattr(document, 'texts', []) or [item for item in document.iterate_items() if hasattr(item, 'text')]

    for item in text_items:
        # Docling identifies different elements; we only care about text elements right now
        if hasattr(item, "text") and item.text:
            # Safely extract bounding boxes and page number from Docling's prov (provenance)
            bbox = (0, 0, 0, 0)
            page_no = 1
            
            if hasattr(item, "prov") and getattr(item, "prov", None):
                prov_list = item.prov
                if len(prov_list) > 0 and hasattr(prov_list[0], 'bbox'):
                    bbox_data = prov_list[0].bbox
                    # Extract bbox coordinates (depending on Docling's exact v2/v3 structure)
                    if hasattr(bbox_data, 'l'):
                        bbox = (bbox_data.l, bbox_data.t, bbox_data.r, bbox_data.b)
                    page_no = getattr(prov_list[0], 'page_no', 1)

            label_str = str(getattr(item, 'label', 'text')).lower()

            # We infer font size from bounding box height (Bottom Y - Top Y)
            inferred_font_size = abs(bbox[3] - bbox[1])
            
            # SAFETY CATCH: If docling lumps a massive paragraph into one Bbox, the total height will be huge (impersonating an H1).
            # If the text is long (> 120 chars), we mathematically force it down to body text.
            if len(item.text) > 120:
                inferred_font_size = 12.0
            
            # DOCX Fallback: Word docs don't have physical coordinates, so we fake the font size based on Docling's native label
            if inferred_font_size == 0:
                if 'title' in label_str:
                    inferred_font_size = 22.0
                elif 'section_header' in label_str or 'heading' in label_str:
                    inferred_font_size = 18.0
                else:
                    inferred_font_size = 12.0
            
            b = DoclingBlock(
                text=item.text,
                font_size=inferred_font_size,
                bbox=bbox,
                page_number=page_no,
                label=label_str
            )
            raw_blocks.append(b)
    
    cleaned_blocks = []
    for b in raw_blocks:
        # Rule: Discard headers/footers based on bounding box Y-coords (Assuming max A4 height of 842)
        # (Bypass the noise filter if it's a DOCX with no physical coordinates)
        if b.bbox != (0, 0, 0, 0):
            if b.bbox[1] < 20 or b.bbox[3] > 822:
                # print(f"[Cleaner] Discarding noise: '{b.text[:50]}'")
                continue
        cleaned_blocks.append(b)
        
    return cleaned_blocks
