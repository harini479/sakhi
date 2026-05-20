import uuid
from typing import List, Tuple
from src.models.schema import KnowledgeNode
from src.ingestion.hierarchy_builder import HierarchyManager

try:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
except ImportError:
    class RecursiveCharacterTextSplitter:
        def __init__(self, chunk_size=200, chunk_overlap=0, length_function=len):
            self.chunk_size = chunk_size
        def split_text(self, text: str) -> List[str]:
            words = text.split()
            return [" ".join(words[i:i+self.chunk_size]) for i in range(0, len(words), self.chunk_size)]

class Chunker:
    def __init__(self):
        self.holding_pen_buffer: List[str] = []
        self.CHILD_TOKEN_LIMIT = 200
        
    def add_to_buffer(self, text: str):
        self.holding_pen_buffer.append(text)
        
    def flush_section(self, hierarchy: HierarchyManager) -> List[KnowledgeNode]:
        """
        Step 5 & 7 & 8: Compiles paragraphs into 800-token Parents ('section'),
        slices into 200-token chunks ('content'), and prepends DNA paths.
        """
        if not self.holding_pen_buffer:
            return []
            
        new_nodes = []
        full_text = " ".join(self.holding_pen_buffer)
        
        # Ensure path for the Synthesis 'section' node exists
        parent_id, virtual_nodes = hierarchy.ensure_hierarchy_path('section')
        new_nodes.extend(virtual_nodes)
        
        # DNA Prefix construction (Breadcrumbs)
        dna_path_parts = []
        for i in range(1, 4):  # h1 -> h2 -> h3
            node = hierarchy.active_parents.get(i)
            if node and not node.metadata.get("is_virtual"):
                dna_path_parts.append(node.title)
        dna_prefix = " > ".join(dna_path_parts) if dna_path_parts else "General Documentation"

        # Title is 100 char synthesis
        synthesis_title = full_text[:100].strip() + ("..." if len(full_text) > 100 else "")
        
        section_node = KnowledgeNode(
            parent_id=parent_id,
            node_level='section',
            title=f"Synthesis: {synthesis_title}",
            metadata={"is_synthesis": True, "type": "800_token_parent", "breadcrumbs": dna_prefix},
            content=full_text,
            display_text=full_text, # For the new RESS model
            order_index=hierarchy.get_next_order(parent_id)
        )
        hierarchy.register_heading(section_node)
        new_nodes.append(section_node)
        print(f"\n[Tree Builder] Created Section Node: '{section_node.title}' (Preserving full 800-token unit)")
        
        # Slicing into 200-token chunks is now REMOVED to maintain Section integrity
        # according to the new Question-Centric RAG plan.
            
        # Empty buffer
        self.holding_pen_buffer = []
        return new_nodes
