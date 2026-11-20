import uuid
from typing import Dict, Optional, Tuple, List
from src.models.schema import KnowledgeNode, HIERARCHY_LEVELS, REVERSE_HIERARCHY

def infer_heading_level(font_size: float, label: str = "text") -> str:
    """
    Step 3: font size + label heuristic to detect H1-H3 reliably.
    Lowered thresholds to catch smaller subheadings common in clinical docs.
    """
    label = label.lower()
    
    # 1. Trust Docling's semantic label if it's explicit
    if 'paragraph' in label or 'text' in label or 'list_item' in label:
        return 'text'
        
    if 'title' in label:
        return 'h1'
    if 'section_header' in label or 'heading' in label:
        if font_size > 17: return 'h1'
        if font_size > 13.5: return 'h2'
        return 'h3'

    # 2. Font Size Fallbacks (Strictly for items larger than 12pt)
    if font_size >= 18.0:
        return 'h1'
    elif 14.5 <= font_size < 18.0:
        return 'h2'
    elif 13.0 <= font_size < 14.5:
        return 'h3'
    else:
        return 'text'    # Standard 10-12pt body text

class HierarchyManager:
    def __init__(self):
        self.active_parents: Dict[int, KnowledgeNode] = {}
        self.sibling_order: Dict[str, int] = {} # parent_id -> next_index
        
    def get_next_order(self, parent_id: uuid.UUID | None) -> int:
        pid_str = str(parent_id) if parent_id else "root"
        idx = self.sibling_order.get(pid_str, 0)
        self.sibling_order[pid_str] = idx + 1
        return idx
        
    def _create_virtual_node(self, target_level: str, parent: Optional[KnowledgeNode]) -> KnowledgeNode:
        v_node = KnowledgeNode(
            parent_id=parent.node_id if parent else None,
            node_level=target_level,
            title=f"Virtual {target_level.capitalize()}",
            metadata={"is_virtual": True, "generated_for_gap": True},
            order_index=self.get_next_order(parent.node_id if parent else None)
        )
        level_idx = HIERARCHY_LEVELS[target_level]
        self.active_parents[level_idx] = v_node
        print(f"[Architect] Inserted Virtual '{target_level}' Node to patch gap.")
        return v_node

    def ensure_hierarchy_path(self, target_level: str) -> Tuple[Optional[uuid.UUID], List[KnowledgeNode]]:
        """
        Walks up the spine. If missing, auto-creates Virtual Synthesis Nodes.
        Returns the parent UUID mapped, and any newly generated virtual nodes.
        """
        new_nodes = []
        target_idx = HIERARCHY_LEVELS[target_level]
        
        parent_idx = target_idx - 1
        while parent_idx > 0 and parent_idx not in self.active_parents:
            parent_idx -= 1
            
        parent_node = self.active_parents.get(parent_idx)
        
        # Patch the tree forwards filling the empty layers until target_idx - 1
        for missing_idx in range(parent_idx + 1, target_idx):
            missing_level_name = REVERSE_HIERARCHY[missing_idx]
            parent_node = self._create_virtual_node(missing_level_name, parent_node)
            new_nodes.append(parent_node)
            
        return parent_node.node_id if parent_node else None, new_nodes

    def register_heading(self, node: KnowledgeNode):
        """
        Registers a new explicit heading (e.g. course, module, topic).
        Wipes out any child paths that are now stale.
        """
        lvl_idx = HIERARCHY_LEVELS[node.node_level]
        self.active_parents[lvl_idx] = node
        
        for i in range(lvl_idx + 1, 6):
            if i in self.active_parents:
                del self.active_parents[i]
