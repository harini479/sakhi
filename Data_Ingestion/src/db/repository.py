import os
from typing import List
from supabase import create_client, Client
from src.models.schema import KnowledgeNode, HIERARCHY_LEVELS

class Repository:
    """
    Step 9 Execution: Handles saving exactly to the Supabase (PostgreSQL via HTTP).
    """
    def __init__(self, url: str = None, key: str = None):
        self.url = url or os.getenv("SUPABASE_URL")
        # Check for both naming conventions
        self.key = key or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY")
        
        if not self.url or not self.key:
            return

        self.supabase: Client = create_client(self.url, self.key) if self.url and self.key else None

    def save_nodes_batch(self, nodes: List[KnowledgeNode]) -> bool:
        """
        Dumps the fully built and validated Tree struct into Supabase.
        Processes in batches of 200 for stable VPS/Hostinger persistence.
        Returns True on success, False if any batch fails.
        """
        if not hasattr(self, 'supabase') or not self.supabase:
            print("[Repository] ❌ ERROR: SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY missing in .env.")
            return False

        # Sort nodes by level to maintain parent-child integrity
        sorted_nodes = sorted(nodes, key=lambda n: HIERARCHY_LEVELS[n.node_level])
        
        BATCH_SIZE = 200
        total_nodes = len(sorted_nodes)
        success_count = 0
        
        print(f"\n[Repository] Starting stable batch upsert for {total_nodes} nodes (Batch Size: {BATCH_SIZE})")

        for i in range(0, total_nodes, BATCH_SIZE):
            batch = sorted_nodes[i:i + BATCH_SIZE]
            batch_data = []
            
            for n in batch:
                batch_data.append({
                    "node_id": str(n.node_id),
                    "parent_id": str(n.parent_id) if n.parent_id else None,
                    "node_level": n.node_level,
                    "title": n.title,
                    "content": n.content,
                    "question": n.question,
                    "search_text": n.search_text,
                    "display_text": n.display_text,
                    "questions": n.questions,
                    "embedding": n.embedding,
                    "order_index": n.order_index,
                    "metadata": n.metadata
                })

            try:
                # Upsert current batch targeting the unique (parent_id, order_index)
                response = self.supabase.table("sakhi_knowledge_nodes")\
                    .upsert(batch_data, on_conflict="parent_id,order_index")\
                    .execute()
                
                success_count += len(response.data)
                print(f"   [Repository] Batch {i//BATCH_SIZE + 1}/{(total_nodes-1)//BATCH_SIZE + 1} successful ({len(response.data)} nodes sealed).")
                
            except Exception as e:
                print(f"   [Repository] ❌ Error in batch {i//BATCH_SIZE + 1}: {e}")
                return False # Stop on first failure to avoid orphan nodes

        print(f"[Repository] ✅ Final Summary: {success_count}/{total_nodes} nodes successfully committed to Supabase.")
        return True
