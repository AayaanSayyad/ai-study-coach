"""Local server for Fetch (AI Study Coach).

Run from the backend folder:  uvicorn main:app --reload
"""
import re
from pathlib import Path
from urllib.parse import urlparse

import requests
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import exam
import ingest
import llm
import quiz_maker

app = FastAPI(title="Fetch")
# Local use only. The extension talks to this server on your own laptop.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["X-Question-Count"])


CANVAS_HOST = "canvas.ucsd.edu"
NOT_FOUND = "I couldn't find this in your course materials."
ANSWER_SYSTEM = (
    "You are a study assistant. Answer using ONLY the passages the user provides. "
    "Do not use outside knowledge. "
    "After each claim, cite the source exactly as written before the passage, like [file, p.X] or [file, slide X]. "
    f"If the passages do not contain the answer, reply with exactly: {NOT_FOUND} "
    "Keep answers short and clear."
)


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
    """List each course and the files loaded for it."""
    return {"courses": ingest.list_courses()}


@app.post("/ask")
def ask(q: Question):
    passages = ingest.search(q.question, course=q.course or None)
    if not passages:
        return {"answer": NOT_FOUND, "sources": []}

    context = "\n\n".join(f"[{p['file']}, {ingest.cite(p)}] {p['text']}" for p in passages)
    prompt = f"Passages:\n{context}\n\nQuestion: {q.question}"
    return {"answer": llm.chat(prompt, system=ANSWER_SYSTEM), "sources": passages}


@app.post("/upload")
async def upload(file: UploadFile = File(...), course: str = Form(ingest.DEFAULT_COURSE)):
    """Save a student's file (PDF, slides, or Word) into its course folder and make it searchable right away."""
    course = clean_course_name(course)
    # Keep only the bare file name so a weird name can't write outside the folder
    name = Path(file.filename or "").name
    if Path(name).suffix.lower() not in ingest.SUPPORTED:
        raise HTTPException(status_code=400, detail="Only PDF, PowerPoint (.pptx), and Word (.docx) files are supported.")

    folder = ingest.COURSE_FILES if course == ingest.DEFAULT_COURSE else ingest.COURSE_FILES / course
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / name
    dest.write_bytes(await file.read())

    try:
        ingest.ingest_file(dest, course)
    except Exception:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Couldn't read {name}. Is the file damaged?")

    return {"file": name, "course": course, "status": "added"}


class CanvasFile(BaseModel):
    name: str
    url: str
    size: int | None = None


class CanvasCookie(BaseModel):
    name: str
    value: str


class SyncRequest(BaseModel):
    course: str
    files: list[CanvasFile]
    # The student's Canvas login cookies, so the server can download files as them.
    # They only come from the extension on this laptop and are never saved or printed.
    cookies: list[CanvasCookie] = []


MAX_FILE_BYTES = 50 * 1024 * 1024  # skip anything over 50 MB


def looks_like_file(name: str, content: bytes) -> bool:
    """Check the download is really the file, not a Canvas login page.
    PDFs start with "%PDF"; .pptx and .docx are zip files, which start with "PK"."""
    if name.lower().endswith(".pdf"):
        return content.startswith(b"%PDF")
    return content.startswith(b"PK")


@app.post("/sync")
def sync(req: SyncRequest):
    """Download a course's files (PDF, slides, Word) from Canvas, save them in the course folder, and make them searchable.

    The extension sends the file list (it can see Canvas because it runs inside Canvas).
    Downloads use the student's Canvas login cookies (sent by the extension), scoped to
    canvas.ucsd.edu only, so they are never sent to any other site during redirects.
    """
    session = requests.Session()
    for c in req.cookies:
        session.cookies.set(c.name, c.value, domain=CANVAS_HOST)

    course = clean_course_name(req.course)
    folder = ingest.COURSE_FILES if course == ingest.DEFAULT_COURSE else ingest.COURSE_FILES / course
    folder.mkdir(parents=True, exist_ok=True)

    added, skipped, failed = [], [], []
    for f in req.files:
        name = Path(f.name).name
        if Path(name).suffix.lower() not in ingest.SUPPORTED:
            failed.append({"file": name, "reason": "Not a PDF, PowerPoint, or Word file"})
            continue
        dest = folder / name

        # Only download from Canvas, never from some other site
        if urlparse(f.url).scheme != "https" or urlparse(f.url).hostname != CANVAS_HOST:
            failed.append({"file": name, "reason": "Not a Canvas link"})
            continue
        # Already have this exact file? Skip it so re-syncing is fast
        if dest.exists() and f.size and dest.stat().st_size == f.size:
            skipped.append(name)
            continue
        if f.size and f.size > MAX_FILE_BYTES:
            failed.append({"file": name, "reason": "Too big (over 50 MB)"})
            continue

        try:
            res = session.get(f.url, timeout=60)
            res.raise_for_status()
            if not looks_like_file(name, res.content):
                raise ValueError("got a web page instead of the file (login problem?)")
            dest.write_bytes(res.content)
            ingest.ingest_file(dest, course)
            added.append(name)
        except Exception as e:
            print(f"[sync] {name}: {type(e).__name__} {e}")  # shows up in the server window
            dest.unlink(missing_ok=True)
            failed.append({"file": name, "reason": "Couldn't download or read it"})

    return {"course": course, "added": added, "skipped": skipped, "failed": failed}


class ExamRequest(BaseModel):
    course: str
    num_mc: int = 3
    num_short: int = 2


@app.post("/mock-exam")
def mock_exam(req: ExamRequest):
    """Write a mock exam from the course's lecture files and send it back as a PDF.
    Takes about a minute or two: the model writes one question at a time (capped at 2 minutes)."""
    course = clean_course_name(req.course)
    num_mc = max(0, min(req.num_mc, 15))
    num_short = max(0, min(req.num_short, 10))
    questions = exam.write_exam(course, num_mc, num_short)
    if not questions:
        raise HTTPException(
            status_code=400,
            detail=f"Couldn't write questions for {course}. Add or sync some lecture slides first.",
        )
    pdf = exam.build_pdf(course, questions)
    filename = f"{course.replace(' ', '')}_mock_exam.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Question-Count": str(len(questions))},
    )
class QuizRequest(BaseModel):
    course: str | None = None   # None means use every course
    files: list[str] = []       # empty means use every file in the course
    num_questions: int = 5


@app.post("/quiz")
def quiz(req: QuizRequest):
    """Make practice multiple-choice questions from the course files, with answers,
    short explanations, and the file and page each question came from."""
    n = min(max(req.num_questions, 1), 10)  # keep it between 1 and 10
    try:
        result = quiz_maker.make_quiz(req.course or None, req.files or None, n)
    except (requests.ConnectionError, requests.Timeout):
        raise HTTPException(status_code=503, detail="Couldn't reach the AI model. Is Ollama open?")

    if not result["questions"]:
        if result["stats"]["passages"] == 0:
            result["note"] = "There isn't enough text in these files to make questions. Try other files."
        else:
            result["note"] = "The model couldn't write good questions from these files this time. Try again."
    return result
