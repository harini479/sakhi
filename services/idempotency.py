import time
import logging
from typing import Optional
from collections import OrderedDict

logger = logging.getLogger(__name__)

# Bounded in-memory LRU cache with TTL (no Redis needed)
class IdempotencyManager:
    def __init__(self, ttl_seconds: int = 300, max_entries: int = 10000):
        self.ttl = ttl_seconds
        self.max_entries = max_entries
        self._cache: OrderedDict[str, float] = OrderedDict()

    def is_duplicate_and_record(self, key: Optional[str]) -> bool:
        """
        Atomically checks if a key (e.g., WhatsApp message ID) was recently processed.
        Returns True if duplicate (should be dropped/ignored), False if new.
        """
        if not key:
            return False

        now = time.time()
        self._cleanup(now)

        if key in self._cache:
            timestamp = self._cache[key]
            if now - timestamp < self.ttl:
                logger.warning(f"[IDEMPOTENCY] Dropping duplicate webhook for key: {key}")
                return True
            else:
                # Expired
                del self._cache[key]

        # Evict oldest if full
        if len(self._cache) >= self.max_entries:
            self._cache.popitem(last=False)

        self._cache[key] = now
        return False

    def _cleanup(self, now: float):
        # Prune expired keys lazily
        keys_to_delete = []
        for k, ts in list(self._cache.items())[:50]:  # Check first batch
            if now - ts > self.ttl:
                keys_to_delete.append(k)
            else:
                break
        for k in keys_to_delete:
            del self._cache[k]

_idempotency_manager = IdempotencyManager()

def check_and_record_message_id(message_id: Optional[str]) -> bool:
    """Returns True if the message_id is a duplicate and should be skipped."""
    return _idempotency_manager.is_duplicate_and_record(message_id)
