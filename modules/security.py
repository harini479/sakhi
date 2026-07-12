import os
import base64
import logging
import hmac
import hashlib
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.backends import default_backend

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Load .env file explicitly to ensure we get the local key
from dotenv import load_dotenv
load_dotenv()

# Retrieve Master Key from Environment
ENV_MASTER_KEY = os.getenv("CHAT_MASTER_KEY")
if ENV_MASTER_KEY:
    try:
        # Support Hex string (64 chars) or raw string
        if len(ENV_MASTER_KEY) == 64:
             try:
                 MASTER_KEY = bytes.fromhex(ENV_MASTER_KEY)
             except ValueError:
                 MASTER_KEY = ENV_MASTER_KEY.encode()
        else:
             MASTER_KEY = ENV_MASTER_KEY.encode()
    except Exception:
        MASTER_KEY = ENV_MASTER_KEY.encode()
else:
    logger.warning("⚠️ CHAT_MASTER_KEY not found in .env! Using a temporary random key. ENCRYPTED DATA WILL BE LOST ON RESTART.")
    MASTER_KEY = os.urandom(32)

def derive_user_key(user_id: str) -> bytes:
    """
    Derive a unique 32-byte AES key for a specific user using HKDF.
    Info context is strictly b"chat".
    """
    if not user_id:
        raise ValueError("User ID required for key derivation")
        
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=user_id.encode(),
        info=b"chat", 
        backend=default_backend()
    ).derive(MASTER_KEY)

def encrypt_message(user_id: str, text: str) -> str:
    """
    Encrypts text using AES-GCM with a user-specific key.
    Prepends the 12-byte nonce to the ciphertext and returns a single Base64 string.
    """
    try:
        if not text:
            # Return empty string for empty input
            return ""

        key = derive_user_key(user_id)
        aes = AESGCM(key)
        nonce = os.urandom(12) # NIST recommended nonce size
        
        # Encrypt
        cipher_bytes = aes.encrypt(nonce, text.encode("utf-8"), None)
        
        # Prepend nonce to ciphertext
        combined_payload = nonce + cipher_bytes

        return base64.b64encode(combined_payload).decode("utf-8")
    except Exception as e:
        logger.error(f"Encryption failed for user {user_id}: {e}")
        raise e 

def decrypt_message(user_id: str, payload_b64: str) -> str:
    """
    Decrypts a base64 payload (nonce + ciphertext) using the user's key.
    Args:
        user_id: ID of the user.
        payload_b64: Base64 string containing nonce and ciphertext.
    Returns:
        str: Decrypted plaintext.
    """
    try:
        if not payload_b64:
            return ""

        key = derive_user_key(user_id)
        aes = AESGCM(key)
        
        combined_payload = base64.b64decode(payload_b64)
        if len(combined_payload) < 12:
             return "[Invalid Encrypted Payload]"

        nonce = combined_payload[:12]
        cipher_bytes = combined_payload[12:]
        
        plaintext_bytes = aes.decrypt(nonce, cipher_bytes, None)
        return plaintext_bytes.decode("utf-8")
        
    except Exception as e:
        logger.error(f"Decryption failed for user {user_id}: {e}")
        # Return error marker so UI knows something went wrong, but doesn't crash
        return "[Decryption Error]"

def blind_index_phone(phone_number: str) -> str:
    """
    Generate a non-reversible HMAC-SHA256 hash (blind index) of the phone number.
    """
    if not phone_number:
        return ""
        
    pepper = os.getenv("BLIND_INDEX_PEPPER", "default_secret_pepper").encode('utf-8')
    h = hmac.new(pepper, phone_number.encode('utf-8'), hashlib.sha256)
    return h.hexdigest()
