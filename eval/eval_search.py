"""Measures how often search finds the right passage for each test question.

Run from the backend folder (with the .venv on):

    python ../eval/eval_search.py                 # test every setting, print a results table
    python ../eval/eval_search.py --sample "ECON 120C" 10   # show 10 random pages to write questions from

How it scores: each row of eval/test_questions.csv says which file and page has the
answer. For every passage size we rebuild a temporary search index (your real
database is never touched), ask every question, and check whether a passage from
that file and page shows up in the top K results.

    hit rate @ K = (questions where the right page is in the top K) / (all questions)
"""
import argparse
import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import chromadb  # noqa: E402
import ingest  # noqa: E402

QUESTIONS_CSV = ROOT / "eval" / "test_questions.csv"
RESULTS_CSV = ROOT / "eval" / "search_tuning_results.csv"
DEFAULT_SIZES = [100, 150, 200, 300, 400]
DEFAULT_KS = [1, 3, 5, 8, 10]


def load_questions() -> list[dict]:
    """Read the test questions and figure out which course each expected file belongs to."""
    file_to_course = {path.name: course for course, path in ingest.all_course_files()}
    questions, missing = [], []
    with open(QUESTIONS_CSV, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            q = (row.get("question") or "").strip()
            if not q or q.upper().startswith("EXAMPLE"):
                continue
            file = (row.get("expected_file") or "").strip()
            if file not in file_to_course:
                missing.append(file)
                continue
            questions.append({
                "question": q,
                "file": file,
                "page": int(row["expected_page"]),
                "course": file_to_course[file],
            })
    if missing:
        print(f"Skipping {len(missing)} question(s) whose file isn't in data/course_files: {sorted(set(missing))}\n")
    return questions


def build_index(size: int, overlap: int, courses: set[str]):
    """A throwaway in-memory search index using passages of `size` words."""
    client = chromadb.EphemeralClient()
    name = f"eval_{size}"
    try:
        client.delete_collection(name)
    except Exception:
        pass
    col = client.create_collection(name)
    for course, path in ingest.all_course_files():
        if course not in courses:
            continue
        try:
            ids, docs, metas = ingest.make_passages(path, course, size, overlap)
        except Exception:
            continue
        for i in range(0, len(ids), 200):
            col.add(ids=ids[i:i + 200], documents=docs[i:i + 200], metadatas=metas[i:i + 200])
    return col


def rank_of_answer(results: list[dict], q: dict, tolerance: int = 0) -> int | None:
    """Position (1 = first) of the first result from the right file and page, or None."""
    for i, r in enumerate(results, start=1):
        if r["file"] == q["file"] and abs(r["page"] - q["page"]) <= tolerance:
            return i
    return None


def evaluate(sizes: list[int], ks: list[int]) -> None:
    questions = load_questions()
    if not questions:
        print("No test questions yet. Add rows to eval/test_questions.csv "
              "(question, expected_file, expected_page, notes), then run this again.")
        print('Tip: python ../eval/eval_search.py --sample "ECON 120C" 10  shows pages to write questions from.')
        return

    courses = {q["course"] for q in questions}
    max_k = max(ks)
    print(f"Testing {len(questions)} questions from {', '.join(sorted(courses))}\n")

    rows = []
    misses_by_setting = {}
    for size in sizes:
        overlap = max(10, size // 6)
        print(f"Building index with {size}-word passages (overlap {overlap})...", flush=True)
        col = build_index(size, overlap, courses)
        ranks, near_ranks = [], []
        for q in questions:
            results = ingest.search(q["question"], k=max_k, course=q["course"], target=col)
            ranks.append(rank_of_answer(results, q))
            near_ranks.append(rank_of_answer(results, q, tolerance=1))
        for k in ks:
            hits = sum(1 for r in ranks if r and r <= k)
            near = sum(1 for r in near_ranks if r and r <= k)
            rows.append({
                "passage_words": size, "overlap": overlap, "top_k": k,
                "hit_rate": hits / len(questions), "hit_rate_within_1_page": near / len(questions),
                "hits": hits, "questions": len(questions),
            })
            misses_by_setting[(size, k)] = [q for q, r in zip(questions, ranks) if not (r and r <= k)]

    # Results table
    print(f"\n{'words':>6} {'top K':>6} {'hit rate':>9} {'±1 page':>8}")
    print("-" * 33)
    for r in rows:
        current = "  <- current setting" if (r["passage_words"], r["top_k"]) == (ingest.CHUNK_SIZE, ingest.TOP_K) else ""
        print(f"{r['passage_words']:>6} {r['top_k']:>6} {r['hit_rate']:>8.0%} {r['hit_rate_within_1_page']:>8.0%}{current}")

    # Best setting, preferring smaller K when tied (less text for the model to read = faster, more focused)
    best = max(rows, key=lambda r: (r["hit_rate"], r["hit_rate_within_1_page"], -r["top_k"]))
    print(f"\nBest: {best['passage_words']}-word passages, top {best['top_k']} "
          f"-> {best['hits']}/{best['questions']} questions ({best['hit_rate']:.0%})")
    print("To use it, set CHUNK_SIZE, CHUNK_OVERLAP, and TOP_K at the top of backend/ingest.py, "
          "then run python ingest.py to rebuild.")

    misses = misses_by_setting[(best["passage_words"], best["top_k"])]
    if misses:
        print(f"\nQuestions the best setting still misses ({len(misses)}):")
        for q in misses:
            print(f"  - {q['question']}  (expected {q['file']}, p.{q['page']})")

    with open(RESULTS_CSV, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nSaved the full table to {RESULTS_CSV.relative_to(ROOT)}")


def sample_pages(course: str, n: int) -> None:
    """Print random pages/slides from a course, to make writing test questions quick."""
    files = [p for c, p in ingest.all_course_files() if c.lower() == course.lower()]
    if not files:
        print(f"No files found for {course}. Courses: {sorted({c for c, _ in ingest.all_course_files()})}")
        return
    pool = []
    for path in files:
        try:
            sections, unit = ingest.read_file(path)
        except Exception:
            continue
        pool += [(path.name, num, unit, text) for num, text in sections if len(text.split()) >= 40]
    for name, num, unit, text in random.sample(pool, min(n, len(pool))):
        snippet = " ".join(text.split()[:80])
        print(f"=== {name}, {unit} {num} ===\n{snippet}...\n")
    print("Write a question each page answers, then add a row to eval/test_questions.csv:")
    print('  "Your question here?",FileName.pdf,PAGE_NUMBER,')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sample", nargs=2, metavar=("COURSE", "N"), help="show N random pages from COURSE")
    parser.add_argument("--sizes", type=int, nargs="+", default=DEFAULT_SIZES, help="passage sizes to test (words)")
    parser.add_argument("--ks", type=int, nargs="+", default=DEFAULT_KS, help="numbers of results to test")
    args = parser.parse_args()
    if args.sample:
        sample_pages(args.sample[0], int(args.sample[1]))
    else:
        evaluate(args.sizes, args.ks)
