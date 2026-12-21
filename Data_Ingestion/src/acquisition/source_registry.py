from typing import Dict, List, Optional
from urllib.parse import urlparse
from supabase import Client
from src.acquisition.db_helpers import get_supabase_client
from src.models.acquisition import SourceRegistryEntry, get_auto_approve_min_trust


DEFAULT_SOURCES_SEED: List[Dict] = [
    {
        "organization": "WHO",
        "source_type": "international",
        "base_url": "https://www.who.int",
        "allowed_domains": ["who.int", "www.who.int"],
        "trust_score": 10,
        "allowed_topics": [],
        "crawl_strategy": "topic_index",
        "discovery_endpoint": "https://www.who.int/health-topics",
        "rate_limit_rpm": 10,
    },
    {
        "organization": "CDC",
        "source_type": "govt",
        "base_url": "https://www.cdc.gov",
        "allowed_domains": ["cdc.gov", "www.cdc.gov"],
        "trust_score": 10,
        "allowed_topics": [],
        "crawl_strategy": "topic_index",
        "discovery_endpoint": "https://www.cdc.gov/reproductive-health",
        "rate_limit_rpm": 10,
    },
    {
        "organization": "NIH",
        "source_type": "govt",
        "base_url": "https://www.nichd.nih.gov",
        "allowed_domains": ["nih.gov", "www.nichd.nih.gov", "ncbi.nlm.nih.gov"],
        "trust_score": 10,
        "allowed_topics": [],
        "crawl_strategy": "topic_index",
        "discovery_endpoint": "https://www.nichd.nih.gov/health/topics",
        "rate_limit_rpm": 10,
    },
    {
        "organization": "NHS",
        "source_type": "govt",
        "base_url": "https://www.nhs.uk",
        "allowed_domains": ["nhs.uk", "www.nhs.uk"],
        "trust_score": 9,
        "allowed_topics": [],
        "crawl_strategy": "topic_index",
        "discovery_endpoint": "https://www.nhs.uk/search/results",
        "rate_limit_rpm": 12,
    },
    {
        "organization": "MedlinePlus",
        "source_type": "medical_reference",
        "base_url": "https://medlineplus.gov",
        "allowed_domains": ["medlineplus.gov", "www.medlineplus.gov", "wsearch.nlm.nih.gov"],
        "trust_score": 9,
        "allowed_topics": [],
        "crawl_strategy": "api",
        "discovery_endpoint": "https://wsearch.nlm.nih.gov/ws/query",
        "rate_limit_rpm": 20,
    },
    {
        "organization": "Mayo Clinic",
        "source_type": "clinic",
        "base_url": "https://www.mayoclinic.org",
        "allowed_domains": ["mayoclinic.org", "www.mayoclinic.org"],
        "trust_score": 8,
        "allowed_topics": [],
        "crawl_strategy": "manual_url",
        "discovery_endpoint": None,
        "rate_limit_rpm": 8,
    },
    {
        "organization": "Wikipedia",
        "source_type": "encyclopedia",
        "base_url": "https://en.wikipedia.org",
        "allowed_domains": ["en.wikipedia.org", "wikipedia.org"],
        "trust_score": 5,
        "allowed_topics": [],
        "crawl_strategy": "api",
        "discovery_endpoint": "https://en.wikipedia.org/w/api.php",
        "rate_limit_rpm": 20,
    },
]


def _normalize_host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower().strip()
    return host[4:] if host.startswith("www.") else host


class SourceRegistryService:
    """Component 2: Manages whitelisted medical sources and domain trust verification."""

    TABLE = "opdesk_sakhi_source_registry"

    def __init__(self, supabase_client: Optional[Client] = None):
        self.supabase = supabase_client or get_supabase_client()

    def seed_defaults(self, sources: Optional[List[Dict]] = None) -> List[SourceRegistryEntry]:
        """Upsert approved source whitelist idempotently."""
        items = [SourceRegistryEntry(**src) for src in (sources or DEFAULT_SOURCES_SEED)]
        if not self.supabase:
            return items

        payload = [
            {
                "organization": item.organization,
                "source_type": item.source_type,
                "base_url": item.base_url,
                "allowed_domains": item.allowed_domains,
                "trust_score": item.trust_score,
                "allowed_topics": item.allowed_topics,
                "crawl_strategy": item.crawl_strategy,
                "discovery_endpoint": item.discovery_endpoint,
                "rate_limit_rpm": item.rate_limit_rpm,
                "is_active": item.is_active,
            }
            for item in items
        ]
        response = (
            self.supabase.table(self.TABLE)
            .upsert(payload, on_conflict="organization")
            .execute()
        )
        return [SourceRegistryEntry(**row) for row in (response.data or [])]

    def list_active(self, min_trust_score: int = 1) -> List[SourceRegistryEntry]:
        """List active whitelisted sources ordered by trust_score descending."""
        if not self.supabase:
            items = [SourceRegistryEntry(**s) for s in DEFAULT_SOURCES_SEED]
            return sorted(
                [s for s in items if s.is_active and s.trust_score >= min_trust_score],
                key=lambda s: (-s.trust_score, s.organization),
            )

        response = (
            self.supabase.table(self.TABLE)
            .select("*")
            .eq("is_active", True)
            .gte("trust_score", min_trust_score)
            .order("trust_score", desc=True)
            .execute()
        )
        return [SourceRegistryEntry(**row) for row in (response.data or [])]

    def match_url(
        self,
        url: str,
        topic: Optional[str] = None,
        sources: Optional[List[SourceRegistryEntry]] = None,
    ) -> Optional[SourceRegistryEntry]:
        """Return matching SourceRegistryEntry if URL domain & topic are permitted."""
        host = _normalize_host(url)
        if not host:
            return None

        active_sources = sources if sources is not None else self.list_active()
        topic_norm = (topic or "").strip().lower()

        for src in active_sources:
            allowed_hosts = {_normalize_host(f"https://{d}") for d in src.allowed_domains}
            domain_match = any(host == dom or host.endswith(f".{dom}") for dom in allowed_hosts if dom)
            if not domain_match:
                continue

            if src.allowed_topics and topic_norm:
                allowed_lower = {t.lower() for t in src.allowed_topics}
                if topic_norm not in allowed_lower:
                    continue
            return src
        return None

    @staticmethod
    def is_auto_approvable(trust_score: int) -> bool:
        """Trust-gated auto-approve policy when no human clinician reviewer is present."""
        return trust_score >= get_auto_approve_min_trust()
