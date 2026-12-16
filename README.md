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


