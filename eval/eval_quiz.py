"""Makes quiz questions and saves them to a CSV so a person can rate how good they are.

The brief's test for a "usable question": correct, clear, and answerable from the
materials without editing. A model can't grade that for us reliably, so we rate by hand.

Run from the backend folder (with the .venv on, Ollama open):

    python ../eval/eval_quiz.py "ECON 120C" 20      # make about 20 questions to rate

Then open data/quiz_ratings.csv (kept out of git, since it has course text) and fill in the three yes/no columns for each row
(1 = yes, 0 = no), using the passage column to check. Afterward:

    python ../eval/eval_quiz.py --score              # usable rate, plus how many passed each check
"""
import argparse
import csv
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import quiz_maker  # noqa: E402

# Saved in data/ (git-ignored) because it contains passages from course files
RATINGS_CSV = ROOT / "data" / "quiz_ratings.csv"
RATE_COLUMNS = ["correct", "clear", "answerable_from_file"]
FIELDS = ["course", "file", "page", "question", "A", "B", "C", "D", "answer", "explanation",
          "passage", "seconds", *RATE_COLUMNS, "notes"]


def generate(course: str, n: int) -> None:
    rows = []
    while len(rows) < n:
        start = time.time()
        result = quiz_maker.make_quiz(course, None, min(5, n - len(rows)), keep_passage=True)
        seconds = round(time.time() - start, 1)
        if not result["questions"]:
            print("No questions came back. Is Ollama open, and does the course have files?")
            break
        for q in result["questions"]:
            rows.append({
                "course": course, "file": q["source"]["file"], "page": q["source"]["page"],
                "question": q["question"], **dict(zip("ABCD", q["options"])),
                "answer": "ABCD"[q["answer_index"]], "explanation": q["explanation"],
                "passage": q["passage"], "seconds": seconds,
                **{c: "" for c in RATE_COLUMNS}, "notes": "",
            })
        print(f"{len(rows)}/{n} questions ({seconds}s for that batch)")

    RATINGS_CSV.parent.mkdir(parents=True, exist_ok=True)
    new_file = not RATINGS_CSV.exists()
    with open(RATINGS_CSV, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            writer.writeheader()
        writer.writerows(rows)
    print(f"\nAdded {len(rows)} questions to {RATINGS_CSV.relative_to(ROOT)}. Rate them, then run --score.")


def score() -> None:
    with open(RATINGS_CSV, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if all(r[c].strip() in ("0", "1") for c in RATE_COLUMNS)]
    if not rows:
        print("No rated rows yet. Fill in correct, clear, answerable_from_file with 1 or 0.")
        return
    print(f"{len(rows)} rated questions\n")
    for c in RATE_COLUMNS:
        yes = sum(r[c] == "1" for r in rows)
        print(f"{c:>22}: {yes}/{len(rows)} ({yes / len(rows):.0%})")
    usable = sum(all(r[c] == "1" for c in RATE_COLUMNS) for r in rows)
    print(f"{'usable (all three)':>22}: {usable}/{len(rows)} ({usable / len(rows):.0%})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("course", nargs="?", help='course folder name, e.g. "ECON 120C"')
    parser.add_argument("n", nargs="?", type=int, default=20, help="how many questions to make")
    parser.add_argument("--score", action="store_true", help="summarize the ratings")
    args = parser.parse_args()
    if args.score:
        score()
    elif args.course:
        generate(args.course, args.n)
    else:
        parser.print_help()
