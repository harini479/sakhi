-- 1. Add new columns for the RESS model
ALTER TABLE knowledge_nodes ADD COLUMN IF NOT EXISTS search_text TEXT;
ALTER TABLE knowledge_nodes ADD COLUMN IF NOT EXISTS display_text TEXT;

-- 2. Update the GIN index for Lane B (Keyword Search)
-- We now index both the Question (search_text) and the Answer (display_text)
DROP INDEX IF EXISTS idx_knowledge_nodes_content_tsvector;

CREATE INDEX idx_knowledge_nodes_hybrid_search ON knowledge_nodes USING GIN (
    (
        to_tsvector('english', COALESCE(search_text, '')) || 
        to_tsvector('english', COALESCE(content, '')) || 
        to_tsvector('english', COALESCE(display_text, ''))
    )
);

-- 3. Update the Keyword Match RPC to search across both fields
CREATE OR REPLACE FUNCTION match_knowledge_nodes_keyword(
    query_text TEXT,
    match_count INT DEFAULT 5
)
RETURNS TABLE (
    node_id UUID,
    parent_id UUID,
    node_level TEXT,
    title TEXT,
    content TEXT,
    search_text TEXT,
    display_text TEXT,
    metadata JSONB,
    rank REAL
)
LANGUAGE sql
STABLE
SECURITY DEFINER
AS $$
    SELECT
        node_id,
        parent_id,
        node_level,
        title,
        content,
        search_text,
        display_text,
        metadata,
        ts_rank_cd(
            (to_tsvector('english', COALESCE(search_text, '')) || 
             to_tsvector('english', COALESCE(content, '')) || 
             to_tsvector('english', COALESCE(display_text, ''))),
            websearch_to_tsquery('english', query_text)
        ) AS rank
    FROM knowledge_nodes
    WHERE 
        (to_tsvector('english', COALESCE(search_text, '')) || 
         to_tsvector('english', COALESCE(content, '')) || 
         to_tsvector('english', COALESCE(display_text, ''))) @@ websearch_to_tsquery('english', query_text)
    ORDER BY rank DESC
    LIMIT match_count;
$$;

-- 4. Update the Semantic Match RPC to return the new columns
CREATE OR REPLACE FUNCTION match_knowledge_nodes_vector(
    query_embedding VECTOR(1536),
    match_threshold FLOAT,
    match_count INT
)
RETURNS TABLE (
    node_id UUID,
    parent_id UUID,
    node_level TEXT,
    title TEXT,
    content TEXT,
    search_text TEXT,
    display_text TEXT,
    metadata JSONB,
    similarity FLOAT
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT
        k.node_id,
        k.parent_id,
        k.node_level,
        k.title,
        k.content,
        k.search_text,
        k.display_text,
        k.metadata,
        1 - (k.embedding <=> query_embedding) AS similarity
    FROM knowledge_nodes k
    WHERE 1 - (k.embedding <=> query_embedding) > match_threshold
    ORDER BY similarity DESC
    LIMIT match_count;
END;
$$;
