from typing import List
import numpy as np
from src.models.schema import HIERARCHY_LEVELS, KnowledgeNode


class Validator:
    """
    Component 7 Stage B Module C: Antigravity Guard (The Validator).
    Mandatory 6-gate process before database commit, updated for RESS section nodes.
    """

    def __init__(self, redundancy_threshold: float = 0.95, require_provenance: bool = False, require_embeddings: bool = False):
        self.redundancy_threshold = redundancy_threshold
        self.require_provenance = require_provenance
        self.require_embeddings = require_embeddings

    def validate_complete_set(self, nodes: List[KnowledgeNode]) -> bool:
        """Execute all 6 validation gates."""
        print("\n--- [Antigravity Guard] Starting 6-Gate Validation ---")

        gates = [
            self._gate_content_presence,
            self._gate_orphan_detection,
            self._gate_level_consistency,
            self._gate_circular_references,
            self._gate_tree_integrity,
            self._gate_redundancy_check,
        ]

        for gate in gates:
            if not gate(nodes):
                print(f"[!] Critical Failure: {gate.__name__} failed.")
                return False

        print("✔️ All 6 Gates Passed. Tree is physically and semantically valid.")
        return True

    def _gate_content_presence(self, nodes: List[KnowledgeNode]) -> bool:
        for n in nodes:
            if n.node_level in ("section", "content"):
                if not n.content or not n.content.strip():
                    print(f"   [!] Empty Content in Node: {n.title}")
                    return False
                if self.require_provenance and (not n.source or not n.topic):
                    print(f"   [!] Missing Provenance (source/topic) in Node: {n.title}")
                    return False
                if self.require_embeddings and n.node_level == "section" and not n.embedding:
                    print(f"   [!] Missing Vector Embedding in Section Node: {n.title}")
                    return False
        return True

    def _gate_orphan_detection(self, nodes: List[KnowledgeNode]) -> bool:
        node_ids = {n.node_id for n in nodes}
        for n in nodes:
            if n.parent_id and n.parent_id not in node_ids:
                print(f"   [!] Orphan Node Found: {n.title} (Parent ID: {n.parent_id})")
                return False
        return True

    def _gate_level_consistency(self, nodes: List[KnowledgeNode]) -> bool:
        node_map = {n.node_id: n for n in nodes}
        for n in nodes:
            if n.parent_id:
                parent = node_map.get(n.parent_id)
                if parent:
                    p_lvl = HIERARCHY_LEVELS[parent.node_level]
                    c_lvl = HIERARCHY_LEVELS[n.node_level]
                    if c_lvl <= p_lvl:
                        print(f"   [!] Level Inconsistency: Parent '{parent.node_level}' cannot have child '{n.node_level}'")
                        return False
        return True

    def _gate_circular_references(self, nodes: List[KnowledgeNode]) -> bool:
        node_map = {n.node_id: n for n in nodes}
        for n in nodes:
            path = set()
            curr = n
            while curr.parent_id:
                if curr.node_id in path:
                    print(f"   [!] Circular Reference Found at node: {n.title}")
                    return False
                path.add(curr.node_id)
                curr = node_map.get(curr.parent_id)
                if not curr:
                    break
        return True

    def _gate_tree_integrity(self, nodes: List[KnowledgeNode]) -> bool:
        """Ensure H1 -> H2 -> H3 -> Section spine is gapless for both section and content nodes."""
        node_map = {n.node_id: n for n in nodes}
        for n in nodes:
            if n.node_level == "content":
                required = ["section", "h3", "h2", "h1"]
            elif n.node_level == "section":
                required = ["h3", "h2", "h1"]
            else:
                continue

            curr = node_map.get(n.parent_id)
            while curr and required:
                if curr.node_level == required[0]:
                    required.pop(0)
                curr = node_map.get(curr.parent_id)
            if required:
                print(f"   [!] Tree Gap Found: Node {n.title} is missing spine levels: {required}")
                return False
        return True

    def _gate_redundancy_check(self, nodes: List[KnowledgeNode]) -> bool:
        """Check for semantic duplicates across embedded section/content nodes."""
        target_nodes = [
            n for n in nodes if n.node_level in ("section", "content") and n.embedding
        ]
        if len(target_nodes) < 2:
            return True

        embeddings = np.array([n.embedding for n in target_nodes], dtype=float)
        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1.0, norms)
        normalized = embeddings / norms
        sim_matrix = np.dot(normalized, normalized.T)

        dupes = np.where(sim_matrix > self.redundancy_threshold)
        for i, j in zip(*dupes):
            if i < j:
                print(f"   [!] High Redundancy ({sim_matrix[i, j]:.2f}):")
                print(f"       1: {(target_nodes[i].content or '')[:50]}...")
                print(f"       2: {(target_nodes[j].content or '')[:50]}...")
                return False
        return True
