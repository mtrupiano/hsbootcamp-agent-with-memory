"""Cross-incident memories: extraction, embeddings, and storage in the pgvector table."""

import psycopg
from pydantic import BaseModel

from config import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL,
    MAX_MEMORY_PROPOSALS,
    MAX_RETRIEVED_MEMORIES,
    MODEL,
    client,
)
from llm import format_transcript, record_usage
from prompts import MEMORY_EXTRACTION_PROMPT


class MemoryProposal(BaseModel):
    content: str


class MemoryExtraction(BaseModel):
    memories: list[MemoryProposal]


def propose_memories(messages: list[dict]) -> list[str]:
    """Ask the model for up to two durable lessons from a full incident transcript."""
    response = client.responses.parse(
        model=MODEL,
        instructions=MEMORY_EXTRACTION_PROMPT,
        input=[{"role": "user", "content": f"<transcript>\n{format_transcript(messages)}\n</transcript>"}],
        text_format=MemoryExtraction,
    )
    if response.usage is not None:
        record_usage(response.usage.input_tokens, response.usage.output_tokens,
                     response.usage.total_tokens)
    extraction = response.output_parsed
    if extraction is None:
        raise RuntimeError("the model did not return a valid memory extraction")
    proposals = [p.content.strip() for p in extraction.memories if p.content.strip()]
    return proposals[:MAX_MEMORY_PROPOSALS]


def embed(text: str) -> list[float]:
    response = client.embeddings.create(model=EMBEDDING_MODEL, input=text)
    if response.usage is not None:
        record_usage(response.usage.prompt_tokens, 0, response.usage.total_tokens)
    embedding = response.data[0].embedding
    if len(embedding) != EMBEDDING_DIMENSIONS:
        raise RuntimeError(
            f"{EMBEDDING_MODEL} returned {len(embedding)} dimensions; "
            f"the memories table expects {EMBEDDING_DIMENSIONS}"
        )
    return embedding


def to_vector_literal(embedding: list[float]) -> str:
    """pgvector's text form, e.g. [0.1,0.2,...], for a %s::vector parameter."""
    return "[" + ",".join(repr(float(x)) for x in embedding) + "]"


def insert_memory(conn: psycopg.Connection, content: str, source_thread_id: str,
                  embedding: list[float], supersedes_id: int | None = None) -> int:
    (memory_id,) = conn.execute(
        "INSERT INTO memories "
        "(content, source_thread_id, status, embedding, embedding_model, supersedes_id) "
        "VALUES (%s, %s, 'active', %s::vector, %s, %s) RETURNING id",
        (content, source_thread_id, to_vector_literal(embedding), EMBEDDING_MODEL, supersedes_id),
    ).fetchone()
    return memory_id


def save_memory(conn: psycopg.Connection, content: str, source_thread_id: str,
                embedding: list[float] | None = None) -> int:
    """Store a new active memory, embedding its content unless an embedding is supplied."""
    if embedding is None:
        embedding = embed(content)
    return insert_memory(conn, content, source_thread_id, embedding)


def replace_memory(conn: psycopg.Connection, old_id: int, content: str,
                   source_thread_id: str, embedding: list[float] | None = None) -> int:
    """Supersede an active memory and insert its replacement in one transaction."""
    if embedding is None:
        embedding = embed(content)
    with conn.transaction():
        superseded = conn.execute(
            "UPDATE memories SET status = 'superseded' WHERE id = %s AND status = 'active'",
            (old_id,),
        ).rowcount
        if not superseded:
            raise RuntimeError(f"memory [{old_id}] is no longer active")
        return insert_memory(conn, content, source_thread_id, embedding, supersedes_id=old_id)


def search_memories(conn: psycopg.Connection, embedding: list[float]) -> list[dict]:
    """Return up to three active memories closest to the embedding by cosine distance."""
    rows = conn.execute(
        "SELECT id, content, source_thread_id FROM memories "
        "WHERE status = 'active' AND embedding_model = %s "
        "ORDER BY embedding <=> %s::vector LIMIT %s",
        (EMBEDDING_MODEL, to_vector_literal(embedding), MAX_RETRIEVED_MEMORIES),
    ).fetchall()
    return [{"id": i, "content": c, "source_incident": src} for i, c, src in rows]


def retrieve_memories(conn: psycopg.Connection, text: str) -> list[dict]:
    """Return up to three active memories closest to the text by cosine distance."""
    return search_memories(conn, embed(text))


def list_memories(conn: psycopg.Connection) -> list[tuple[int, str, str]]:
    return conn.execute(
        "SELECT id, content, source_thread_id FROM memories WHERE status = 'active' ORDER BY id"
    ).fetchall()
