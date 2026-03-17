"""Attachment Intelligence — extract, chunk, embed, and graph-link document content.

Each attachment becomes a Neo4j node with child Chunk nodes:
  (:Email)-[:HAS_ATTACHMENT]->(:Attachment {filename, file_type, pages})
    -[:HAS_CHUNK]->(:Chunk {text, embedding, page, position})
    -[:HAS_CHUNK]->(:Chunk {text, embedding, page, position})
    -[:NEXT_CHUNK]-> (reading order chain)
    -[:ABOUT]->(:Store), (:Tenant), etc. (entity extraction per chunk)

Storage split:
  - Raw file bytes: Docker volume (/app/data/email/attachments/)
  - Metadata: DuckDB email.attachments (source of truth)
  - Chunks + embeddings: Neo4j (searchable intelligence)

Chunking strategy:
  - 500 tokens per chunk, 100 token overlap
  - Each chunk gets its own 384-dim embedding (all-MiniLM-L6-v2)
  - Vector index on Chunk.embedding for semantic search
  - One document = N chunk nodes (not one giant embedding)
"""

import os
import re
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Supported file types and their extractors
EXTRACTORS = {
    "application/pdf": "_extract_pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "_extract_docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "_extract_xlsx",
    "text/plain": "_extract_text",
    "text/csv": "_extract_text",
}

CHUNK_SIZE = 500  # tokens (~375 words)
CHUNK_OVERLAP = 100  # tokens overlap between chunks


def _extract_pdf(file_path: str) -> list[dict]:
    """Extract text from PDF, page by page."""
    try:
        import fitz  # pymupdf
        doc = fitz.open(file_path)
        pages = []
        for i, page in enumerate(doc):
            text = page.get_text().strip()
            if text:
                pages.append({"page": i + 1, "text": text})
        doc.close()
        return pages
    except ImportError:
        logger.warning("pymupdf not installed — skipping PDF extraction")
        return []
    except Exception as e:
        logger.error(f"PDF extraction failed for {file_path}: {e}")
        return []


def _extract_docx(file_path: str) -> list[dict]:
    """Extract text from DOCX."""
    try:
        from docx import Document
        doc = Document(file_path)
        text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        return [{"page": 1, "text": text}] if text else []
    except ImportError:
        logger.warning("python-docx not installed — skipping DOCX extraction")
        return []
    except Exception as e:
        logger.error(f"DOCX extraction failed for {file_path}: {e}")
        return []


def _extract_xlsx(file_path: str) -> list[dict]:
    """Extract text from XLSX (sheet names + cell values)."""
    try:
        from openpyxl import load_workbook
        wb = load_workbook(file_path, read_only=True, data_only=True)
        pages = []
        for i, sheet_name in enumerate(wb.sheetnames):
            ws = wb[sheet_name]
            rows = []
            for row in ws.iter_rows(values_only=True):
                row_text = " | ".join(str(c) for c in row if c is not None)
                if row_text.strip():
                    rows.append(row_text)
            if rows:
                pages.append({"page": i + 1, "text": f"Sheet: {sheet_name}\n" + "\n".join(rows)})
        wb.close()
        return pages
    except ImportError:
        logger.warning("openpyxl not installed — skipping XLSX extraction")
        return []
    except Exception as e:
        logger.error(f"XLSX extraction failed for {file_path}: {e}")
        return []


def _extract_text(file_path: str) -> list[dict]:
    """Extract text from plain text or CSV files."""
    try:
        with open(file_path, "r", errors="replace") as f:
            text = f.read().strip()
        return [{"page": 1, "text": text}] if text else []
    except Exception as e:
        logger.error(f"Text extraction failed for {file_path}: {e}")
        return []


def extract_text(file_path: str, file_type: str) -> list[dict]:
    """Extract text from a file. Returns list of {page, text}."""
    extractor_name = EXTRACTORS.get(file_type)
    if not extractor_name:
        # Try to guess from extension
        ext = Path(file_path).suffix.lower()
        ext_map = {".pdf": "_extract_pdf", ".docx": "_extract_docx",
                   ".xlsx": "_extract_xlsx", ".txt": "_extract_text", ".csv": "_extract_text"}
        extractor_name = ext_map.get(ext)

    if not extractor_name:
        logger.info(f"No extractor for {file_type} ({file_path})")
        return []

    extractor = globals()[extractor_name]
    return extractor(file_path)


