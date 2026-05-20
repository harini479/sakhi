# Stage A Ingestion: Codebase Architecture & Workflow Plan

This document outlines the detailed plan for organizing the `Stage A` ingestion pipeline. It defines the exact files to be created, the specific isolated logic each file will contain, and how data flows through them from a raw PDF down to the Postgres database.

---

## 📂 Proposed Directory Structure

```text
src/
├── models/
│   └── schema.py                # Database and data structure definitions
├── ingestion/
│   ├── parser.py                # Document reading & physical layout extraction
│   ├── hierarchy_builder.py     # Logical tree inference & "virtual node" logic
│   ├── chunker_and_grafting.py  # 800-token grouping & 200-token splitting
│   └── pipeline.py              # The orchestrator tying the ingestion steps together
└── db/
    └── repository.py            # Postgres connection and insert logic
```

---

## 📄 File-by-File Breakdown & Purpose

### 1. `models/schema.py`
* **Purpose**: Defines the rigid shapes of data moving through the system. Acts as the single source of truth for all modules.
* **Logic Contained**:
  1. Definitions of the `sakhi_knowledge_nodes` structure (`uuid`, `parent_id`, `node_level`, `title`, etc.) matching the PostgreSQL schema.
  2. Enum validation ensuring `node_level` only ever equals `course`, `module`, `topic`, `section`, or `content`.
  3. `DoclingBlock` definition to standardize how visual text bounds (from the parser) look before they become actual database nodes.

### 2. `ingestion/parser.py` (The "Eyes" & "Cleaner")
* **Purpose**: Translates physical documents (PDFs) into raw text strings accompanied by font sizes and spatial coordinates.
* **Logic Contained**:
  1. **Docling Integration**: Initializes the DocumentConverter and scans PDFs to extract text bounding boxes.
  2. **Semantic Normalization**: Filtering logic to strip out "Noise". For example, mathematical checks discarding text if its Y-coordinate is within 20px of the page top/bottom (headers, footers, page numbers).
* **Output**: A clean, ordered list of text blocks with their metadata (font size, coordinates).

### 3. `ingestion/hierarchy_builder.py` (The "Architect")
* **Purpose**: Builds the logical hierarchy spine (Course -> Module -> Topic) based on font sizes and prevents structural gaps.
* **Logic Contained**:
  1. **Font-Size Threshold Map**: Rules translating font sizes into allowed heading tiers (e.g., >20pt = H1/`course`, 16-20pt = H2/`module`).
  2. **Virtual Node Synthesizer (FR3)**: Logic that detects if the document skips a level (e.g., jumps from H1 straight to paragraph text, skipping H2 and H3). It automatically generates placebo `module` and `topic` nodes to preserve the strict database schema.
  3. **Holding Pen State**: Manages a temporary buffer holding regular paragraph text until the next heading triggers a flush.
* **Output**: Fully mapped structural "Spine" Nodes (Levels 1 to 3) ready for the database.

### 4. `ingestion/chunker_and_grafting.py` (The "Slicer" & "Parent Maker")
* **Purpose**: Handles the "Antigravity" payload—grouping paragraphs under a heading, synthesizing a title, and slicing text into optimized RAG units.
* **Logic Contained**:
  1. **800-Token Parent Accumulation**: Pulls text strings from the "Holding Pen buffer" and groups them under an active H3 (`topic`).
  2. **Synthesis Node Creation**: Generates the `section` node (Level 4). Crafts its `title` from the parent contexts concatenated with the first 100 characters of the block.
  3. **Recursive Slicing**: Instantiates `RecursiveCharacterTextSplitter` to cut the 800-token block into four smaller 200-token chunks.
  4. **Save Path "DNA" Prefix**: Prepends the exact lineage (`Course > Module > Topic`) to the physical string of the 200-token chunk so it retains meaning.
* **Output**: The Synthesis `section` Parent Nodes, and the 200-token `content` Child Nodes (the leaves of the tree).

### 5. `db/repository.py` (The "Vault")
* **Purpose**: Safely persists the constructed Node Tree into PostgreSQL.
* **Logic Contained**:
  1. Postgres connection pooling.
  2. Batch insertion sequences for `sakhi_knowledge_nodes`.
  3. **Integrity Mechanisms**: Ensures nodes are inserted top-down (parents before children) so `parent_id` foreign keys don't trigger constraint errors.

### 6. `ingestion/pipeline.py` (The "Orchestrator")
* **Purpose**: The main execution script. It imports all modules above and runs the 9-Step Blueprint linearly.
* **Logic Contained**:
  1. Calls `parser.py` -> feeds output to `hierarchy_builder.py` -> triggers `chunker_and_grafting.py`.
  2. **FR9 Structural Validation (Final Gatekeeper)**: Before database insertion, it loops through the constructed tree in memory and verifies that exactly 0 nodes have a missing or orphaned `parent_id`.
  3. Assuming validation passes, pushes the tree array to `repository.py`.

---

## 🔄 The Data Workflow (Step-by-Step Execution)

1. **Upload & Parse**: An admin provides a PDF to `pipeline.py`. The Orchestrator hands it to `parser.py`.
2. **Clean & Strip**: `parser.py` runs Docling, mathematically deletes footers/headers based on 20px bounds, and returns a clean list of text and font-sizes.
3. **Iterate & Map**: The Orchestrator begins looping over the text list one by one using `hierarchy_builder.py`.
4. **Heading Encountered**: If the text is 20pt (H1), `hierarchy_builder.py` stores it as an active `course`.
5. **Gap Detected**: If the very next line is 12pt (Body text), `hierarchy_builder.py` realizes H2 (`module`) and H3 (`topic`) are missing. It instantly generates Virtual Nodes to fill the gap, maintaining the schema spine.
6. **Buffering Body Text**: The 12pt body text is thrown into the "Holding Pen".
7. **Synthesis Flush**: When a new heading is finally detected, `chunker.py` looks at the Holding Pen. It bundles all that text into a single 800-token `section` (Parent).
8. **Slicing**: `chunker.py` mathematically slices that 800-token Parent into 200-token `content` children, prepending the "DNA path".
9. **Final Check**: The Orchestrator finishes looping over the document. It audits the generated in-memory Tree to ensure zero orphans exist.
10. **Persistence**: The validated Tree is passed to `repository.py` and saved natively to the DB. `course_id` and recursive `parent_id`s are locked in.
