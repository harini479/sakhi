import os
import sys
import uuid
from typing import List
from dotenv import load_dotenv
from src.models.schema import KnowledgeNode
from src.ingestion.parser import parse_and_clean_document
from src.ingestion.hierarchy_builder import HierarchyManager, infer_heading_level
from src.ingestion.enricher import Enricher
from src.ingestion.embedder import Embedder
from src.ingestion.validator import Validator
from src.ingestion.chunker_and_grafting import Chunker
from src.db.repository import Repository

# Load configuration from the MAIN project folder (Whatsapp_backend/.env)
# This allows you to manage keys in ONE place.
main_folder = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../"))
env_path = os.path.join(main_folder, ".env")
load_dotenv(env_path)

print(f"[Orchestrator] Loading configuration from: {env_path}")

class Orchestrator:
    """
    Step 9: Orchestrator Pipeline tying all constraints together.
    """
    def __init__(self):
        self.nodes: List[KnowledgeNode] = []
        self.hierarchy = HierarchyManager()
        self.chunker = Chunker()
        self.enricher = Enricher()
        self.embedder = Embedder()
        self.validator = Validator()
        self.repo = Repository()

    def run(self, file_path: str):
        print(f"=== Starting Antigravity Stage A Ingestion Pipeline ===")
        # Step 1 & 2
        blocks = parse_and_clean_document(file_path)
        
        # Main Processing Loop
        for block in blocks:
            inferred_level = infer_heading_level(block.font_size, block.label)
            
            if inferred_level != 'text':
                # Heading hit -> Flush previous content
                flush_nodes = self.chunker.flush_section(self.hierarchy)
                self.nodes.extend(flush_nodes)
                
                # Register new Hierarchy heading
                parent_id, virtual_nodes = self.hierarchy.ensure_hierarchy_path(inferred_level)
                self.nodes.extend(virtual_nodes)
                
                h_node = KnowledgeNode(
                    parent_id=parent_id,
                    node_level=inferred_level,
                    title=block.text.strip()[:200],
                    order_index=self.hierarchy.get_next_order(parent_id)
                )
                self.nodes.append(h_node)
                self.hierarchy.register_heading(h_node)
                print(f"[Orchestrator] Mapped [{inferred_level.upper()}] Header: '{h_node.title[:50]}...' (Order: {h_node.order_index})")
                
            else:
                # Body text -> Holding Pen
                self.chunker.add_to_buffer(block.text)
                
        # Final Document Flush
        flush_nodes = self.chunker.flush_section(self.hierarchy)
        self.nodes.extend(flush_nodes)

        # Step 7: Enrichment (Activating for Stage B)
        self.nodes = self.enricher.enrich_nodes(self.nodes)
        
        # Step 8: Embedding (Activating for Stage B)
        self.nodes = self.embedder.embed_nodes(self.nodes)
        
        # Step 9: Final Gatekeeper (The Antigravity Guard)
        if self.validator.validate_complete_set(self.nodes):
            print(f"\n[Orchestrator] Validation Passed. Attempting to save {len(self.nodes)} nodes...")
            success = self.repo.save_nodes_batch(self.nodes)
            if success:
                print(f"[Orchestrator] ✅ Successfully persisted {len(self.nodes)} nodes to Supabase.")
            else:
                print(f"[Orchestrator] ❌ Failed to persist nodes. Check the Repository error above.")
        else:
            print("[!] Pipeline aborted due to validation failure.")
        
        print("\n\n====== ANTIGRAVITY OUTPUT (First 5 Nodes) ======")
        for n in self.nodes[:5]:
            print(f"[{n.node_level.upper()}] {n.title}")
            if n.questions:
                print(f"    ↳ Extracted Questions: {n.questions}")

    # (Old _validate_tree removed and replaced by validator.py)



if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m src.ingestion.pipeline <path_to_document>")
        sys.exit(1)
        
    doc_path = sys.argv[1]
    
    pipeline = Orchestrator()
    pipeline.run(doc_path)
