"""Local server for AI Study Coach.

Run from the backend folder:  uvicorn main:app --reload
"""
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import ingest
import llm

app = FastAPI(title="AI Study Coach")
# Local use only. The extension talks to this server on your own laptop.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class Question(BaseModel):
    question: str
    course: str | None = None  # None means search every course


def clean_course_name(name: str) -> str:
    """Keep course names simple and safe to use as folder names (e.g. "ECON 120C")."""
    name = re.sub(r"[^A-Za-z0-9 _-]", "", name).strip()
    if not name:
        raise HTTPException(status_code=400, detail="Please give the course a name (letters and numbers).")
    return name[:40]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/courses")
def courses():
    """List each course and the PDFs loaded for it."""
    return {"courses": ingest.list_courses()}


@app.post("/ask")
def ask(q: Question):
    passages = ingest.search(q.question, course=q.course or None)
    if not passages:
        return {"answer": "I couldn't find this in your course materials.", "sources": []}

    context = "\n\n".join(f"[{p['file']}, p.{p['page']}] {p['text']}" for p in passages)
    prompt = (
        "Answer the question using ONLY the passages below. "
        "Cite sources like [file, p.X]. "
        "If the answer is not in the passages, say: I couldn't find this in your course materials.\n\n"
        f"Passages:\n{context}\n\nQuestion: {q.question}"
    )
    return {"answer": llm.chat(prompt), "sources": passages}


@app.post("/upload")
async def upload(file: UploadFile = File(...), course: str = Form(ingest.DEFAULT_COURSE)):
    """Save a student's PDF into its course folder and make it searchable right away."""
    course = clean_course_name(course)
    # Keep only the bare file name so a weird name can't write outside the folder
    name = Path(file.filename or "").name
    if not name.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported for now.")

    folder = ingest.COURSE_FILES if course == ingest.DEFAULT_COURSE else ingest.COURSE_FILES / course
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / name
    dest.write_bytes(await file.read())

    try:
        ingest.ingest_pdf(dest, course)
    except Exception:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Couldn't read {name}. Is it a valid PDF?")

    return {"file": name, "course": course, "status": "added"}


@app.post("/quiz")
def quiz():
    # TODO (Week 6): pick passages, ask the model for practice questions, check the answers.
    return {"questions": [], "note": "Quiz is not built yet."}
