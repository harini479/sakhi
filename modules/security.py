import asyncio
import base64
import hashlib
import logging
import os
import re

from cryptography.fernet import Fernet
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from modules.pii_keywords import MEDICAL_KEYWORDS_PATTERN, MEDICAL_KEYWORD_PATTERNS, _SORTED_KEYWORDS
from supabase_client import async_supabase_insert, async_supabase_select, async_supabase_update


logger = logging.getLogger(__name__)


ENV_MASTER_KEY = os.getenv("CHAT_MASTER_KEY")
if ENV_MASTER_KEY:
    try:
        MASTER_KEY = bytes.fromhex(ENV_MASTER_KEY) if len(ENV_MASTER_KEY) == 64 else ENV_MASTER_KEY.encode()
    except ValueError:
        MASTER_KEY = ENV_MASTER_KEY.encode()
else:
    logger.warning("CHAT_MASTER_KEY not found. Using a temporary key; encrypted data will not survive restart.")
    MASTER_KEY = os.urandom(32)


def derive_user_key(user_id: str) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=user_id.encode(),
        info=b"chat_encryption",
        backend=default_backend(),
    ).derive(MASTER_KEY)


def encrypt_message(user_id: str, text: str) -> dict:
    try:
        if not text:
            return {"ciphertext": "", "nonce": ""}

        key = derive_user_key(user_id)
        aes = AESGCM(key)
        nonce = os.urandom(12)
        cipher_bytes = aes.encrypt(nonce, text.encode("utf-8"), None)
        return {
            "ciphertext": base64.b64encode(cipher_bytes).decode("utf-8"),
            "nonce": base64.b64encode(nonce).decode("utf-8"),
        }
    except Exception as exc:
        logger.error("Encryption failed for user %s: %s", user_id, exc)
        return {"error": "encryption_failed"}


def decrypt_message(user_id: str, payload: dict) -> str:
    try:
        if not payload or "ciphertext" not in payload or "nonce" not in payload:
            return "[Invalid Encrypted Payload]"
        if not payload["ciphertext"]:
            return ""

        key = derive_user_key(user_id)
        aes = AESGCM(key)
        nonce = base64.b64decode(payload["nonce"])
        cipher_bytes = base64.b64decode(payload["ciphertext"])
        plaintext_bytes = aes.decrypt(nonce, cipher_bytes, None)
        return plaintext_bytes.decode("utf-8")
    except Exception as exc:
        logger.error("Decryption failed for user %s: %s", user_id, exc)
        return "[Decryption Error]"


def _get_fernet() -> Fernet:
    secret = os.getenv("PII_SECRET_KEY")
    if not secret:
        logger.warning("PII_SECRET_KEY missing. Using insecure development key.")
        secret = "dev_static_secret_key_123_must_be_changed_in_prod"

    if len(secret) < 32:
        secret = secret + ("0" * (32 - len(secret)))

    if len(secret) != 44 or not secret.endswith("="):
        salt = b"sakhi_static_salt"
        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=100000)
        key = base64.urlsafe_b64encode(kdf.derive(secret.encode()))
    else:
        key = secret.encode()
    return Fernet(key)


def encrypt_val(text: str) -> str:
    if not text:
        return text
    return _get_fernet().encrypt(text.encode()).decode()


def decrypt_val(cipher: str) -> str:
    if not cipher:
        return cipher
    try:
        return _get_fernet().decrypt(cipher.encode()).decode()
    except Exception:
        return "[Error]"


def hash_val(val: str) -> str:
    return hashlib.sha256(val.lower().encode()).hexdigest()