def chunk_text(pages: list[dict], chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[dict]:
    """Split page text into overlapping chunks.

    Returns list of {text, page, position} where position is chunk index within the document.
    """
    chunks = []
    position = 0

    for page_data in pages:
        page_num = page_data["page"]
        words = page_data["text"].split()

        if len(words) <= chunk_size:
            # Page fits in one chunk
            chunks.append({
                "text": page_data["text"],
                "page": page_num,
                "position": position,
            })
            position += 1
        else:
            # Split page into overlapping chunks
            start = 0
            while start < len(words):
                end = min(start + chunk_size, len(words))
                chunk_text = " ".join(words[start:end])
                chunks.append({
                    "text": chunk_text,
                    "page": page_num,
                    "position": position,
                })
                position += 1
                start += chunk_size - overlap
                if start >= len(words):
                    break

    return chunks


def process_attachment(attachment_id: str, email_id: str, file_path: str,
                       file_type: str, filename: str) -> dict:
    """Full pipeline: extract → chunk → embed → Neo4j.

    Creates (:Attachment) node with (:Chunk) children, each with embedding.
    Links to entities found in chunk text via ABOUT edges.
    """
    from email_cc.embeddings import embed_batch
    from email_cc.graph import _get_driver, extract_entities, VECTOR_DIM
    import numpy as np

    # Step 1: Extract text from file
    pages = extract_text(file_path, file_type)
    if not pages:
        return {"attachment_id": attachment_id, "chunks": 0, "reason": "no text extracted"}

    total_text = " ".join(p["text"] for p in pages)
    page_count = len(pages)

    # Step 2: Chunk the text
    chunks = chunk_text(pages)
    if not chunks:
        return {"attachment_id": attachment_id, "chunks": 0, "reason": "no chunks generated"}

    # Step 3: Embed all chunks in one batch
    chunk_texts = [c["text"] for c in chunks]
    vectors = embed_batch(chunk_texts)

    # Step 4: Create Neo4j nodes
    driver = _get_driver()

    with driver.session() as session:
        # Create Attachment node
        session.run("""
            MERGE (a:Attachment {attachment_id: $aid})
            SET a.filename = $filename,
                a.file_type = $file_type,
                a.pages = $pages,
                a.chunk_count = $chunk_count
            WITH a
            MATCH (e:Email {email_id: $eid})
            MERGE (e)-[:HAS_ATTACHMENT]->(a)
        """, aid=attachment_id, filename=filename, file_type=file_type,
             pages=page_count, chunk_count=len(chunks), eid=email_id)

        # Create Chunk nodes with embeddings
        chunk_rows = []
        for i, (chunk, vec) in enumerate(zip(chunks, vectors)):
            chunk_id = f"{attachment_id}-chunk-{i:04d}"
            chunk_rows.append({
                "chunk_id": chunk_id,
                "text": chunk["text"][:2000],  # cap stored text
                "page": chunk["page"],
                "position": chunk["position"],
                "embedding": vec.tolist(),
            })

        # Batch create chunks
        session.run("""
            UNWIND $chunks AS c
            MERGE (ch:Chunk {chunk_id: c.chunk_id})
            SET ch.text = c.text,
                ch.page = c.page,
                ch.position = c.position,
                ch.embedding = c.embedding
            WITH ch, c
            MATCH (a:Attachment {attachment_id: $aid})
            MERGE (a)-[:HAS_CHUNK]->(ch)
        """, chunks=chunk_rows, aid=attachment_id)

        # Create NEXT_CHUNK chain (reading order)
        for i in range(len(chunk_rows) - 1):
            session.run("""
                MATCH (c1:Chunk {chunk_id: $id1})
                MATCH (c2:Chunk {chunk_id: $id2})
                MERGE (c1)-[:NEXT_CHUNK]->(c2)
            """, id1=chunk_rows[i]["chunk_id"], id2=chunk_rows[i + 1]["chunk_id"])

        # Entity extraction on each chunk → ABOUT edges
        entities_linked = 0
        for chunk_row in chunk_rows:
            entities = extract_entities(chunk_row["text"])
            for entity in entities:
                try:
                    session.run(f"""
                        MERGE (ent:{entity['type']} {{{entity['key']}: $entity_id}})
                        WITH ent
                        MATCH (ch:Chunk {{chunk_id: $chunk_id}})
                        MERGE (ch)-[:ABOUT]->(ent)
                    """, entity_id=entity["id"], chunk_id=chunk_row["chunk_id"])
                    entities_linked += 1
                except Exception:
                    pass

    driver.close()

    logger.info(f"Processed attachment {filename}: {len(chunks)} chunks, {entities_linked} entity links")

    return {
        "attachment_id": attachment_id,
        "filename": filename,
        "pages": page_count,
        "chunks": len(chunks),
        "entities_linked": entities_linked,
    }


def search_attachments(query_embedding: list[float], limit: int = 5) -> list[dict]:
    """Semantic search over document chunks via Neo4j vector index.

    Returns the specific chunk text, page number, parent attachment filename,
    source email, and linked entities — all in one Cypher query.
    """
    from email_cc.graph import _get_driver

    driver = _get_driver()

    with driver.session() as session:
        results = session.run("""
            CALL db.index.vector.queryNodes('chunk_embedding', $limit, $embedding)
            YIELD node AS chunk, score
            WHERE score > 0.3

            MATCH (att:Attachment)-[:HAS_CHUNK]->(chunk)
            MATCH (email:Email)-[:HAS_ATTACHMENT]->(att)
            OPTIONAL MATCH (chunk)-[:ABOUT]->(entity)

            RETURN chunk.text AS text,
                   chunk.page AS page,
                   score,
                   att.filename AS filename,
                   att.file_type AS file_type,
                   email.email_id AS email_id,
                   email.sender AS sender,
                   email.date AS date,
                   collect(DISTINCT labels(entity)[0] + ':' + coalesce(
                       entity.store_id, entity.tenant_id, entity.player_id,
                       entity.property_id, entity.member_id, ''
                   )) AS entities
            ORDER BY score DESC
        """, embedding=query_embedding, limit=limit).data()

    driver.close()
    return results
