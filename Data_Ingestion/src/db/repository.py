import os
from typing import List
from supabase import Client, create_client
from src.models.schema import HIERARCHY_LEVELS, KnowledgeNode


class Repository:
    """
    Component 8 Persistence: Saves validated RESS KnowledgeNodes with provenance
    into opdesk_sakhi_knowledge_nodes on Supabase.
    """

    def __init__(self, url: str = None, key: str = None):
        self.url = url or os.getenv("SUPABASE_URL")
        self.key = key or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY")
        self.supabase: Client = create_client(self.url, self.key) if self.url and self.key else None

    def save_nodes_batch(self, nodes: List[KnowledgeNode]) -> bool:
        """
        Batch upsert validated nodes into opdesk_sakhi_knowledge_nodes ordered by hierarchy level.
        """
        if not self.supabase:
            print("[Repository] ❌ ERROR: SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY missing in .env.")
            return False

        sorted_nodes = sorted(nodes, key=lambda n: HIERARCHY_LEVELS[n.node_level])
        BATCH_SIZE = 200
        total_nodes = len(sorted_nodes)
        success_count = 0

        print(f"\n[Repository] Starting stable batch upsert for {total_nodes} nodes (Batch Size: {BATCH_SIZE})")

        for i in range(0, total_nodes, BATCH_SIZE):
            batch = sorted_nodes[i : i + BATCH_SIZE]
            batch_data = []

            for n in batch:
                batch_data.append(
                    {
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
                        "metadata": n.metadata,
                        "raw_doc_id": str(n.raw_doc_id) if n.raw_doc_id else None,
                        "journey_stage": n.journey_stage,
                        "topic": n.topic,
                        "source": n.source,
                        "source_url": n.source_url,
                        "trust_score": n.trust_score,
                        "path": n.path,
                        "keywords": n.keywords,
                        "medical_entities": n.medical_entities,
                        "approval_status": n.approval_status,
                    }
                )

            try:
                response = (
                    self.supabase.table("opdesk_sakhi_knowledge_nodes")
                    .upsert(batch_data, on_conflict="parent_id,order_index")
                    .execute()
                )
                success_count += len(response.data)
                print(
                    f"   [Repository] Batch {i // BATCH_SIZE + 1}/{(total_nodes - 1) // BATCH_SIZE + 1} "
                    f"successful ({len(response.data)} nodes sealed)."
                )
            except Exception as e:
                print(f"   [Repository] ❌ Error in batch {i // BATCH_SIZE + 1}: {e}")
                return False

        print(f"[Repository] ✅ Final Summary: {success_count}/{total_nodes} nodes committed to Supabase.")
        return True
