"""Loads course PDFs, splits them into short passages, and stores them for search.

Run from the backend folder:  python ingest.py
Put PDFs in data/course_files/ first.
"""
import sys
from pathlib import Path

import chromadb
import pymupdf  # PyMuPDF

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
client = chromadb.PersistentClient(path=str(DATA_DIR / "chroma"))
collection = client.get_or_create_collection("course_chunks")


def chunk_text(text: str, size: int = 300, overlap: int = 50) -> list[str]:
    """Split text into passages of about `size` words."""
    words = text.split()
    step = size - overlap
    chunks = [" ".join(words[i:i + size]) for i in range(0, len(words), step)]
    return [c for c in chunks if c]


def ingest_pdf(path: Path) -> None:
    doc = pymupdf.open(path)
    for page_number, page in enumerate(doc, start=1):
        for j, chunk in enumerate(chunk_text(page.get_text())):
            collection.upsert(
                ids=[f"{path.name}-p{page_number}-{j}"],
                documents=[chunk],
                metadatas=[{"file": path.name, "page": page_number}],
            )


def search(question: str, k: int = 5) -> list[dict]:
    """Return the k passages most related to the question."""
    if collection.count() == 0:
        return []
    results = collection.query(query_texts=[question], n_results=k)
    return [{"text": doc, **meta} for doc, meta in zip(results["documents"][0], results["metadatas"][0])]


# TODO (Week 5): handle slides (.pptx), Word files, and files pulled from Canvas.

if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else DATA_DIR / "course_files"
    pdfs = list(folder.glob("*.pdf"))
    if not pdfs:
        print(f"No PDFs found in {folder}. Add some and try again.")
    for pdf in pdfs:
        ingest_pdf(pdf)
        print("Loaded", pdf.name)
