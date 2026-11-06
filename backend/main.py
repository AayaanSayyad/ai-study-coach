"""Local server for AI Study Coach.

Run from the backend folder:  uvicorn main:app --reload
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import ingest
import llm

app = FastAPI(title="AI Study Coach")
# Local use only. The extension talks to this server on your own laptop.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class Question(BaseModel):
    question: str


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ask")
def ask(q: Question):
    passages = ingest.search(q.question)
    if not passages:
        return {"answer": "I couldn't find this in your course materials.", "sources": []}

    context = "\n\n".join(f"[{p['file']}, p.{p['page']}] {p['text']}" for p in passages)
    prompt = (
        "Answer the question using ONLY the passages below. "
        "Cite sources like [file, p.X]. "
        "If the answer is not in the passages, say: I couldn't find this in your course materials.\n\n"
        f"Passages:\n{context}\n\nQuestion: {q.question}"
    )
    seen = set()
    unique_sources = []
    for p in passages:
        key = (p["file"], p["page"])
        if key not in seen:
            seen.add(key)
            unique_sources.append(p)

    return {"answer": llm.chat(prompt), "sources": unique_sources}


@app.post("/quiz")
def quiz():
    # TODO (Week 6): pick passages, ask the model for practice questions, check the answers.
    return {"questions": [], "note": "Quiz is not built yet."}
