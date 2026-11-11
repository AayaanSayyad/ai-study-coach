"""Local server for AI Study Coach.

Run from the backend folder:  uvicorn main:app --reload
"""
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import ingest
import llm

app = FastAPI(title="AI Study Coach")
# Local use only. The extension talks to this server on your own laptop.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

COURSE_FILES = ingest.DATA_DIR / "course_files"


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
    return {"answer": llm.chat(prompt), "sources": passages}


@app.post("/upload")
async def upload(file: UploadFile = File(...)):
    """Save a student's PDF to data/course_files and make it searchable right away."""
    # Keep only the bare file name so a weird name can't write outside the folder
    name = Path(file.filename or "").name
    if not name.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported for now.")

    COURSE_FILES.mkdir(parents=True, exist_ok=True)
    dest = COURSE_FILES / name
    dest.write_bytes(await file.read())

    try:
        ingest.ingest_pdf(dest)
    except Exception:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Couldn't read {name}. Is it a valid PDF?")

    return {"file": name, "status": "added"}


@app.get("/files")
def files():
    """List the PDFs that have been loaded."""
    if not COURSE_FILES.exists():
        return {"files": []}
    return {"files": sorted(p.name for p in COURSE_FILES.glob("*.pdf"))}


@app.post("/quiz")
def quiz():
    # TODO (Week 6): pick passages, ask the model for practice questions, check the answers.
    return {"questions": [], "note": "Quiz is not built yet."}
