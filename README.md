<p align="center">
  <img src="docs/readme/hero.svg" alt="job-agent: collect, prepare, you approve, submit, track" width="100%">
</p>

<p align="center">
  <b>A job-search agent that runs on your own laptop.</b><br>
  Every morning it finds new jobs, tailors your resume, writes the cover letter and fills out the real application form.<br>
  Then it waits. <b>Nothing is submitted until you approve it.</b>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-dashboard-009688?logo=fastapi&logoColor=white">
  <img alt="Playwright" src="https://img.shields.io/badge/Playwright-Chrome-2EAD33?logo=playwright&logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-single%20file-003B57?logo=sqlite&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/tests-550%20passing-24a148">
  <img alt="Platforms" src="https://img.shields.io/badge/macOS%20%7C%20Windows-local-8a3ffc">
</p>

---

## What it looks like

**Today.** One page answers one question: *what do I need to do today?* Everything that waits on you is a single row with a single button.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/today-dark.png">
  <img src="docs/readme/today-light.png" alt="The Today page: things that need you, new jobs, and progress at a glance">
</picture>

**Approve.** Filled applications line up, best match first. Each one shows exactly what the agent wrote or changed. Open it to see every answer, fix any of them in place, then approve the whole batch in one click.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/approve-dark.png">
  <img src="docs/readme/approve-light.png" alt="The approve page: a batch of filled applications with every answer visible and editable">
</picture>

<details>
<summary><b>Jobs</b>: every matching opening, scored, with sponsorship history and live status</summary>
<br>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/jobs-dark.png">
  <img src="docs/readme/jobs-light.png" alt="The jobs list with direction, location, score and sponsorship">
</picture>
</details>

<sub>Screenshots use made-up companies and data.</sub>

---

## A day with job-agent

<p align="center">
  <img src="docs/readme/day.svg" alt="The agent collects, scores, prepares, submits after approval and reads Gmail; you answer new questions, approve and interview" width="100%">
</p>

---

## Safe by design

An agent that can click "Submit" on your behalf has to be boring and strict. These rules are enforced in code and tested:

<p align="center">
  <img src="docs/readme/safety.svg" alt="Five checks before submit: approved, unchanged, never sent, right page, dry run off" width="100%">
</p>

- **The language model has no hands.** It only reads text and returns JSON that matches a schema. Clicking, navigating and submitting are plain Python and Playwright code.
- **Sensitive answers are never guessed.** Visa sponsorship, work authorization, salary, background checks and EEO questions only use answers you confirmed. If there isn't one, the agent stops and asks.
- **No captcha solving.** When a site shows a human check, the agent fills the form and hands the window to you.
- **Gmail is read and label only.** It never sends, deletes, or clicks a link in an email.
- **Dry run is on by default.** Out of the box it fills and screenshots, and never clicks Submit.
- **Every outside action is logged**: submits, labels and archives all go to an `action_log` table with screenshots.

---

## How it works

<p align="center">
  <img src="docs/readme/arch.svg" alt="Sources feed the agent on your laptop; the LLM only reads and writes text; only submit.py, after your approval, opens the company form" width="100%">
</p>

**The life of an application**

```mermaid
stateDiagram-v2
    direction LR
    [*] --> preparing: new matching job
    preparing --> needs_answer: unseen question
    needs_answer --> preparing: you answer once
    preparing --> needs_takeover: captcha · odd page
    preparing --> ready: filled, screenshot saved
    ready --> submitted: you approve + 5 checks
    needs_takeover --> submitted: you submit by hand
    submitted --> assessment: email
    submitted --> interview: email
    submitted --> rejected: email
    assessment --> interview
    interview --> offer
```

### What makes it smart

- **A knowledge base that learns.** Every answer you confirm is saved and reused. A question asked in 30 different wordings across 30 forms is answered once. When the agent sees a new wording, it suggests answers with the reasoning and the knowledge-base entries it used, and you pick one.
- **Per-job resume tailoring.** Bullet points are reordered and reworded toward each job description, then checked against your fact sheet so nothing is invented.
- **AI polish, with guardrails.** Write a short answer in your own words and get it polished. A rewrite that adds a number you didn't write, or grows too long, is rejected.
- **Real forms, not screenshots.** Fields are read from the page structure (labels, types, options), so answers land in the right box, and every form is read back before submit.
- **Nothing piles up.** Jobs that closed are skipped; a page that breaks is retried twice and then set aside, with the reason recorded.

---

## Quick start

```bash
git clone https://github.com/haokang-uchicago/job-agent.git
cd job-agent
uv sync
uv run playwright install chrome
cp .env.example .env        # add your LLM API key; DRY_RUN stays true
uv run python -m agent init-db
uv run python -m agent run  # scheduler + dashboard at http://127.0.0.1:8000
```

Then fill in `config/` (directions, preferences, sources, models, schedule) and put your resume and fact sheet in `profile/`, which is git-ignored. Useful one-off commands:

```bash
uv run python -m agent collect       # collect jobs now
uv run python -m agent prepare       # prepare the queue now (never submits)
uv run python -m agent form-read <job>  # list a form's questions, fill nothing
uv run python -m agent gmail-auth    # connect Gmail (read + labels only)
uv run pytest                        # 550 tests, no live websites
```

<details>
<summary><b>Project layout</b></summary>

```
agent/      scheduler, CLI, config loading, desktop app
collect/    job sources (Greenhouse, Lever, Ashby, Workday, community lists), dedupe, scoring
apply/      resume choice, form reading and filling, ATS adapters, answer matching, submit.py
docs_gen/   resume tailoring, cover letters, fact checking
kb/         knowledge base of confirmed answers
mail/       Gmail fetch, classification, status updates, labels
llm/        one OpenAI-compatible client + prompts with JSON schemas
web/        FastAPI dashboard: static HTML, CSS and vanilla JS, light and dark mode
db/         SQLite schema
config/     YAML settings
tests/      pytest with saved HTML pages and made-up emails
```
</details>

---

## Privacy

Everything runs on your computer. Your resume, answers, applications, emails and API keys live in `profile/`, `personal/`, `applications/`, `data/` and `.env`, which are all git-ignored and never leave your machine except as the applications you approve.

<p align="center"><sub>Built with care for one very real job search.</sub></p>
