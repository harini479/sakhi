-- 
-- Sakhi Knowledge Nodes: Definitive RESS Schema
-- Targets Question-Centric Vector Search & Hybrid Keyword Search
-- 
CREATE TABLE IF NOT EXISTS public.sakhi_knowledge_nodes (
  node_id uuid NOT NULL DEFAULT gen_random_uuid (),
  parent_id uuid NULL,
  node_level TEXT NOT NULL,
  title TEXT NULL,
  content TEXT NULL,
  question TEXT NULL,
  questions TEXT[] NULL,
  search_text TEXT NULL,
  display_text TEXT NULL,
  embedding public.vector NULL,
  metadata jsonb NULL DEFAULT '{}'::jsonb,
  order_index INTEGER NULL DEFAULT 0,
  created_at TIMESTAMP WITH TIME ZONE NULL DEFAULT NOW(),
  updated_at TIMESTAMP WITH TIME ZONE NULL DEFAULT NOW(),
  CONSTRAINT sakhi_knowledge_nodes_pkey PRIMARY KEY (node_id),
  CONSTRAINT unique_parent_order UNIQUE (parent_id, order_index),
  CONSTRAINT sakhi_knowledge_nodes_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES sakhi_knowledge_nodes (node_id) ON DELETE CASCADE
) TABLESPACE pg_default;

-- HNSW Vector Index for Semantic Question-based Search
CREATE INDEX IF NOT EXISTS idx_sakhi_nodes_embedding_hnsw 
ON public.sakhi_knowledge_nodes USING hnsw (embedding vector_cosine_ops)
WITH (m = '16', ef_construction = '64') TABLESPACE pg_default;

-- GIN Index for Fast Keyword Search (Hybrid Lane B)
CREATE INDEX IF NOT EXISTS idx_sakhi_nodes_title_gin ON public.sakhi_knowledge_nodes USING gin (
  to_tsvector(
    'english'::regconfig,
    (
      (
        (
          (COALESCE(title, ''::text) || ' '::text) || COALESCE(content, ''::text)
        ) || ' '::text
      ) || COALESCE(question, ''::text)
    )
  )
) TABLESPACE pg_default;
