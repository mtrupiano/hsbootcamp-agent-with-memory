# Creating a chat agent with memory (HyperSkill 2026 Applied AI Engineering Bootcamp)

Command line app to chat with OpenAI  and implement longer term memory storage and semantic retrieval from a vector database.

## Quick start:
- populate a `.env` file with the following variables
```
OPENAI_API_KEY
OPENAI_BASE_URL
OPENAI_MODEL (optional, defaults to gpt-4.1-mini)
DATABASE_URL
PG_PASSWORD
PG_USER
```
- Start the db in docker: `docker-compose up -d`
- Initialize the db: `python3 init_db.py`
- Run the agent script: `python3 agent.py`

## Usage:

The agent is an incident-response assistant. You describe symptoms and share the results of checks you've run, and it helps interpret the evidence, suggest next checks and discuss safe mitigations. It has no access to your systems: it never runs commands or inspects logs itself.

Each conversation is an **incident** with an ID like `INC-a3f82b91`. Incidents and every message in them are stored in PostgreSQL, so you can close the app and pick an investigation up later.

### Starting a session

On launch the agent asks which incident to work on:

```
Incident ID (press Enter for a new incident):
>
Incident: INC-a3f82b91
```

- Press **Enter** to start a new incident.
- Enter an existing ID to resume it: `Resuming INC-a3f82b91 (4 messages loaded).`
- An unknown ID prints `Incident not found.` and asks again.

If the database can't be reached at startup, the agent prints an error and exits.

### Chatting

Anything that isn't a command is sent to the model, along with the incident's history, and the reply is printed after `Assistant:`. A message and its reply are saved together only once the model has answered. If the request or the save fails, an error is printed, nothing is stored, and you can simply try again. Blank input is ignored.

```
> Learning-assistant returns 503s in ai-prod after rollout. App listens on 8080, readiness probes hit 8000.
Assistant: The readiness probe does not match the application listener. Check whether the probe port was updated with the deployment.
```

### Commands

| Command | What it does |
|---|---|
| `/new` | Start a new, empty incident and switch to it. |
| `/thread <id>` | Switch to an existing incident and load its history. |
| `/threads` | List all stored incidents, newest first, as `<id> \| <count> messages`. |
| `/history` | Show the current incident's full transcript as `[seq] role: content`. |
| `/compact` | Summarize the conversation so far to keep requests small. See below. |
| `/remember` | Propose reusable lessons from this incident and choose which to save. See below. |
| `/memories` | List active saved memories as `[id] content (source: <incident>)`. |
| `/exit` | Quit. |

Commands are never sent to the model or stored as messages.

### Compacting long incidents

Every request normally includes the incident's whole conversation, which gets expensive as an investigation grows. `/compact` asks the model for a short working summary covering the service, evidence, active and rejected hypotheses, actions tried and their outcomes, and open questions. That summary is saved on the incident along with the number of the last message it covers.

From then on, each request sends the summary plus only the messages after that point. Running `/compact` again folds the newer messages into a fresh summary. If there's nothing new since the last summary, it prints `Nothing to compact.`

Compacting never deletes anything: `/history` still shows every original message. If summarizing fails, the previous summary is kept unchanged. Summaries are restored automatically when you resume an incident or switch with `/thread`.

### Memories across incidents

Once an incident is resolved, `/remember` reads its complete transcript and asks the model for up to two **operational memories**. These are short, Hyperskill-specific lessons that would speed up a future investigation, such as a configuration trap or a check that told two explanations apart. Generic troubleshooting advice is deliberately left out. If nothing is worth keeping, it prints `No operational memories proposed.`

You review each proposal next to the three most similar memories already saved:

```
Proposed memory: Hyperskill's learning-assistant Helm chart configures app.port and readiness.port independently. Changing app.port does not update the readiness probe.

Nearest active memories (not necessarily duplicates):
None

Replace only when the new evidence corrects or supersedes the old lesson within the same scope.
Choose: new / replace <id> / skip [default: skip]:
> new
Memory saved.
```

- `new` saves the proposal as a new memory.
- `replace <id>` saves the proposal and marks one of the listed memories as `superseded`. Both changes happen together or not at all. Use it only when the new evidence corrects an earlier lesson in the same scope. A lesson about staging shouldn't replace one about production. Only IDs shown for that proposal are accepted.
- `skip`, or just Enter, saves nothing.

Superseded memories stay in the database for the record but no longer appear in `/memories` or in the assistant's context.

**How memories are used.** Before each reply, your message is embedded and the three closest active memories are found by cosine similarity. They're passed to the model, labelled as historical notes from earlier incidents. The assistant is told to use them only when they fit the current symptoms, service and environment, and to name the source incident when it relies on one:

```
> Learning-assistant returns 503s after another port change. Pods are Running but not Ready.
Assistant: This resembles INC-a3f82b91, where the chart's app.port and readiness.port were set independently. Check whether the readiness probe still targets the old port. That earlier incident suggests a check, but doesn't confirm today's cause.
```

If the memory lookup fails, the agent prints a warning and answers without memories.

Embeddings use `text-embedding-3-small` (1536 dimensions) by default. You can set `EMBEDDING_MODEL` in `.env`, but it must produce vectors that match the `VECTOR(1536)` column. The same model has to be used for saving and searching.

### Session log

Each run writes its conversation to `conversation.txt` next to `agent.py`, including commands and their output:

```
User: <your input>
Agent: <response>
```

When the session ends, a summary is appended with the incidents used, their message counts, and the total tokens consumed by chat, summarization, memory extraction and embedding requests. The file is overwritten on each run.

