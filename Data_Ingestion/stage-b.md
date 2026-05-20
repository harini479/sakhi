
## 🏗️ Technical Design Document: Stage B (Intelligence & Persistence)

### 1. System Overview
The goal of Stage B is to transform the physical Stage A tree into a production-ready Semantic dataset. This involves three core workflows:
1.  **Enriched Ingestion:** Using LLMs to generate contextual follow-up questions for Section Nodes.
2.  **Semantic Embedding:** Vectorizing the enriched context using `text-embedding-3-small`.
3.  **Antigravity Guard (Validation):** A strict, 6-point structural and semantic check before database persistence.

---

### 2. Module Specifications

#### **Module A: Contextual Metadata Enricher**
Processes the raw Section Nodes to generate contextual anchors.
*   **Targeting:** Exactly 3 follow-up questions generated *only* for nodes where `node_level = 'section'`.
*   **Constraints:** Questions must be strictly answerable by the current text.
*   **Storage:** Stored as a simple `JSONB` array within the Section Node. No pre-assigned `node_id` targets are included at this stage.

#### **Module B: Embedding Worker**
Selective vectorization for high-precision leaf retrieval.
*   **Targeting:** Embeddings are generated **only** for `node_level = 'content'` (the 200-token child chunks).
*   **String Construction:** `"{Breadcrumbs} | {Title} | {Content}"`. (Follow-up questions are stored as JSONB metadata but are **not** included in the vector string).
*   **Model:** `text-embedding-3-small` (dimension 1536).
*   **Worker:** Operates via **Async Batching** for maximum throughput.

#### **Module C: Antigravity Guard (The Validator)**
A mandatory 6-gate process that must pass before the `Repository` allows a database commit.

| Gate | Validation Rule |
| :--- | :--- |
| **Redundant Data** | Cosine similarity check between internal chunks to ensure no duplicated text shards. |
| **Circular References** | Graph traversal to ensure no `parent_id` creates a cycle. |
| **Orphan Detection** | Ensures every node (except H1) has a valid `parent_id` pointing to an existing memory object. |
| **Level Consistency** | Checks that parents always possess a higher hierarchy weight than their children (e.g., H1 cannot be a child of an H3). |
| **Tree Integrity** | Ensures the "Spine" (H1->H2->H3) is gapless, verifying the work of Virtual Nodes. |
| **Content Presence** | Strictly enforces that `section` and `content` nodes have non-null, non-empty content strings. |

---

### 3. Database Specification (Supabase)
*   **Integrity:** Unique constraint on `(order_index + parent_id)` to enable stable **Upsert logic**.
*   **Vector Engine:** HNSW Index on the `embedding` column for ultra-fast RAG retrieval.
*   **Check Constraints:** Rigid `node_level` array constraint `['h1', 'h2', 'h3', 'section', 'content']`.

---

### 4. Implementation Roadmap (SDLC Tasks)
1.  **[ ] Enrichment Agent:** Code the OpenAI integration for 3-question generation.
2.  **[ ] Embedding Batcher:** Implement the async vectorization worker.
3.  **[ ] Antigravity Guard:** Code the 6 validation classes for the pre-commit gate.
4.  **[ ] Supabase Inserter:** Finalize the bulk SQL upsert logic using `psycopg2` or `supabase-py`.

