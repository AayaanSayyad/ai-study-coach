# AI Study Coach

A study chatbot for Canvas that runs entirely on your own laptop. It reads your course files, answers questions with sources, creates practice questions, and tracks the topics you miss.

AISC @ UCSD · Fall 2026 · Project Showcase: December 3

## How it works

Canvas files → Chrome extension (chat panel) → local Python server → local AI model (Ollama)

- **Extension:** adds the chat panel to Chrome.
- **Server (FastAPI):** finds the right passages in your course files and asks the AI to answer from them.
- **ChromaDB:** stores the course passages so they can be searched by meaning.
- **Ollama:** a free app that runs AI models on your laptop.

## Quick start

1. **Install the basics:** Python 3.10+, Git, Chrome, and [Ollama](https://ollama.com).
2. **Download a model:** `ollama pull llama3.2:3b` (small, runs on most laptops).
3. **Set up Python:**
   ```
   python -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```
4. **Add a few course PDFs** to `data/course_files/` (this folder is git-ignored).
5. **Load them and start the server:**
   ```
   cd backend
   python ingest.py
   uvicorn main:app --reload
   ```
6. **Load the extension:** open `chrome://extensions`, turn on Developer mode, click "Load unpacked", and pick the `extension/` folder. Click the extension icon to open the panel and ask a question.

## What's in here

| Folder | What it's for |
|---|---|
| `backend/` | Local server: loading files, search, talking to the model |
| `extension/` | Chrome extension and chat panel |
| `eval/` | Our test questions and results |
| `docs/` | Project brief and the weekly plan |
| `data/` | Your local course files and database (never committed) |

## The plan

See [`docs/weekly-plan.md`](docs/weekly-plan.md) for tentative weekly deliverables through the December 3 showcase, and [`docs/AI_Study_Coach_Brief.pdf`](docs/AI_Study_Coach_Brief.pdf) for the full project brief.

## Working together

- Pick a task from the weekly plan, create a branch for it, and open a pull request when it works. One teammate reviews before merging.
- Share what you built at the weekly sync and the Friday demo, even if it's small.
- If you're stuck for more than a day, say so in the team chat.

## Ground rules

- **Study help only.** The tool does not help with graded work or exams.
- **Local only.** Course files and student data stay on the laptop. Never commit anything from `data/`.
