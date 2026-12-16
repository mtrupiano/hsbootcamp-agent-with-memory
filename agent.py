"""Command-line incident-response assistant with persistent, compactable incident memory."""

import psycopg

from config import TRANSCRIPT_PATH
from llm import build_request, call_model, summarize
from memories import (
    embed,
    list_memories,
    propose_memories,
    replace_memory,
    retrieve_memories,
    save_memory,
    search_memories,
)
from prompts import SYSTEM_PROMPT
from storage import (
    Incident,
    connect,
    create_thread,
    list_threads,
    load_thread,
    save_summary,
    save_turn,
)
from transcript import log_exchange, track_thread, write_summary


REMEMBER_CHOICE_PROMPT = "Choose: new / replace <id> / skip [default: skip]:"
REMEMBER_CHOICE_HELP = "Enter 'new', 'replace <shown id>', or 'skip'."


def compact(conn: psycopg.Connection, incident: Incident) -> str:
    """Fold messages after the marker into the summary; the incident changes only on success."""
    stored = load_thread(conn, incident.id)
    if stored is None:
        raise RuntimeError("the incident no longer exists")
    new_messages = stored.uncompacted()
    if not new_messages:
        return "Nothing to compact."
    summary = summarize(stored.summary, new_messages)
    through_seq = new_messages[-1]["seq"]
    save_summary(conn, incident.id, summary, through_seq, stored.summary_through_seq)
    incident.messages = stored.messages
    incident.summary, incident.summary_through_seq = summary, through_seq
    return "Incident context compacted."


def format_proposal_review(proposal: str, candidates: list[dict]) -> str:
    if candidates:
        nearest = "\n".join(
            f"[{m['id']}] {m['content']} (source: {m['source_incident']})" for m in candidates
        )
    else:
        nearest = "None"
    return (
        f"\nProposed memory: {proposal}\n\n"
        "Nearest active memories (not necessarily duplicates):\n"
        f"{nearest}\n\n"
        "Replace only when the new evidence corrects or supersedes the old lesson "
        "within the same scope."
    )


def parse_choice(answer: str, shown_ids: set[int]) -> tuple[str, int | None] | None:
    """Return ('new'|'skip', None) or ('replace', id); None if the answer is not accepted."""
    words = answer.lower().split()
    if not words or words == ["skip"]:
        return "skip", None
    if words == ["new"]:
        return "new", None
    if len(words) == 2 and words[0] == "replace":
        try:
            memory_id = int(words[1].strip("[]"))
        except ValueError:
            return None
        if memory_id in shown_ids:
            return "replace", memory_id
    return None


def ask_choice(transcript, shown_ids: set[int]) -> tuple[str, tuple[str, int | None]]:
    """Ask until the engineer gives an accepted choice; end of input counts as skip."""
    while True:
        print(REMEMBER_CHOICE_PROMPT)
        try:
            answer = input("> ").strip()
        except EOFError:
            return "", ("skip", None)
        choice = parse_choice(answer, shown_ids)
        if choice is not None:
            return answer, choice
        print(REMEMBER_CHOICE_HELP)
        log_exchange(transcript, answer, REMEMBER_CHOICE_HELP)


def review_proposal(conn: psycopg.Connection, incident: Incident, transcript, proposal: str) -> None:
    """Show a proposal beside its nearest active memories and apply the engineer's choice."""
    try:
        embedding = embed(proposal)
        candidates = search_memories(conn, embedding)
    except Exception as error:
        output = (f"\nProposed memory: {proposal}\n"
                  f"Error: could not retrieve similar memories ({error}); skipping this proposal.")
        print(output)
        log_exchange(transcript, "/remember", output)
        return

    review = format_proposal_review(proposal, candidates)
    print(review)
    log_exchange(transcript, "/remember", f"{review}\n{REMEMBER_CHOICE_PROMPT}")

    answer, (action, memory_id) = ask_choice(transcript, {m["id"] for m in candidates})
    try:
        if action == "new":
            save_memory(conn, proposal, incident.id, embedding)
            output = "Memory saved."
        elif action == "replace":
            replace_memory(conn, memory_id, proposal, incident.id, embedding)
            output = f"Memory saved; [{memory_id}] marked as superseded."
        else:
            output = "Memory skipped."
    except Exception as error:
        output = f"Error: could not save this memory ({error})."
    print(output)
    log_exchange(transcript, answer, output)


