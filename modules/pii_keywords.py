"""
Medical Keywords for PII Masking.
"""

MEDICAL_KEYWORDS = [
    # General Fertility
    "fertility", "infertility", "sterile", "sterility", "conceive", "conception",
    "pregnant", "pregnancy", "miscarriage", "abortion", "baby", "birth",
    "ivf", "iui", "icsi", "art", "assisted reproduction", "fetus", "embryo",
    
    # Female Health
    "period", "menstruation", "menstrual", "bleeding", "ovulation", "ovary", "ovarian",
    "uterus", "uterine", "fallopian", "tube", "egg", "oocyte", "follicle",
    "pcos", "pcod", "endometriosis", "fibroid", "cyst", "polycystic",
    "vaginal", "vagina", "cervix", "cervical", "discharge", "mucus",
    
    # Male Health
    "sperm", "semen", "count", "motility", "morphology", "testis", "testicle",
    "erection", "ejaculation", "erectile", "scrotum",
    
    # Hormones
    "hormone", "fsh", "lh", "amh", "progesterone", "estrogen", "testosterone",
    "thyroid", "tsh", "prolactin",
    
    # Procedures / Medical
    "scan", "ultrasound", "injection", "test", "biopsy", "laparoscopy",
    "hysteroscopy", "medication", "pill", "tablet", "dosage", "doctor",
    "gynecologist", "treatment", "clinic", "hospital", "cost", "price",
    
    # Symptoms
    "pain", "cramp", "nausea", "vomiting", "headache", "bloating", "swelling",
    "weight gain", "weight loss", "hair fall", "acne"
]

import re

# Pre-compiled single-pass regex for detection (used by security.py)
_SORTED_KEYWORDS = sorted(MEDICAL_KEYWORDS, key=len, reverse=True)
MEDICAL_KEYWORDS_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(w) for w in _SORTED_KEYWORDS) + r")\b",
    re.IGNORECASE,
)

# Individual pre-compiled patterns for substitution (keyed by keyword)
MEDICAL_KEYWORD_PATTERNS = {
    word: re.compile(r"\b" + re.escape(word) + r"\b", re.IGNORECASE)
    for word in _SORTED_KEYWORDS
}
