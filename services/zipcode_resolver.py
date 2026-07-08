import re
from typing import Optional

def resolve_zipcode(message_text: str, phone_number: str) -> Optional[str]:
    """
    Resolves a zipcode from message text or phone number.
    Valid Indian pincodes are 6 digits and do not start with 0.
    """
    if message_text and isinstance(message_text, str):
        match = re.search(r'\b[1-9]\d{5}\b', message_text)
        if match:
            return match.group(0)
    return None
