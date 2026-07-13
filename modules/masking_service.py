import re
import uuid

class MaskingService:
    def __init__(self):
        self.mapping = {}
        
        # High-speed regex matchers
        self.phone_pattern = re.compile(r'\b(?:\+91[\-\s]?)?[6-9]\d{9}\b')
        self.email_pattern = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b')
        self.pan_pattern = re.compile(r'\b[A-Z]{5}[0-9]{4}[A-Z]{1}\b')
        self.aadhaar_pattern = re.compile(r'\b\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b')

    def _replace_with_token(self, match, token_prefix):
        raw_value = match.group(0)
        # Check if we already mapped this value to avoid duplicating tokens for same value
        for token, val in self.mapping.items():
            if val == raw_value:
                return token
        
        token = f"<{token_prefix}_{uuid.uuid4().hex[:6].upper()}>"
        self.mapping[token] = raw_value
        return token

    def mask(self, text: str) -> str:
        """
        Dynamically intercepts incoming user text to replace PII with deterministic tokens.
        """
        if not text:
            return text
            
        masked_text = text
        masked_text = self.email_pattern.sub(lambda m: self._replace_with_token(m, "EMAIL"), masked_text)
        masked_text = self.pan_pattern.sub(lambda m: self._replace_with_token(m, "PAN"), masked_text)
        masked_text = self.aadhaar_pattern.sub(lambda m: self._replace_with_token(m, "AADHAAR"), masked_text)
        masked_text = self.phone_pattern.sub(lambda m: self._replace_with_token(m, "PHONE"), masked_text)
        
        return masked_text

    def unmask(self, text: str) -> str:
        """
        Reverses the tokens back to original PII using the lookup map.
        """
        if not text:
            return text
            
        unmasked_text = text
        for token, raw_value in self.mapping.items():
            unmasked_text = unmasked_text.replace(token, raw_value)
            
        return unmasked_text
