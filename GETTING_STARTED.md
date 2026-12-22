# Getting started

This folder holds the whole job-agent project: the running code, the design documents, the diagrams, the dashboard mockups, the configuration, the database schema and a README for each module. To install and run it, see the Quick start in [README.md](README.md).

## What's in this folder

- `CLAUDE.md`: read automatically by Claude Code every time it opens the project. It holds the project summary and the rules that must never be broken.
- `docs/DESIGN.md`: the full design. Every decision is recorded here, with a numbered decision log.
- `docs/discussion-notes.md`: notes from the planning conversation, with the reason behind each decision, the options that were turned down, and the user's preferences.
- `docs/diagrams/`: four diagrams: system architecture, daily flow, application states, and the submit safety gate.
- `docs/ui/`: the confirmed dashboard look (`dashboard-carbon.html`, sample data), the annotated wireframe (`dashboard-wireframe.html`), and a mockup for every screen change that was approved before it was built.
- `docs/PROGRESS.md`: the development progress table, updated whenever a phase or a feature is finished.
- `docs/readme/`: the images used in the README.
- `config/`: collection directions, job preferences, job sources (about 229 company boards), models and the schedule.
- `db/schema.sql`: the database tables.
- `agent/`, `collect/`, `apply/`, `mail/`, `kb/`, `docs_gen/`, `llm/`, `web/`: one module each, most with a README that says what it is responsible for.
- `tests/`: pytest tests that use saved web pages and made-up emails, never live websites.

Folders for private data are git-ignored and never uploaded: `.env`, `personal/`, `profile/` (your resume and fact sheet), `applications/` (the materials for each application) and `data/` (the database, logs and backups). An older system kept in `reference/` is read-only and is not uploaded either.

## Setup

1. Put the `job-agent` folder somewhere permanent on your computer, for example in Documents.
2. Follow the Quick start in [README.md](README.md): install the dependencies, copy `.env.example` to `.env`, and add your LLM API key (the project uses DeepSeek through an OpenAI-compatible client). Keep `DRY_RUN=true` until you have checked a few filled applications yourself.
3. Fill in `config/` and put your resume and fact sheet in `profile/`.
4. Run `uv run python -m agent gmail-auth` once to connect Gmail (read and label only).
5. Start the agent with `uv run python -m agent run`, or on a Mac build the desktop app with `uv run python -m agent make-app`, then open the dashboard.

## Working on it with Claude Code

Open the `job-agent` folder in Claude Code. At the start of a new piece of work, a prompt like this gets it up to speed:

> Read every document, config file and module README in the order listed under "read before starting" in CLAUDE.md. Then tell me: how you understand the project, anything in the documents that is inconsistent or unclear, and how you would split the next step into small pieces. Don't write code yet; wait for my confirmation.

If its understanding matches yours, let it start. If not, correct it directly and ask it to add the correction to DESIGN.md.