def remember(conn: psycopg.Connection, incident: Incident, transcript) -> str | None:
    """Propose memories from the complete saved transcript and review each one.

    Returns a message for the caller to print, or None if the proposals were already handled here.
    """
    stored = load_thread(conn, incident.id)
    if stored is None:
        raise RuntimeError("the incident no longer exists")
    if not stored.messages:
        return "No messages in this incident."
    proposals = propose_memories(stored.messages)
    if not proposals:
        return "No operational memories proposed."

    for proposal in proposals:
        review_proposal(conn, incident, transcript, proposal)
    return None


def format_memories(memories: list[tuple[int, str, str]]) -> str:
    if not memories:
        return "No memories saved."
    return "\n".join(f"[{memory_id}] {content} (source: {source})"
                     for memory_id, content, source in memories)


def format_history(messages: list[dict]) -> str:
    if not messages:
        return "No messages in this incident."
    return "\n".join(f"[{m['seq']}] {m['role']}: {m['content']}" for m in messages)


def format_threads(threads: list[tuple[str, int]]) -> str:
    if not threads:
        return "No incidents stored."
    return "\n".join(f"{thread_id} | {count} messages" for thread_id, count in threads)


def open_thread(conn: psycopg.Connection, thread_id: str) -> tuple[Incident | None, str]:
    """Load an existing incident; return it (None if unknown) and a status line."""
    incident = load_thread(conn, thread_id)
    if incident is None:
        return None, "Incident not found."
    return incident, f"Resuming {thread_id} ({len(incident.messages)} messages loaded)."


def choose_thread(conn: psycopg.Connection, transcript) -> Incident | None:
    """Startup prompt: resume an incident by ID or create a new one. None on end of input."""
    while True:
        print("Incident ID (press Enter for a new incident):")
        try:
            text = input("> ").strip()
        except EOFError:
            return None
        if not text:
            incident = create_thread(conn)
            output = f"Incident: {incident.id}"
            print(output)
            log_exchange(transcript, "(new incident)", output)
            return incident
        incident, output = open_thread(conn, text)
        print(output)
        log_exchange(transcript, text, output)
        if incident is not None:
            return incident


def main() -> None:
    conn = connect()
    with conn, open(TRANSCRIPT_PATH, "w", encoding="utf-8") as transcript:
        try:
            run(conn, transcript)
        finally:
            write_summary(transcript, conn)


def run(conn: psycopg.Connection, transcript) -> None:
    incident = choose_thread(conn, transcript)
    if incident is None:
        return
    track_thread(incident.id)

    while True:
        try:
            text = input("> ").strip()
        except EOFError:
            break

        if not text:
            continue
        if text == "/exit":
            log_exchange(transcript, text, "Goodbye.")
            break

        if text.startswith("/"):
            command, _, argument = text.partition(" ")
            argument = argument.strip()
            try:
                if command == "/new":
                    incident = create_thread(conn)
                    output = f"Incident: {incident.id}"
                elif command == "/history":
                    output = format_history(incident.messages)
                elif command == "/threads":
                    output = format_threads(list_threads(conn))
                elif command == "/thread":
                    if not argument:
                        output = "Usage: /thread <incident_id>"
                    else:
                        loaded, output = open_thread(conn, argument)
                        if loaded is not None:
                            incident = loaded
                elif command == "/compact":
                    output = compact(conn, incident)
                elif command == "/remember":
                    output = remember(conn, incident, transcript)
                elif command == "/memories":
                    output = format_memories(list_memories(conn))
                else:
                    output = f"Unknown command: {command}"
            except Exception as error:
                output = f"Error: {command[1:]} failed ({error})."
            track_thread(incident.id)
            if output is not None:
                print(output)
                log_exchange(transcript, text, output)
            continue

        try:
            memories = retrieve_memories(conn, text)
        except Exception as error:
            memories = []
            warning = f"Warning: memory retrieval failed ({error}); continuing without memories."
            print(warning)
            log_exchange(transcript, text, warning)

        try:
            reply = call_model(SYSTEM_PROMPT, build_request(incident, text, memories))
            saved = save_turn(conn, incident.id, text, reply)
        except Exception as error:
            output = f"Error: could not complete this turn ({error}). Please try again."
            print(output)
            log_exchange(transcript, text, output)
            continue

        # Update the in-memory history only after the save has committed.
        incident.messages.extend(saved)
        print(f"Assistant: {reply}")
        log_exchange(transcript, text, reply)


if __name__ == "__main__":
    main()