class SecurityManager:
    def __init__(self):
        self.med_token_cache: dict[str, str] = {}
        self.med_reverse_cache: dict[str, str] = {}
        self.ephemeral_cache: dict[str, str] = {}
        self._user_name_cache: dict[str, str] = {}
        self._pii_index: dict[tuple[str, str], str] = {}
        self._med_dict_loaded = False
        self._med_load_lock = asyncio.Lock()
        self._pii_vault_available: bool | None = None

    async def ensure_global_dictionary_loaded(self) -> None:
        if self._med_dict_loaded:
            return
        async with self._med_load_lock:
            if self._med_dict_loaded:
                return
            try:
                rows = await async_supabase_select(
                    "sakhi_medical_dictionary",
                    select="id,token_key,term_hash,encrypted_term",
                )
                for row in rows or []:
                    token_key = row.get("token_key")
                    term_hash = row.get("term_hash")
                    if not token_key or not term_hash:
                        continue
                    self.med_token_cache[term_hash] = token_key
                    encrypted_term = row.get("encrypted_term")
                    if encrypted_term:
                        self.med_reverse_cache[token_key] = decrypt_val(encrypted_term)
            except Exception as exc:
                logger.warning("Failed to load medical dictionary asynchronously: %s", exc)
            finally:
                self._med_dict_loaded = True

    def mask_hybrid(self, text: str, user_id: str) -> str:
        if not text:
            return text
        masked = self._mask_medical_cached(text)
        return self._mask_identity_cached(masked, user_id)

    async def mask_hybrid_async(self, text: str, user_id: str) -> str:
        if not text:
            return text
        await self.ensure_global_dictionary_loaded()
        masked = await self._mask_medical_async(text)
        return await self._mask_identity_async(masked, user_id)

    def unmask_medical_only(self, text: str) -> str:
        if not text:
            return text
        result = text
        tokens = re.findall(r"(\{\{GMED_\d+\}\})", text)
        for token in set(tokens):
            if token in self.med_reverse_cache:
                result = result.replace(token, self.med_reverse_cache[token])
        return result

    def mask_name_direct(self, name: str, user_id: str) -> str:
        if not name or not user_id:
            return name
        token = self._build_pii_token(name, "PERSON")
        self.ephemeral_cache[token] = name
        self._pii_index[(user_id, hash_val(name))] = token
        return token

    async def mask_name_direct_async(self, name: str, user_id: str) -> str:
        if not name or not user_id:
            return name
        return await self._get_or_create_pii_token_async(name, "PERSON", user_id)

    def unmask_pii(self, text: str, user_id: str) -> str:
        if not text:
            return text
        result = self._normalize_tokens(text)
        for token in self._extract_pii_tokens(result):
            if token in self.ephemeral_cache:
                result = result.replace(token, self.ephemeral_cache[token])
        return result

    async def unmask_pii_async(self, text: str, user_id: str) -> str:
        if not text:
            return text

        result = self.unmask_pii(text, user_id)
        unresolved = [token for token in self._extract_pii_tokens(result) if token not in self.ephemeral_cache]
        if not unresolved or self._pii_vault_available is False:
            return result

        for token in unresolved:
            try:
                rows = await async_supabase_select(
                    "sakhi_pii_vault",
                    select="encrypted_value",
                    filters=f"user_id=eq.{user_id}&token_key=eq.{token}",
                )
                if rows:
                    real_value = decrypt_val(rows[0].get("encrypted_value"))
                    self.ephemeral_cache[token] = real_value
                    result = result.replace(token, real_value)
            except Exception as exc:
                self._mark_pii_vault_unavailable_if_missing(exc)
                logger.warning("Async unmask failed for token %s: %s", token, exc)
                if self._pii_vault_available is False:
                    return result

        if not self._extract_pii_tokens(result):
            return result

        try:
            rows = await async_supabase_select(
                "sakhi_pii_vault",
                select="token_key,encrypted_value",
                filters=f"user_id=eq.{user_id}",
            )
            for row in rows or []:
                token_key = row.get("token_key")
                encrypted_value = row.get("encrypted_value")
                if not token_key or not encrypted_value or token_key not in result:
                    continue
                real_value = decrypt_val(encrypted_value)
                self.ephemeral_cache[token_key] = real_value
                result = result.replace(token_key, real_value)
        except Exception as exc:
            self._mark_pii_vault_unavailable_if_missing(exc)
            logger.warning("Async fallback unmask failed for user %s: %s", user_id, exc)

        return result

    async def _mask_medical_async(self, text: str) -> str:
        if not MEDICAL_KEYWORDS_PATTERN.search(text):
            return text  # fast exit for non-medical messages
        masked = text
        for word in _SORTED_KEYWORDS:
            pattern = MEDICAL_KEYWORD_PATTERNS[word]
            if not pattern.search(masked):
                continue
            token = await self._get_or_create_global_token_async(word)
            masked = pattern.sub(token, masked)
        return masked

    def _mask_medical_cached(self, text: str) -> str:
        if not MEDICAL_KEYWORDS_PATTERN.search(text):
            return text
        masked = text
        for word in _SORTED_KEYWORDS:
            pattern = MEDICAL_KEYWORD_PATTERNS[word]
            if not pattern.search(masked):
                continue
            token = self.med_token_cache.get(hash_val(word))
            if token:
                masked = pattern.sub(token, masked)
        return masked

    async def _get_or_create_global_token_async(self, term: str) -> str:
        term_hash = hash_val(term)
        cached_token = self.med_token_cache.get(term_hash)
        if cached_token:
            return cached_token

        try:
            rows = await async_supabase_select(
                "sakhi_medical_dictionary",
                select="id,token_key,encrypted_term",
                filters=f"term_hash=eq.{term_hash}",
            )
            if rows:
                row = rows[0]
                token = row.get("token_key")
                row_id = row.get("id")
                if not token and row_id is not None:
                    token = f"{{{{GMED_{row_id}}}}}"
                    await async_supabase_update(
                        "sakhi_medical_dictionary",
                        f"id=eq.{row_id}",
                        {"token_key": token},
                    )
                if token:
                    self.med_token_cache[term_hash] = token
                    encrypted_term = row.get("encrypted_term")
                    self.med_reverse_cache[token] = decrypt_val(encrypted_term) if encrypted_term else term.lower()
                    return token
        except Exception as exc:
            logger.warning("Medical token lookup failed for %s: %s", term, exc)

        payload = {"term_hash": term_hash, "encrypted_term": encrypt_val(term.lower())}
        try:
            rows = await async_supabase_insert("sakhi_medical_dictionary", payload)
            if rows:
                row = rows[0] if isinstance(rows, list) else rows
                row_id = row.get("id")
                if row_id is not None:
                    token = f"{{{{GMED_{row_id}}}}}"
                    await async_supabase_update(
                        "sakhi_medical_dictionary",
                        f"id=eq.{row_id}",
                        {"token_key": token},
                    )
                    self.med_token_cache[term_hash] = token
                    self.med_reverse_cache[token] = term.lower()
                    return token
        except Exception as exc:
            logger.warning("Medical token create failed for %s: %s", term, exc)

        fallback_token = f"{{{{GMED_{term_hash[:8]}}}}}"
        self.med_token_cache[term_hash] = fallback_token
        self.med_reverse_cache[fallback_token] = term.lower()
        return fallback_token

    async def _mask_identity_async(self, text: str, user_id: str) -> str:
        masked = text
        real_name = await self._get_cached_user_name_async(user_id)
        if real_name and len(real_name.strip()) > 2:
            pattern = re.compile(re.escape(real_name), re.IGNORECASE)
            if pattern.search(masked):
                token = await self._get_or_create_pii_token_async(real_name, "PERSON", user_id)
                masked = pattern.sub(token, masked)

        patterns = [
            (r"(?:\+91[\-\s]?)?[6-9]\d{9}", "PHONE"),
            (r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", "EMAIL"),
            (r"(?i)(?:my name is|i am|iam|this is)\s+([a-zA-Z]+(?:\s[a-zA-Z]+)?)", "PERSON"),
        ]
        for regex, label in patterns:
            matches = list(re.finditer(regex, masked))
            replacements: dict[str, str] = {}
            for match in matches:
                value = match.group(1) if match.groups() else match.group(0)
                if value not in replacements:
                    replacements[value] = await self._get_or_create_pii_token_async(value, label, user_id)
            for value, token in replacements.items():
                masked = masked.replace(value, token)
        return masked

    def _mask_identity_cached(self, text: str, user_id: str) -> str:
        masked = text
        real_name = self._user_name_cache.get(user_id)
        if real_name and len(real_name.strip()) > 2:
            pattern = re.compile(re.escape(real_name), re.IGNORECASE)
            if pattern.search(masked):
                token = self.mask_name_direct(real_name, user_id)
                masked = pattern.sub(token, masked)

        patterns = [
            (r"(?:\+91[\-\s]?)?[6-9]\d{9}", "PHONE"),
            (r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", "EMAIL"),
            (r"(?i)(?:my name is|i am|iam|this is)\s+([a-zA-Z]+(?:\s[a-zA-Z]+)?)", "PERSON"),
        ]
        for regex, label in patterns:
            matches = list(re.finditer(regex, masked))
            replacements: dict[str, str] = {}
            for match in matches:
                value = match.group(1) if match.groups() else match.group(0)
                if value not in replacements:
                    token = self._build_pii_token(value, label)
                    self.ephemeral_cache[token] = value
                    self._pii_index[(user_id, hash_val(value))] = token
                    replacements[value] = token
            for value, token in replacements.items():
                masked = masked.replace(value, token)
        return masked

    async def _get_cached_user_name_async(self, user_id: str) -> str | None:
        if user_id in self._user_name_cache:
            return self._user_name_cache[user_id]
        try:
            rows = await async_supabase_select("sakhi_users", select="name", filters=f"user_id=eq.{user_id}")
            if rows:
                real_name = rows[0].get("name")
                if real_name:
                    self._user_name_cache[user_id] = real_name
                    return real_name
        except Exception as exc:
            logger.warning("Failed to prefetch user name for %s: %s", user_id, exc)
        return None

    async def _get_or_create_pii_token_async(self, value: str, label: str, user_id: str) -> str:
        value_hash = hash_val(value)
        index_key = (user_id, value_hash)
        cached_token = self._pii_index.get(index_key)
        if cached_token:
            self.ephemeral_cache[cached_token] = value
            return cached_token

        token = self._build_pii_token(value, label)
        self._pii_index[index_key] = token
        self.ephemeral_cache[token] = value

        if self._pii_vault_available is not False:
            try:
                rows = await async_supabase_select(
                    "sakhi_pii_vault",
                    select="token_key",
                    filters=f"user_id=eq.{user_id}&value_hash=eq.{value_hash}",
                )
                if rows:
                    token = rows[0].get("token_key")
                    if token:
                        self._pii_index[index_key] = token
                        self.ephemeral_cache[token] = value
                        return token
            except Exception as exc:
                self._mark_pii_vault_unavailable_if_missing(exc)
                logger.warning("PII token lookup failed for user %s: %s", user_id, exc)
                if self._pii_vault_available is False:
                    return token

        payload = {
            "user_id": user_id,
            "token_key": token,
            "value_hash": value_hash,
            "encrypted_value": encrypt_val(value),
            "entity_type": label,
        }
        if self._pii_vault_available is not False:
            try:
                await async_supabase_insert("sakhi_pii_vault", payload)
                self._pii_vault_available = True
            except Exception as exc:
                self._mark_pii_vault_unavailable_if_missing(exc)
                logger.warning("PII token insert failed for user %s: %s", user_id, exc)
        return token

    def _build_pii_token(self, value: str, label: str) -> str:
        return f"{{{{{label}_{hash_val(value)[:6]}}}}}"

    def _normalize_tokens(self, text: str) -> str:
        return re.sub(r"\{\{\s*([A-Z]+_[a-zA-Z0-9]+)\s*\}\}", r"{{\1}}", text)

    def _extract_pii_tokens(self, text: str) -> set[str]:
        all_tokens = set(re.findall(r"(\{\{[A-Z]+_[a-zA-Z0-9]+\}\})", text))
        return {token for token in all_tokens if not token.startswith("{{GMED_")}

    def _mark_pii_vault_unavailable_if_missing(self, exc: Exception) -> None:
        message = str(exc)
        if "public.sakhi_pii_vault" in message or "PGRST205" in message:
            self._pii_vault_available = False


_inst: SecurityManager | None = None


def get_security_manager() -> SecurityManager:
    global _inst
    if not _inst:
        _inst = SecurityManager()
    return _inst
