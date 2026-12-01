"""Makes practice multiple-choice questions from a course's files.

How it works:
1. Pick passages at random from the course (or only the files the student chose).
   Skip near-empty ones like title slides, and use at most one passage per page so
   the quiz covers different parts of the material.
2. For each passage, ask the model for ONE question written only from that passage.
   Each question comes from one known passage, so its source (file + page) is always right.
3. Throw out broken questions: not 4 different options, an answer that isn't one of
   the options, "all of the above", or a question that says "according to the passage".
4. Check the answer key: shuffle the options and ask the model the question again,
   without the key. If it picks a different answer, the question is unclear or the key
   is wrong, so it's dropped. (Turn this off with CHECK_ANSWERS = False for speed.)

Named quiz_maker.py (not quiz.py) because main.py already has a function called quiz.
"""
import json
import random
import re
from concurrent.futures import ThreadPoolExecutor

import requests

import ingest
import llm

# ---------- Quiz settings ----------
MIN_WORDS = 60        # skip passages shorter than this (title slides, headers)
EXTRA_QUESTIONS = 2   # write a couple of spares per round, since some fail the checks
MAX_TRIES_PER_QUESTION = 3  # give up after trying 3 passages per question asked for
CHECK_ANSWERS = True  # second pass that double-checks each answer key (about 2x slower)
WORKERS = 2           # questions written at the same time; Ollama runs one or a few at once
WRITE_TOKENS = 400    # cap on each question reply (a question is ~150 tokens)
CHECK_TOKENS = 60     # cap on each answer-check reply (e.g. {"answer": "B"})
CALL_TIMEOUT = 90     # seconds before giving up on one model call
LETTERS = "ABCD"


# ---------- 1. Picking passages ----------
def get_passages(course: str | None, files: list[str] | None = None) -> list[dict]:
    """Random passages from the course, at most one per page, longest-enough ones only."""
    where = {"course": course} if course else None
    got = ingest.collection.get(where=where, include=["documents", "metadatas"])

    wanted = set(files or [])
    by_page = {}
    for text, meta in zip(got["documents"], got["metadatas"]):
        if wanted and meta.get("file") not in wanted:
            continue
        if len(text.split()) < MIN_WORDS:
            continue
        by_page.setdefault((meta.get("course"), meta["file"], meta["page"]), []).append({"text": text, **meta})

    passages = [random.choice(chunks) for chunks in by_page.values()]
    random.shuffle(passages)
    return passages


# ---------- 2. Writing one question ----------
def write_prompt(p: dict) -> str:
    return (
        "You are writing a practice quiz question for a college student, using ONLY the passage below.\n\n"
        f'Passage (from {p["file"]}, {ingest.cite(p)}):\n"""\n{p["text"]}\n"""\n\n'
        "Write ONE multiple-choice question that tests an important idea in this passage "
        "(a definition, a result, a cause and effect, or how to compute something).\n"
        "Rules:\n"
        "- It must be answerable from the passage alone.\n"
        '- Don\'t mention "the passage", "the slide", or "the text" in the question.\n'
        "- Exactly 4 options. One is correct. The other 3 are believable but wrong according to the passage.\n"
        '- No "all of the above" or "none of the above".\n'
        "- The explanation is 1-2 sentences on why the correct answer is right, based on the passage.\n"
        "- If the passage has nothing worth quizzing (a title page, a list of names, a schedule, "
        'course logistics), return {"skip": true}.\n\n'
        "Return JSON only, in this format:\n"
        '{"question": "...", "options": ["...", "...", "...", "..."], '
        '"answer": "the correct option, copied exactly", "explanation": "..."}'
    )


def strip_label(option: str) -> str:
    """Remove a leading "A)", "B.", "(C)" that small models like to add."""
    return re.sub(r"^\(?[A-Da-d][\).:]\s+", "", option.strip()).strip()


BANNED = re.compile(r"all of the above|none of the above|both [a-d] and [a-d]", re.I)
MENTIONS_SOURCE = re.compile(r"\b(the|this) (passage|text|slide|excerpt)\b", re.I)


def check_question(q, passage: dict) -> dict | None:
    """Return a clean question, or None if it's broken."""
    if not isinstance(q, dict) or q.get("skip"):
        return None
    question = str(q.get("question", "")).strip()
    options = [strip_label(str(o)) for o in q.get("options", []) if str(o).strip()]
    answer = strip_label(str(q.get("answer", "")))
    explanation = str(q.get("explanation", "")).strip()

    if not question or len(options) != 4:
        return None
    if len({o.lower() for o in options}) != 4:
        return None
    if any(BANNED.search(o) for o in options) or MENTIONS_SOURCE.search(question):
        return None

    # Small models sometimes answer with a letter ("B") instead of the option text
    if answer.upper() in LETTERS and len(answer) == 1:
        answer = options[LETTERS.index(answer.upper())]
    matches = [o for o in options if o.lower() == answer.lower()]
    if not matches:
        return None
    answer = matches[0]

    # Shuffle so the right answer isn't always first (small models tend to put it there)
    random.shuffle(options)
    return {
        "question": question,
        "options": options,
        "answer_index": options.index(answer),
        "explanation": explanation,
        "source": {"file": passage["file"], "page": passage["page"], "unit": passage.get("unit", "page"),
                   "course": passage.get("course")},
        "passage": passage["text"],
    }


