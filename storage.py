"""PostgreSQL storage for incidents (threads) and their messages."""

import os
import sys
import uuid
from dataclasses import dataclass, field

import psycopg


@dataclass
class Incident:
    """The current incident: its full transcript plus the saved summary and its coverage marker."""
    id: str
    messages: list[dict] = field(default_factory=list)
    summary: str | None = None
    summary_through_seq: int = 0

    def uncompacted(self) -> list[dict]:
        """Messages not yet covered by the summary."""
        return [m for m in self.messages if m["seq"] > self.summary_through_seq]


def connect() -> psycopg.Connection:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        sys.exit("Error: set DATABASE_URL to the PostgreSQL connection string.")
    try:
        # Autocommit for single statements; a turn's two inserts share an explicit transaction.
        return psycopg.connect(database_url, autocommit=True)
    except psycopg.Error as error:
        sys.exit(f"Error: could not connect to PostgreSQL: {error}")


def create_thread(conn: psycopg.Connection) -> Incident:
    """Store a new, empty incident and return it."""
    while True:
        thread_id = f"INC-{uuid.uuid4().hex[:8]}"
        inserted = conn.execute(
            "INSERT INTO threads (id) VALUES (%s) ON CONFLICT (id) DO NOTHING",
            (thread_id,),
        ).rowcount
        if inserted:
            return Incident(thread_id)


def load_thread(conn: psycopg.Connection, thread_id: str) -> Incident | None:
    """Return the incident with its messages in sequence order, or None if it does not exist."""
    row = conn.execute(
        "SELECT summary, summary_through_seq FROM threads WHERE id = %s", (thread_id,)
    ).fetchone()
    if row is None:
        return None
    rows = conn.execute(
        "SELECT role, content, seq, timestamp FROM messages "
        "WHERE thread_id = %s ORDER BY seq",
        (thread_id,),
    ).fetchall()
    messages = [
        {"role": role, "content": content, "seq": seq, "timestamp": ts.isoformat()}
        for role, content, seq, ts in rows
    ]
    summary, through_seq = row
    return Incident(thread_id, messages, summary, through_seq)


def save_turn(conn: psycopg.Connection, thread_id: str, user_text: str, reply: str) -> list[dict]:
    """Store a user message and its reply atomically; return both as stored."""
    with conn.transaction():
        # Lock the incident row so concurrent writers cannot take the same sequence numbers.
        conn.execute("SELECT 1 FROM threads WHERE id = %s FOR UPDATE", (thread_id,))
        (last_seq,) = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM messages WHERE thread_id = %s",
            (thread_id,),
        ).fetchone()
        saved = []
        for seq, role, content in (
            (last_seq + 1, "user", user_text),
            (last_seq + 2, "assistant", reply),
        ):
            (ts,) = conn.execute(
                "INSERT INTO messages (thread_id, seq, role, content) "
                "VALUES (%s, %s, %s, %s) RETURNING timestamp",
                (thread_id, seq, role, content),
            ).fetchone()
            saved.append({"role": role, "content": content, "seq": seq, "timestamp": ts.isoformat()})
    return saved


def save_summary(conn: psycopg.Connection, thread_id: str, summary: str,
                 through_seq: int, previous_through_seq: int) -> None:
    """Store the summary and its marker together, unless another session compacted first."""
    updated = conn.execute(
        "UPDATE threads SET summary = %s, summary_through_seq = %s "
        "WHERE id = %s AND summary_through_seq = %s",
        (summary, through_seq, thread_id, previous_through_seq),
    ).rowcount
    if not updated:
        raise RuntimeError("the incident's summary changed while compacting")


def list_threads(conn: psycopg.Connection) -> list[tuple[str, int]]:
    return conn.execute(
        "SELECT t.id, COUNT(m.id) FROM threads t "
        "LEFT JOIN messages m ON m.thread_id = t.id "
        "GROUP BY t.id, t.created_at ORDER BY t.created_at DESC, t.id"
    ).fetchall()
