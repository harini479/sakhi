import os
import hmac
import hashlib
import base64
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dotenv import load_dotenv
import logging

logger = logging.getLogger(__name__)

load_dotenv()

CHAT_MASTER_KEY = os.getenv("CHAT_MASTER_KEY")
PII_SECRET_KEY = os.getenv("PII_SECRET_KEY")

def _get_aes_key() -> bytes:
    if not CHAT_MASTER_KEY:
        return b"default_dev_key_32_bytes_long___"
    
    try:
        # Try to parse as hex if it's a hex string
        # We need exactly 32 bytes for AES-256
        key = bytes.fromhex(CHAT_MASTER_KEY[:64]) if len(CHAT_MASTER_KEY) >= 64 else bytes.fromhex(CHAT_MASTER_KEY)
        if len(key) >= 32:
            return key[:32]
        return key.ljust(32, b'\0')
    except ValueError:
        pass
    
    try:
        key = base64.b64decode(CHAT_MASTER_KEY)
        if len(key) >= 32:
            return key[:32]
        return key.ljust(32, b'\0')
    except Exception:
        pass
        
    return CHAT_MASTER_KEY.encode('utf-8')[:32].ljust(32, b'\0')

class CryptoEngine:
    _aes_key = _get_aes_key()
    
    @classmethod
    def encrypt_message(cls, plaintext: str) -> str:
        if not plaintext:
            return plaintext
            
        try:
            aesgcm = AESGCM(cls._aes_key)
            iv = os.urandom(12)
            ciphertext = aesgcm.encrypt(iv, plaintext.encode('utf-8'), None)
            
            # Prepend IV to ciphertext
            payload = iv + ciphertext
            return base64.b64encode(payload).decode('utf-8')
        except Exception as e:
            logger.error(f"Encryption failed: {e}")
            raise e

    @classmethod
    def decrypt_message(cls, encrypted_text: str) -> str:
        if not encrypted_text:
            return encrypted_text
            
        try:
            payload = base64.b64decode(encrypted_text.encode('utf-8'))
            if len(payload) < 12:
                return encrypted_text
                
            iv = payload[:12]
            ciphertext = payload[12:]
            aesgcm = AESGCM(cls._aes_key)
            plaintext = aesgcm.decrypt(iv, ciphertext, None)
            return plaintext.decode('utf-8')
        except Exception as e:
            return encrypted_text

    @classmethod
    def hash_phone_number(cls, phone_number: str) -> str:
        if not phone_number:
            return phone_number
            
        pepper = (PII_SECRET_KEY or "default_pepper_string").encode('utf-8')
        phone_bytes = phone_number.encode('utf-8')
        
        digest = hmac.new(pepper, phone_bytes, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).decode('utf-8').rstrip("=")
