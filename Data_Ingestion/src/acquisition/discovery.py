import logging
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional
from urllib.parse import parse_qs, quote_plus, urljoin, urlparse
import httpx
from bs4 import BeautifulSoup
from supabase import Client

from src.acquisition.db_helpers import get_supabase_client
from src.acquisition.source_registry import SourceRegistryService
from src.models.acquisition import CandidateDocument, CurriculumEntry, SourceRegistryEntry

logger = logging.getLogger(__name__)


def _canonicalize_url(base_url: str, href: str) -> str:
    """Resolve relative links and unwrap NHS/search click-redirect wrappers."""
    full_url = urljoin(base_url, href.strip())
    parsed = urlparse(full_url)
    if parsed.path.rstrip("/") == "/search/click":
        target = parse_qs(parsed.query).get("url", [])
        if target and target[0]:
            return urljoin(base_url, target[0])
    return full_url


def _infer_file_type(url: str) -> str:
    lower = url.lower().split("?")[0]
    if lower.endswith(".pdf"):
        return "pdf"
    if lower.endswith(".xml"):
        return "xml"
    if lower.endswith(".docx"):
        return "docx"
    return "html"


def _is_search_or_index_url(url: str) -> bool:
    """Reject search-result pagination or hub-index URLs so only real article pages are kept."""
    lower = url.lower()
    if any(seg in lower for seg in ("/search/results", "/search?", "?q=", "&q=", "&page=", "?page=")):
        return True
    return False


