"""The conversation.txt session log and its end-of-session summary."""

import psycopg

import llm
from storage import list_threads


# Incidents created or resumed during this session, for the transcript summary.
session_threads: list[str] = []


def track_thread(thread_id: str) -> None:
    if thread_id not in session_threads:
        session_threads.append(thread_id)


def log_exchange(transcript, user_text: str, agent_text: str) -> None:
    """Append one exchange to the transcript and flush it to disk immediately."""
    transcript.write(f"User: {user_text}\nAgent: {agent_text}\n\n")
    transcript.flush()


def write_summary(transcript, conn: psycopg.Connection) -> None:
    lines = ["=== Conversation summary ==="]
    try:
        counts = dict(list_threads(conn))
        session_counts = [(t, counts.get(t, 0)) for t in session_threads]
        lines += [
            f"Incidents: {len(session_counts)}",
            f"History length: {sum(c for _, c in session_counts)} messages",
        ]
        lines += [f"  {t}: {c} messages" for t, c in session_counts]
    except psycopg.Error as error:
        lines.append(f"History length: unavailable ({error})")
    usage = llm.token_usage
    lines.append(
        f"Tokens: {usage['total']} total "
        f"({usage['input']} input, {usage['output']} output)"
    )
    transcript.write("\n".join(lines) + "\n")
    transcript.flush()
