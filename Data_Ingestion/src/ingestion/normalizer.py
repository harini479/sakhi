import re
from typing import Dict, List, Tuple


# Canonical medical terminology synonym mapping (Stage A FR2 / Component 7)
DEFAULT_HEADING_SYNONYMS: Dict[str, str] = {
    "ivf treatment": "IVF",
    "ivf procedure": "IVF",
    "in vitro fertilization": "IVF",
    "in-vitro fertilization": "IVF",
    "test tube baby": "IVF",
    "test tube baby treatment": "IVF",
    "iui procedure": "IUI",
    "iui treatment": "IUI",
    "intrauterine insemination": "IUI",
    "intracytoplasmic sperm injection": "ICSI",
    "polycystic ovary syndrome": "PCOS",
    "polycystic ovarian syndrome": "PCOS",
    "pcod": "PCOS",
    "gestational diabetes mellitus": "Gestational Diabetes",
    "gdm": "Gestational Diabetes",
    "ovarian hyperstimulation syndrome": "OHSS",
    "vaginal bleeding in pregnancy": "Pregnancy Bleeding",
    "early pregnancy bleeding": "Pregnancy Bleeding",
    "bleeding during pregnancy": "Pregnancy Bleeding",
    "warning signs in pregnancy": "Emergency Symptoms",
    "pregnancy warning signs": "Emergency Symptoms",
    "male factor infertility": "Male Fertility",
    "male infertility": "Male Fertility",
}


def slugify_path_part(label: str) -> str:
    """Convert any heading/topic into an LTREE-safe identifier segment."""
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", (label or "general").strip().lower()).strip("_")
    return cleaned or "general"


def build_materialized_path(parts: List[str]) -> str:
    """Build deterministic dotted hierarchy path (e.g., pre_care.ivf.recovery)."""
    safe_parts = [slugify_path_part(p) for p in parts if p and str(p).strip()]
    return ".".join(safe_parts) if safe_parts else "general"


class HeadingNormalizer:
    """
    Normalizes variant medical heading titles into canonical terms while preserving original text.
    """

    def __init__(self, synonym_map: Dict[str, str] | None = None):
        self.synonym_map = {
            k.strip().lower(): v for k, v in (synonym_map or DEFAULT_HEADING_SYNONYMS).items()
        }

    def normalize(self, title: str) -> Tuple[str, str, bool]:
        """
        Return (canonical_title, original_title, was_normalized).
        """
        original = " ".join((title or "").split())
        if not original:
            return "Untitled Section", "", False

        lookup = re.sub(r"[:\-–—]+$", "", original).strip().lower()
        if lookup in self.synonym_map:
            return self.synonym_map[lookup], original, True

        # Substring/phrase normalization when heading contains a known synonym phrase
        for phrase, canonical in self.synonym_map.items():
            if re.search(rf"\b{re.escape(phrase)}\b", lookup):
                # Only replace exact/close title phrases rather than corrupting long sentences
                if len(lookup.split()) <= len(phrase.split()) + 2:
                    return canonical, original, True

        return original, original, False