class SourceDiscoveryEngine:
    """
    Component 3: Zero-key & registry-bounded source discovery engine.
    Finds authoritative candidate URLs per curriculum topic using official APIs / topic indexes.
    """

    TABLE = "opdesk_sakhi_candidate_documents"
    DEFAULT_HEADERS = {
        "User-Agent": "SakhiMedicalAcquisitionBot/1.0 (https://janmasethu.in; healthcare-education-rag)"
    }

    def __init__(
        self,
        supabase_client: Optional[Client] = None,
        registry: Optional[SourceRegistryService] = None,
        http_client: Optional[httpx.Client] = None,
    ):
        self.supabase = supabase_client or get_supabase_client()
        self.registry = registry or SourceRegistryService(self.supabase)
        self.http_client = http_client

    def _get_http(self) -> httpx.Client:
        if self.http_client:
            return self.http_client
        return httpx.Client(timeout=15.0, headers=self.DEFAULT_HEADERS, follow_redirects=True)

    def discover_medlineplus(
        self,
        curriculum: CurriculumEntry,
        source: SourceRegistryEntry,
        limit: int = 5,
    ) -> List[CandidateDocument]:
        """Use official NIH MedlinePlus Health Topics Web Service XML API (no key required)."""
        term = f"{curriculum.topic} {curriculum.sub_topic}".strip()
        api_url = f"https://wsearch.nlm.nih.gov/ws/query?db=healthTopics&term={quote_plus(term)}&retmax={limit}"
        candidates: List[CandidateDocument] = []

        own_client = self.http_client is None
        client = self._get_http()
        try:
            resp = client.get(api_url)
            resp.raise_for_status()
            root = ET.fromstring(resp.text)
            for doc in root.findall(".//document"):
                url = doc.attrib.get("url", "").strip()
                if not url or not self.registry.match_url(url, curriculum.topic, [source]):
                    continue
                title_el = doc.find("./content[@name='title']")
                title = (
                    "".join(title_el.itertext()).strip()
                    if title_el is not None
                    else f"{source.organization}: {curriculum.topic}"
                )
                # Ensure topic relevance in title/MeSH/summary so tangential mentions (e.g. Cerebral Palsy) are excluded
                mesh_text = " ".join(
                    "".join(el.itertext()) for el in doc.findall("./content[@name='mesh']")
                )
                alt_text = " ".join(
                    "".join(el.itertext()) for el in doc.findall("./content[@name='altTitle']")
                )
                relevance_haystack = f"{title} {mesh_text} {alt_text}".lower()
                topic_tokens = [
                    tok.lower() for tok in f"{curriculum.topic} {curriculum.sub_topic}".split() if len(tok) > 2
                ]
                fertility_hints = ("fertility", "infertility", "reproductive", "ivf", "pregnant", "pregnancy", "ovulation", "pcos", "gestational", "breastfeed", "postpartum", "embryo", "sperm")
                if topic_tokens and not (
                    any(tok in relevance_haystack for tok in topic_tokens)
                    or any(hint in relevance_haystack for hint in fertility_hints)
                ):
                    continue
                candidates.append(
                    CandidateDocument(
                        curriculum_id=curriculum.id,
                        source_id=source.id,
                        journey_stage=curriculum.journey_stage,
                        topic=curriculum.topic,
                        sub_topic=curriculum.sub_topic,
                        url=url,
                        title=title[:300],
                        discovery_query=term,
                        discovery_method="medlineplus_api",
                        file_type=_infer_file_type(url),
                        trust_score=source.trust_score,
                    )
                )
        except Exception as exc:
            logger.warning(f"[Discovery] MedlinePlus lookup failed for '{term}': {exc}")
        finally:
            if own_client:
                client.close()
        return candidates[:limit]

    def discover_wikipedia(
        self,
        curriculum: CurriculumEntry,
        source: SourceRegistryEntry,
        limit: int = 3,
    ) -> List[CandidateDocument]:
        """Query English Wikipedia opensearch/query API for fallback candidates."""
        term = f"{curriculum.topic} {curriculum.sub_topic}".strip()
        api_url = (
            "https://en.wikipedia.org/w/api.php"
            f"?action=query&list=search&srsearch={quote_plus(term)}&srlimit={limit}&format=json"
        )
        candidates: List[CandidateDocument] = []

        own_client = self.http_client is None
        client = self._get_http()
        try:
            resp = client.get(api_url)
            resp.raise_for_status()
            hits = resp.json().get("query", {}).get("search", [])
            for hit in hits:
                title = hit.get("title", "").strip()
                if not title:
                    continue
                page_url = f"https://en.wikipedia.org/wiki/{quote_plus(title.replace(' ', '_'))}"
                if not self.registry.match_url(page_url, curriculum.topic, [source]):
                    continue
                candidates.append(
                    CandidateDocument(
                        curriculum_id=curriculum.id,
                        source_id=source.id,
                        journey_stage=curriculum.journey_stage,
                        topic=curriculum.topic,
                        sub_topic=curriculum.sub_topic,
                        url=page_url,
                        title=title[:300],
                        discovery_query=term,
                        discovery_method="wikipedia_api",
                        file_type="html",
                        trust_score=source.trust_score,
                    )
                )
        except Exception as exc:
            logger.warning(f"[Discovery] Wikipedia lookup failed for '{term}': {exc}")
        finally:
            if own_client:
                client.close()
        return candidates[:limit]

    def discover_topic_index(
        self,
        curriculum: CurriculumEntry,
        source: SourceRegistryEntry,
        limit: int = 5,
    ) -> List[CandidateDocument]:
        """Scan an approved source's discovery_endpoint HTML page for matching topic links."""
        if not source.discovery_endpoint:
            return []

        keywords = [
            tok.lower()
            for tok in f"{curriculum.topic} {curriculum.sub_topic}".split()
            if len(tok) > 2
        ]
        if not keywords:
            return []

        candidates: List[CandidateDocument] = []
        seen_urls = set()

        own_client = self.http_client is None
        client = self._get_http()
        try:
            target_url = source.discovery_endpoint
            if "{query}" in target_url:
                target_url = target_url.replace("{query}", quote_plus(curriculum.topic))
            elif source.organization == "NHS" and "search/results" in target_url:
                target_url = f"{target_url}?q={quote_plus(curriculum.topic)}"

            resp = client.get(target_url)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")

            for anchor in soup.find_all("a", href=True):
                href = _canonicalize_url(source.base_url, anchor["href"])
                text = " ".join(anchor.get_text(" ", strip=True).split())
                if not href or href in seen_urls or len(text) < 4:
                    continue
                if href.rstrip("/") == target_url.rstrip("/") or _is_search_or_index_url(href):
                    continue

                haystack = f"{text} {href}".lower()
                if not all(k in haystack for k in keywords[:2]):
                    continue
                if not self.registry.match_url(href, curriculum.topic, [source]):
                    continue

                seen_urls.add(href)
                candidates.append(
                    CandidateDocument(
                        curriculum_id=curriculum.id,
                        source_id=source.id,
                        journey_stage=curriculum.journey_stage,
                        topic=curriculum.topic,
                        sub_topic=curriculum.sub_topic,
                        url=href,
                        title=text[:300],
                        discovery_query=curriculum.topic,
                        discovery_method="topic_index",
                        file_type=_infer_file_type(href),
                        trust_score=source.trust_score,
                    )
                )
                if len(candidates) >= limit:
                    break
        except Exception as exc:
            logger.warning(f"[Discovery] Topic index failed for {source.organization} / '{curriculum.topic}': {exc}")
        finally:
            if own_client:
                client.close()
        return candidates

    def discover_for_topic(
        self,
        curriculum: CurriculumEntry,
        min_trust_score: int = 8,
        per_source_limit: int = 3,
        save: bool = True,
    ) -> List[CandidateDocument]:
        """Run bounded discovery across approved sources for one curriculum entry."""
        sources = self.registry.list_active(min_trust_score=min_trust_score)
        discovered: List[CandidateDocument] = []
        seen_urls = set()

        for src in sources:
            if src.crawl_strategy == "manual_url":
                continue
            if src.organization.lower() == "medlineplus":
                batch = self.discover_medlineplus(curriculum, src, limit=per_source_limit)
            elif src.organization.lower() == "wikipedia":
                batch = self.discover_wikipedia(curriculum, src, limit=per_source_limit)
            else:
                batch = self.discover_topic_index(curriculum, src, limit=per_source_limit)

            for item in batch:
                if item.url not in seen_urls:
                    seen_urls.add(item.url)
                    discovered.append(item)

        if save and discovered and self.supabase:
            self.save_candidates(discovered)
        return discovered

    def register_manual_url(
        self,
        curriculum: CurriculumEntry,
        url: str,
        title: str,
        save: bool = True,
    ) -> CandidateDocument:
        """Validate and register an operator-curated authoritative URL."""
        matched = self.registry.match_url(url, curriculum.topic)
        if not matched:
            raise ValueError(f"URL domain not permitted in source_registry: {url}")

        candidate = CandidateDocument(
            curriculum_id=curriculum.id,
            source_id=matched.id,
            journey_stage=curriculum.journey_stage,
            topic=curriculum.topic,
            sub_topic=curriculum.sub_topic,
            url=url.strip(),
            title=title.strip()[:300],
            discovery_query=curriculum.topic,
            discovery_method="manual_url",
            file_type=_infer_file_type(url),
            trust_score=matched.trust_score,
        )
        if save and self.supabase:
            self.save_candidates([candidate])
        return candidate

    def save_candidates(self, candidates: List[CandidateDocument]) -> List[CandidateDocument]:
        """Persist candidate URLs idempotently into opdesk_sakhi_candidate_documents."""
        if not self.supabase or not candidates:
            return candidates

        payload = [
            {
                "curriculum_id": str(c.curriculum_id) if c.curriculum_id else None,
                "source_id": str(c.source_id) if c.source_id else None,
                "journey_stage": c.journey_stage,
                "topic": c.topic,
                "sub_topic": c.sub_topic,
                "url": c.url,
                "title": c.title,
                "discovery_query": c.discovery_query,
                "discovery_method": c.discovery_method,
                "file_type": c.file_type,
                "trust_score": c.trust_score,
                "status": c.status,
            }
            for c in candidates
        ]
        response = (
            self.supabase.table(self.TABLE)
            .upsert(payload, on_conflict="url")
            .execute()
        )
        return [CandidateDocument(**row) for row in (response.data or [])]

    def list_pending_for_curriculum(
        self, curriculum_id: str, limit: int = 5
    ) -> List[CandidateDocument]:
        """Return discovered candidates for a missing curriculum item ordered by trust_score."""
        if not self.supabase:
            return []
        response = (
            self.supabase.table(self.TABLE)
            .select("*")
            .eq("curriculum_id", str(curriculum_id))
            .eq("status", "discovered")
            .order("trust_score", desc=True)
            .limit(limit)
            .execute()
        )
        return [CandidateDocument(**row) for row in (response.data or [])]
