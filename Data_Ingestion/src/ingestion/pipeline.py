import os
import sys
from typing import Any, Dict, List, Optional
from dotenv import load_dotenv

from src.db.repository import Repository
from src.ingestion.chunker_and_grafting import Chunker
from src.ingestion.embedder import Embedder
from src.ingestion.enricher import Enricher
from src.ingestion.hierarchy_builder import HierarchyManager, infer_heading_level
from src.ingestion.normalizer import HeadingNormalizer, build_materialized_path
from src.ingestion.parser import parse_and_clean_document, parse_raw_document
from src.ingestion.validator import Validator
from src.models.acquisition import RawDocument
from src.models.schema import DoclingBlock, KnowledgeNode

# Load configuration from Whatsapp_backend/.env
main_folder = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../"))
env_path = os.path.join(main_folder, ".env")
if os.path.exists(env_path):
    load_dotenv(env_path)


class Orchestrator:
    """
    Component 7: Structural RAG Ingestion Pipeline (Stage A + Stage B).
    Processes local files or RawDocument captures into validated KnowledgeNodes.
    """

    def __init__(
        self,
        enricher: Optional[Enricher] = None,
        embedder: Optional[Embedder] = None,
        validator: Optional[Validator] = None,
        repo: Optional[Repository] = None,
        normalizer: Optional[HeadingNormalizer] = None,
    ):
        self.nodes: List[KnowledgeNode] = []
        self.hierarchy = HierarchyManager()
        self.chunker = Chunker()
        self.normalizer = normalizer or HeadingNormalizer()
        self.enricher = enricher or Enricher()
        self.embedder = embedder or Embedder()
        self.validator = validator or Validator()
        self.repo = repo or Repository()

    def _reset_state(self) -> None:
        self.nodes = []
        self.hierarchy = HierarchyManager()
        self.chunker = Chunker()

    def _process_blocks(
        self,
        blocks: List[DoclingBlock],
        provenance: Optional[Dict[str, Any]] = None,
        persist: bool = True,
    ) -> List[KnowledgeNode]:
        self._reset_state()
        prov = provenance or {}

        for block in blocks:
            inferred_level = infer_heading_level(block.font_size, block.label)

            if inferred_level != "text":
                flush_nodes = self.chunker.flush_section(self.hierarchy, provenance=prov)
                self.nodes.extend(flush_nodes)

                parent_id, virtual_nodes = self.hierarchy.ensure_hierarchy_path(inferred_level)
                for vn in virtual_nodes:
                    self.chunker._apply_provenance(vn, prov, self.hierarchy)
                self.nodes.extend(virtual_nodes)

                canonical_title, original_title, was_normalized = self.normalizer.normalize(block.text)
                lvl_num = {"h1": 1, "h2": 2, "h3": 3}.get(inferred_level, 3)
                path_parts = ([prov["journey_stage"]] if prov.get("journey_stage") else []) + [
                    self.hierarchy.active_parents[i].title
                    for i in range(1, lvl_num)
                    if i in self.hierarchy.active_parents
                    and not self.hierarchy.active_parents[i].metadata.get("is_virtual")
                ] + [canonical_title]

                h_node = KnowledgeNode(
                    parent_id=parent_id,
                    node_level=inferred_level,
                    title=canonical_title[:200],
                    order_index=self.hierarchy.get_next_order(parent_id),
                    metadata={
                        "original_title": original_title[:200],
                        "normalized": was_normalized,
                    },
                    raw_doc_id=prov.get("raw_doc_id"),
                    journey_stage=prov.get("journey_stage"),
                    topic=prov.get("topic"),
                    source=prov.get("source"),
                    source_url=prov.get("source_url"),
                    trust_score=prov.get("trust_score"),
                    approval_status=prov.get("approval_status", "approved"),
                    path=build_materialized_path(path_parts),
                )
                self.nodes.append(h_node)
                self.hierarchy.register_heading(h_node)
            else:
                self.chunker.add_to_buffer(block.text)

        flush_nodes = self.chunker.flush_section(self.hierarchy, provenance=prov)
        self.nodes.extend(flush_nodes)

        self.nodes = self.enricher.enrich_nodes(self.nodes)
        self.nodes = self.embedder.embed_nodes(self.nodes)

        if not self.validator.validate_complete_set(self.nodes):
            print("[!] Pipeline aborted due to validation failure.")
            return []

        if persist:
            success = self.repo.save_nodes_batch(self.nodes)
            if not success:
                print("[Orchestrator] ❌ Failed to persist nodes.")
                return []

        return self.nodes

    def run(self, file_path: str, provenance: Optional[Dict[str, Any]] = None, persist: bool = True) -> List[KnowledgeNode]:
        print("=== Starting Antigravity Structural RAG Ingestion Pipeline ===")
        blocks = parse_and_clean_document(file_path)
        return self._process_blocks(blocks, provenance=provenance, persist=persist)

    def run_raw_document(self, raw_doc: RawDocument, persist: bool = True) -> List[KnowledgeNode]:
        """Ingest an approved RawDocument (Component 6 -> Component 7 -> Component 8)."""
        print(f"=== Ingesting RawDocument '{raw_doc.title}' ({raw_doc.source}, trust={raw_doc.trust_score}) ===")
        blocks = parse_raw_document(raw_doc)
        provenance = {
            "raw_doc_id": raw_doc.id,
            "journey_stage": raw_doc.journey_stage,
            "topic": raw_doc.topic,
            "source": raw_doc.source,
            "source_url": raw_doc.url,
            "trust_score": raw_doc.trust_score,
            "approval_status": "approved" if raw_doc.review_status == "approved" else "pending_review",
        }
        return self._process_blocks(blocks, provenance=provenance, persist=persist)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m src.ingestion.pipeline <path_to_document>")
        sys.exit(1)

    doc_path = sys.argv[1]
    pipeline = Orchestrator()
    pipeline.run(doc_path)