def write_question(passage: dict) -> dict | None:
    try:
        raw = llm.chat(write_prompt(passage), json_mode=True, temperature=0.7,
                       max_tokens=WRITE_TOKENS, timeout=CALL_TIMEOUT)
    except requests.Timeout:
        print("[quiz] one question took too long, skipping it")
        return None
    try:
        return check_question(json.loads(raw), passage)
    except json.JSONDecodeError:
        return None


# ---------- 3. Checking the answer key ----------
def answer_prompt(q: dict) -> str:
    options = "\n".join(f"{LETTERS[i]}. {o}" for i, o in enumerate(q["options"]))
    return (
        "Using ONLY the passage below, answer the multiple-choice question.\n\n"
        f'Passage:\n"""\n{q["passage"]}\n"""\n\n'
        f"Question: {q['question']}\n{options}\n\n"
        'Return JSON only, exactly like this: {"answer": "A"}\n'
        "Use the letter (A, B, C, or D) of the correct option."
    )


def picked_option(raw: str, q: dict) -> int | None:
    """Which option (0-3) did the model pick? None if we can't tell.

    Small models don't always use the format we ask for: they may reply
    {"answer": "B"}, {"correct_answer": "B. It rises..."}, {"letter": "b"}, {"answer": 2},
    or just the option text. Accept all of those.
    """
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if isinstance(data, dict):
        # Look at keys that sound like an answer first, then everything else
        keys = sorted(data, key=lambda k: not re.search(r"answer|letter|choice|option|correct", str(k), re.I))
        values = [data[k] for k in keys]
    else:
        values = [data]

    options = [o.lower() for o in q["options"]]
    for v in values:
        if isinstance(v, bool):
            continue
        if isinstance(v, int) and 1 <= v <= 4:
            return v - 1
        if not isinstance(v, str) or not v.strip():
            continue
        text = v.strip()
        letter = re.match(r"^\(?([A-Da-d])(?:[\).:\s]|$)", text)
        if letter:
            return LETTERS.index(letter.group(1).upper())
        text = strip_label(text).lower()
        if text in options:
            return options.index(text)
        hits = [i for i, o in enumerate(options) if o in text or text in o]
        if len(hits) == 1:
            return hits[0]
    return None


def answer_check(q: dict) -> bool | None:
    """True = the model agrees with the key, False = it picked something else,
    None = couldn't tell (slow or unreadable reply)."""
    try:
        raw = llm.chat(answer_prompt(q), json_mode=True, temperature=0,
                       max_tokens=CHECK_TOKENS, timeout=CALL_TIMEOUT)
    except requests.Timeout:
        return None
    picked = picked_option(raw, q)
    if picked is None:
        print(f"[quiz] answer check unreadable, keeping the question. Model said: {raw.strip()[:80]!r}")
        return None
    if picked != q["answer_index"]:
        print(f"[quiz] dropped (check picked {LETTERS[picked]}, key says {LETTERS[q['answer_index']]}): "
              f"{q['question'][:70]}")
        return False
    return True


def checked(passage: dict) -> dict | None:
    q = write_question(passage)
    if q is None:
        return None
    result = answer_check(q) if CHECK_ANSWERS else None
    if result is False:
        return None
    q["key_checked"] = result is True  # False = kept without a confirmed check
    return q


# ---------- Putting it together ----------
def make_quiz(course: str | None, files: list[str] | None = None, num_questions: int = 5,
              keep_passage: bool = False) -> dict:
    """Returns {"questions": [...], "stats": {...}}. Each question has question, options,
    answer_index, explanation, and source (file, page, unit).
    keep_passage=True also returns the passage each question came from (used by eval_quiz.py)."""
    passages = get_passages(course, files)
    if not passages:
        return {"questions": [], "stats": {"passages": 0, "tried": 0, "kept": 0}}

    # Write questions in rounds: if some fail the checks, write more from new passages,
    # up to MAX_TRIES so a bad batch of files can't keep the student waiting forever.
    max_tries = min(len(passages), num_questions * MAX_TRIES_PER_QUESTION)
    questions, tried = [], 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        while len(questions) < num_questions and tried < max_tries:
            need = num_questions - len(questions)
            batch = passages[tried:tried + min(need + EXTRA_QUESTIONS, max_tries - tried)]
            tried += len(batch)
            questions += [q for q in pool.map(checked, batch) if q]
    kept = len(questions)
    questions = questions[:num_questions]

    if not keep_passage:
        for q in questions:
            q.pop("passage", None)  # the panel doesn't need the full passage text
    print(f"[quiz] {course or 'all courses'}: tried {tried} passages, {kept} questions passed the checks")
    return {"questions": questions, "stats": {"passages": len(passages), "tried": tried, "kept": kept}}
