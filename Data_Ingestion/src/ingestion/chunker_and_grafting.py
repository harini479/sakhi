from typing import Any, Dict, List, Optional
from src.ingestion.hierarchy_builder import HierarchyManager
from src.ingestion.normalizer import build_materialized_path
from src.models.schema import KnowledgeNode


class Chunker:
    def __init__(self):
        self.holding_pen_buffer: List[str] = []
        self.CHILD_TOKEN_LIMIT = 200

    def add_to_buffer(self, text: str):
        if text and text.strip():
            self.holding_pen_buffer.append(text.strip())

    def flush_section(
        self,
        hierarchy: HierarchyManager,
        provenance: Optional[Dict[str, Any]] = None,
    ) -> List[KnowledgeNode]:
        """
        Compiles holding pen paragraphs into a consolidated RESS 'section' node,
        preserving parent DNA breadcrumbs, materialized path, and source provenance.
        """
        if not self.holding_pen_buffer:
            return []

        prov = provenance or {}
        new_nodes: List[KnowledgeNode] = []
        full_text = " ".join(self.holding_pen_buffer).strip()
        lower_full = full_text.lower()
        if not full_text or len(full_text) < 40 or lower_full in ("no links available", "find an expert"):
            self.holding_pen_buffer = []
            return []

        parent_id, virtual_nodes = hierarchy.ensure_hierarchy_path("section")
        for vn in virtual_nodes:
            self._apply_provenance(vn, prov, hierarchy)
        new_nodes.extend(virtual_nodes)

        dna_path_parts: List[str] = []
        for i in range(1, 4):  # h1 -> h2 -> h3
            node = hierarchy.active_parents.get(i)
            if node and not node.metadata.get("is_virtual"):
                dna_path_parts.append(node.title)
        dna_prefix = " > ".join(dna_path_parts) if dna_path_parts else (prov.get("topic") or "General Documentation")

        synthesis_title = full_text[:100].strip() + ("..." if len(full_text) > 100 else "")
        path_segments = ([prov["journey_stage"]] if prov.get("journey_stage") else []) + dna_path_parts

        section_node = KnowledgeNode(
            parent_id=parent_id,
            node_level="section",
            title=f"Synthesis: {synthesis_title}",
            metadata={"is_synthesis": True, "type": "ress_section", "breadcrumbs": dna_prefix},
            content=full_text,
            display_text=full_text,
            order_index=hierarchy.get_next_order(parent_id),
            raw_doc_id=prov.get("raw_doc_id"),
            journey_stage=prov.get("journey_stage"),
            topic=prov.get("topic"),
            source=prov.get("source"),
            source_url=prov.get("source_url"),
            trust_score=prov.get("trust_score"),
            approval_status=prov.get("approval_status", "approved"),
            path=build_materialized_path(path_segments),
        )
        hierarchy.register_heading(section_node)
        new_nodes.append(section_node)
        print(f"\n[Tree Builder] Created Section Node: '{section_node.title}'")

        self.holding_pen_buffer = []
        return new_nodes

    @staticmethod
    def _apply_provenance(
        node: KnowledgeNode,
        prov: Dict[str, Any],
        hierarchy: HierarchyManager,
    ) -> None:
        if not prov:
            return
        node.raw_doc_id = prov.get("raw_doc_id")
        node.journey_stage = prov.get("journey_stage")
        node.topic = prov.get("topic")
        node.source = prov.get("source")
        node.source_url = prov.get("source_url")
        node.trust_score = prov.get("trust_score")
        node.approval_status = prov.get("approval_status", "approved")
        parts = ([prov["journey_stage"]] if prov.get("journey_stage") else []) + [
            hierarchy.active_parents[i].title
            for i in range(1, 4)
            if i in hierarchy.active_parents and not hierarchy.active_parents[i].metadata.get("is_virtual")
        ]
        if parts:
            node.path = build_materialized_path(parts)
