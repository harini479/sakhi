import logging
import os
import time
from typing import Dict, List, Optional, Tuple
import httpx
from bs4 import BeautifulSoup
from supabase import Client

from src.acquisition.db_helpers import get_supabase_client
from src.acquisition.raw_store import RawKnowledgeRepository, compute_content_hash
from src.acquisition.source_registry import SourceRegistryService
from src.models.acquisition import CandidateDocument, CoverageItem, RawDocument

logger = logging.getLogger(__name__)


def extract_clean_html_with_headings(html_text: str) -> Tuple[str, str]:
    """
    Strip scripts/nav/footer chrome and extract structured HTML preserving h1/h2/h3/p/li
    plus plain title so Component 7 can build an accurate knowledge hierarchy.
    """
    soup = BeautifulSoup(html_text, "html.parser")
    page_title = ""
    if soup.title and soup.title.string:
        page_title = soup.title.string.strip()

    for tag_name in ["script", "style", "nav", "footer", "header", "aside", "form", "noscript", "svg"]:
        for el in soup.find_all(tag_name):
            el.decompose()

    main_container = soup.find("main") or soup.find("article") or soup.body or soup
    kept_blocks: List[str] = []

    for node in main_container.find_all(["h1", "h2", "h3", "h4", "p", "li"]):
        # Skip nested paragraphs already inside li
        if node.name == "p" and node.find_parent("li") is not None:
            continue
        text = " ".join(node.get_text(" ", strip=True).split())
        if len(text) < 3:
            continue
        lower_text = text.lower()
        if lower_text.startswith(("page last reviewed:", "next review due:", "last updated:", "media last reviewed:")):
            continue
        if node.name in ("h1", "h2", "h3", "h4"):
            kept_blocks.append(f"<{node.name}>{text}</{node.name}>")
            if node.name == "h1" and not page_title:
                page_title = text
        else:
            kept_blocks.append(f"<p>{text}</p>")

    structured_html = "\n".join(kept_blocks)
    return page_title, structured_html


