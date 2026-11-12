"""Loads course PDFs, splits them into short passages, and stores them for search.

Run from the backend folder:  python ingest.py
Put PDFs in one folder per course first, for example:
    data/course_files/MATH 18/Chapter1.pdf
    data/course_files/ECON 120C/Midterm2.pdf
PDFs sitting directly in data/course_files/ are filed under "General".

Running this script rebuilds the search database from scratch, so it always
matches what's in the folders.
"""
import sys
from pathlib import Path

import chromadb
import pymupdf  # PyMuPDF

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
COURSE_FILES = DATA_DIR / "course_files"
DEFAULT_COURSE = "General"
COLLECTION_NAME = "course_chunks"

client = chromadb.PersistentClient(path=str(DATA_DIR / "chroma"))
collection = client.get_or_create_collection(COLLECTION_NAME)


def chunk_text(text: str, size: int = 300, overlap: int = 50) -> list[str]:
    """Split text into passages of about `size` words."""
    words = text.split()
    step = size - overlap
    chunks = [" ".join(words[i:i + size]) for i in range(0, len(words), step)]
    return [c for c in chunks if c]


def ingest_pdf(path: Path, course: str = DEFAULT_COURSE) -> int:
    """Add one PDF to the search database under `course`. Returns the number of passages."""
    doc = pymupdf.open(path)
    count = 0
    for page_number, page in enumerate(doc, start=1):
        for j, chunk in enumerate(chunk_text(page.get_text())):
            collection.upsert(
                ids=[f"{course}/{path.name}-p{page_number}-{j}"],
                documents=[chunk],
                metadatas=[{"file": path.name, "page": page_number, "course": course}],
            )
            count += 1
    return count


def search(question: str, k: int = 5, course: str | None = None) -> list[dict]:
    """Return the k passages most related to the question, optionally from one course only."""
    where = {"course": course} if course else None
    available = len(collection.get(where=where, include=[])["ids"])
    if available == 0:
        return []
    results = collection.query(query_texts=[question], n_results=min(k, available), where=where)
    return [{"text": doc, **meta} for doc, meta in zip(results["documents"][0], results["metadatas"][0])]


def list_courses() -> list[dict]:
    """Courses are the subfolders of data/course_files (plus "General" for loose PDFs)."""
    courses = []
    if not COURSE_FILES.exists():
        return courses
    loose = sorted(p.name for p in COURSE_FILES.glob("*.pdf"))
    if loose:
        courses.append({"name": DEFAULT_COURSE, "files": loose})
    for folder in sorted(p for p in COURSE_FILES.iterdir() if p.is_dir()):
        files = sorted(p.name for p in folder.glob("*.pdf"))
        if files:  # skip empty folders
            courses.append({"name": folder.name, "files": files})
    return courses


def rebuild() -> None:
    """Wipe the database and load every PDF again, course by course."""
    global collection
    client.delete_collection(COLLECTION_NAME)
    collection = client.get_or_create_collection(COLLECTION_NAME)

    found = False
    for pdf in sorted(COURSE_FILES.glob("*.pdf")):
        found = True
        print(f"[{DEFAULT_COURSE}] Loaded {pdf.name} ({ingest_pdf(pdf)} passages)")
    for folder in sorted(p for p in COURSE_FILES.iterdir() if p.is_dir()):
        for pdf in sorted(folder.glob("*.pdf")):
            found = True
            print(f"[{folder.name}] Loaded {pdf.name} ({ingest_pdf(pdf, folder.name)} passages)")
    if not found:
        print(f"No PDFs found in {COURSE_FILES}. Add some and try again.")


# TODO (Week 5): handle slides (.pptx), Word files, and files pulled from Canvas.

if __name__ == "__main__":
    if len(sys.argv) > 1:
        COURSE_FILES = Path(sys.argv[1])
    COURSE_FILES.mkdir(parents=True, exist_ok=True)
    rebuild()
