"""Loads course files, splits them into short passages, and stores them for search.

Supported files: PDF (.pdf), PowerPoint slides (.pptx), and Word documents (.docx).

Run from the backend folder:  python ingest.py
Put files in one folder per course first, for example:
    data/course_files/MATH 18/Chapter1.pdf
    data/course_files/ECON 120C/InstrumentalVariables_Slides.pptx
Files sitting directly in data/course_files/ are filed under "General".

Running this script rebuilds the search database from scratch, so it always
matches what's in the folders. Run it again after changing the settings below.
"""
import sys
from pathlib import Path

import chromadb
import pymupdf  # PyMuPDF, for PDFs
from docx import Document  # python-docx, for Word files
from pptx import Presentation  # python-pptx, for slides

# ---------- Search settings (tune these with eval/eval_search.py) ----------
CHUNK_SIZE = 300     # words per passage
CHUNK_OVERLAP = 50   # words shared between neighboring passages, so ideas aren't cut in half
TOP_K = 5            # passages handed to the model for each question
WORD_PART_SIZE = 400  # Word files have no fixed pages, so we split them into "parts" of about this many words

SUPPORTED = {".pdf", ".pptx", ".docx"}

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
COURSE_FILES = DATA_DIR / "course_files"
DEFAULT_COURSE = "General"
COLLECTION_NAME = "course_chunks"

client = chromadb.PersistentClient(path=str(DATA_DIR / "chroma"))
collection = client.get_or_create_collection(COLLECTION_NAME)


# ---------- Reading files ----------
def read_pdf(path: Path) -> list[tuple[int, str]]:
    """One (page number, text) pair per page."""
    doc = pymupdf.open(path)
    return [(i, page.get_text()) for i, page in enumerate(doc, start=1)]


def read_pptx(path: Path) -> list[tuple[int, str]]:
    """One (slide number, text) pair per slide, including tables and speaker notes."""
    slides = []
    for i, slide in enumerate(Presentation(path).slides, start=1):
        parts = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    parts.append(" | ".join(cell.text for cell in row.cells))
        if slide.has_notes_slide:
            parts.append(slide.notes_slide.notes_text_frame.text)
        slides.append((i, "\n".join(p for p in parts if p.strip())))
    return slides


def read_docx(path: Path) -> list[tuple[int, str]]:
    """Word files don't store page numbers, so group paragraphs into numbered parts."""
    doc = Document(path)
    paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            paragraphs.append(" | ".join(cell.text for cell in row.cells))

    parts, current, words = [], [], 0
    for p in paragraphs:
        current.append(p)
        words += len(p.split())
        if words >= WORD_PART_SIZE:
            parts.append("\n".join(current))
            current, words = [], 0
    if current:
        parts.append("\n".join(current))
    return list(enumerate(parts, start=1))


READERS = {".pdf": (read_pdf, "page"), ".pptx": (read_pptx, "slide"), ".docx": (read_docx, "part")}


def read_file(path: Path) -> tuple[list[tuple[int, str]], str]:
    """Return the file's (number, text) sections and what a section is called."""
    reader, unit = READERS[path.suffix.lower()]
    return reader(path), unit


def cite(meta: dict) -> str:
    """How a passage is cited, e.g. "p.4", "slide 12", or "part 2"."""
    unit = meta.get("unit", "page")
    return f"p.{meta['page']}" if unit == "page" else f"{unit} {meta['page']}"


# ---------- Building the search database ----------
def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split text into passages of about `size` words."""
    words = text.split()
    step = max(1, size - overlap)
    chunks = [" ".join(words[i:i + size]) for i in range(0, len(words), step)]
    return [c for c in chunks if c]


def make_passages(path: Path, course: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP):
    """Turn one file into (ids, texts, metadatas) ready for the database."""
    sections, unit = read_file(path)
    ids, docs, metas = [], [], []
    for number, text in sections:
        for j, chunk in enumerate(chunk_text(text, size, overlap)):
            ids.append(f"{course}/{path.name}-{unit}{number}-{j}")
            docs.append(chunk)
            metas.append({"file": path.name, "page": number, "unit": unit, "course": course})
    return ids, docs, metas


def ingest_file(path: Path, course: str = DEFAULT_COURSE, target=None) -> int:
    """Add one file to the search database under `course`. Returns the number of passages."""
    target = target or collection
    ids, docs, metas = make_passages(path, course)
    for i in range(0, len(ids), 200):  # add in batches, much faster than one at a time
        target.upsert(ids=ids[i:i + 200], documents=docs[i:i + 200], metadatas=metas[i:i + 200])
    return len(ids)


ingest_pdf = ingest_file  # older name, kept so nothing else breaks


def search(question: str, k: int = TOP_K, course: str | None = None, target=None) -> list[dict]:
    """Return the k passages most related to the question, optionally from one course only."""
    target = target or collection
    where = {"course": course} if course else None
    available = len(target.get(where=where, include=[])["ids"])
    if available == 0:
        return []
    results = target.query(query_texts=[question], n_results=min(k, available), where=where)
    return [{"text": doc, **meta} for doc, meta in zip(results["documents"][0], results["metadatas"][0])]


# ---------- Courses and files ----------
def course_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED)


def all_course_files() -> list[tuple[str, Path]]:
    """Every supported file as (course, path). Loose files count as "General"."""
    found = []
    if not COURSE_FILES.exists():
        return found
    found += [(DEFAULT_COURSE, p) for p in course_files(COURSE_FILES)]
    for folder in sorted(p for p in COURSE_FILES.iterdir() if p.is_dir()):
        found += [(folder.name, p) for p in course_files(folder)]
    return found


def list_courses() -> list[dict]:
    """Courses are the subfolders of data/course_files (plus "General" for loose files)."""
    courses = {}
    for course, path in all_course_files():
        courses.setdefault(course, []).append(path.name)
    return [{"name": name, "files": files} for name, files in courses.items()]


def rebuild() -> None:
    """Wipe the database and load every file again, course by course."""
    global collection
    client.delete_collection(COLLECTION_NAME)
    collection = client.get_or_create_collection(COLLECTION_NAME)

    files = all_course_files()
    if not files:
        print(f"No PDF, PowerPoint, or Word files found in {COURSE_FILES}. Add some and try again.")
    for course, path in files:
        try:
            print(f"[{course}] Loaded {path.name} ({ingest_file(path, course)} passages)")
        except Exception as e:
            print(f"[{course}] Skipped {path.name}: couldn't read it ({type(e).__name__})")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        COURSE_FILES = Path(sys.argv[1])
    COURSE_FILES.mkdir(parents=True, exist_ok=True)
    rebuild()