class TargetedCrawlingEngine:
    """
    Component 5: Fetches only documents required to close curriculum gaps from approved
    source_registry domains, respecting rate limits and deduplication.
    """

    CANDIDATE_TABLE = "opdesk_sakhi_candidate_documents"
    DEFAULT_HEADERS = {
        "User-Agent": "SakhiMedicalAcquisitionBot/1.0 (https://janmasethu.in; healthcare-education-rag)"
    }

    def __init__(
        self,
        supabase_client: Optional[Client] = None,
        registry: Optional[SourceRegistryService] = None,
        raw_store: Optional[RawKnowledgeRepository] = None,
        http_client: Optional[httpx.Client] = None,
        download_dir: Optional[str] = None,
    ):
        self.supabase = supabase_client or get_supabase_client()
        self.registry = registry or SourceRegistryService(self.supabase)
        self.raw_store = raw_store or RawKnowledgeRepository(self.supabase)
        self.http_client = http_client
        self._last_request_by_org: Dict[str, float] = {}

        if download_dir:
            self.download_dir = download_dir
        else:
            base = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../downloads"))
            self.download_dir = base

    def _respect_rate_limit(self, organization: str, rate_limit_rpm: int) -> None:
        min_interval = 60.0 / max(1, rate_limit_rpm)
        last_ts = self._last_request_by_org.get(organization)
        if last_ts is not None:
            elapsed = time.monotonic() - last_ts
            if elapsed < min_interval and self.http_client is None:
                time.sleep(min_interval - elapsed)
        self._last_request_by_org[organization] = time.monotonic()

    def _update_candidate_status(self, candidate_id: str, status: str) -> None:
        if not self.supabase:
            return
        (
            self.supabase.table(self.CANDIDATE_TABLE)
            .update({"status": status})
            .eq("id", str(candidate_id))
            .execute()
        )

    def fetch_candidate(self, candidate: CandidateDocument) -> Optional[RawDocument]:
        """Download one candidate URL if permitted by source_registry and store in RawKnowledgeRepository."""
        matched_source = self.registry.match_url(candidate.url, candidate.topic)
        if not matched_source:
            logger.warning(f"[Crawler] Blocked disallowed URL outside source_registry: {candidate.url}")
            self._update_candidate_status(str(candidate.id), "rejected")
            return None

        self._respect_rate_limit(matched_source.organization, matched_source.rate_limit_rpm)

        own_client = self.http_client is None
        client = self.http_client or httpx.Client(
            timeout=25.0, headers=self.DEFAULT_HEADERS, follow_redirects=True
        )
        try:
            resp = client.get(candidate.url)
            resp.raise_for_status()
            content_type = (resp.headers.get("content-type") or "").lower()

            if "pdf" in content_type or candidate.file_type == "pdf":
                os.makedirs(self.download_dir, exist_ok=True)
                digest = compute_content_hash("", raw_bytes=resp.content)
                blob_path = os.path.join(self.download_dir, f"{digest}.pdf")
                with open(blob_path, "wb") as fh:
                    fh.write(resp.content)

                raw_doc = self.raw_store.build_raw_document(
                    candidate=candidate,
                    source=matched_source.organization,
                    url=candidate.url,
                    title=candidate.title,
                    content=f"[BINARY_PDF_SAVED] {candidate.title}",
                    file_type="pdf",
                    trust_score=matched_source.trust_score,
                    journey_stage=candidate.journey_stage,
                    topic=candidate.topic,
                    sub_topic=candidate.sub_topic,
                    raw_blob_path=blob_path,
                    raw_bytes=resp.content,
                )
            elif "xml" in content_type or candidate.file_type == "xml":
                soup = BeautifulSoup(resp.text, "xml")
                text_body = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
                if len(text_body) < 80:
                    self._update_candidate_status(str(candidate.id), "rejected")
                    return None
                raw_doc = self.raw_store.build_raw_document(
                    candidate=candidate,
                    source=matched_source.organization,
                    url=candidate.url,
                    title=candidate.title,
                    content=text_body,
                    file_type="xml",
                    trust_score=matched_source.trust_score,
                    journey_stage=candidate.journey_stage,
                    topic=candidate.topic,
                    sub_topic=candidate.sub_topic,
                )
            else:
                extracted_title, structured_html = extract_clean_html_with_headings(resp.text)
                if len(structured_html.strip()) < 120:
                    logger.info(f"[Crawler] Skipping low-content page ({len(structured_html)} chars): {candidate.url}")
                    self._update_candidate_status(str(candidate.id), "rejected")
                    return None

                raw_doc = self.raw_store.build_raw_document(
                    candidate=candidate,
                    source=matched_source.organization,
                    url=candidate.url,
                    title=extracted_title or candidate.title,
                    content=structured_html,
                    file_type="html",
                    trust_score=matched_source.trust_score,
                    journey_stage=candidate.journey_stage,
                    topic=candidate.topic,
                    sub_topic=candidate.sub_topic,
                )

            saved = self.raw_store.save_raw_document(raw_doc)
            self._update_candidate_status(str(candidate.id), "fetched")
            return saved

        except Exception as exc:
            logger.error(f"[Crawler] Failed to fetch {candidate.url}: {exc}")
            self._update_candidate_status(str(candidate.id), "rejected")
            return None
        finally:
            if own_client:
                client.close()

    def crawl_for_gap(
        self,
        gap: CoverageItem,
        candidates: List[CandidateDocument],
    ) -> List[RawDocument]:
        """Crawl only up to gap.gap_count candidates for a single missing curriculum item."""
        if gap.gap_count <= 0 or not candidates:
            return []

        ordered = sorted(candidates, key=lambda c: -c.trust_score)
        fetched: List[RawDocument] = []
        for candidate in ordered:
            if len(fetched) >= gap.gap_count:
                break
            saved = self.fetch_candidate(candidate)
            if saved is not None:
                fetched.append(saved)
        return fetched
