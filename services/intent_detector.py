import re
from typing import Dict, Any, List

MEDICAL_KEYWORDS = [
    "hospital", "hospitals", "doctor", "doctors", "clinic", "clinics", 
    "medical", "health centre", "health center", "physician", "specialist", 
    "nearby hospital", "emergency", "urgent care", "nursing home", "dispensary", 
    "gynecologist", "gynaecologist", "obstetrician", "pediatrician", 
    "fertility clinic", "ivf center", "ivf centre", "ivf"
]

def detect_medical_intent(text: str) -> Dict[str, Any]:
    if not text or not isinstance(text, str):
        return {"isMedical": False, "matchedKeywords": []}
    
    pattern = r'\b(' + '|'.join(map(re.escape, MEDICAL_KEYWORDS)) + r')\b'
    matches = re.findall(pattern, text, flags=re.IGNORECASE)
    
    if matches:
        unique_matches = list(set([m.lower() for m in matches]))
        return {"isMedical": True, "matchedKeywords": unique_matches}
    
    return {"isMedical": False, "matchedKeywords": []}
