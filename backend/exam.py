"""Builds a mock exam PDF (questions + answer key) from a course's lecture files.

How it works:
1. Pick passages spread across the course's lecture files (old exams and solutions are skipped,
   and passages that are mostly garbled equations are skipped too).
2. Ask the model to write ONE question per passage, as JSON. Small prompts work much better
   with small local models than asking for a whole exam at once.
3. Check each question (right number of choices, a valid answer letter), retry once if it's broken.
4. Lay out the exam, then the answer key on its own pages, with the source slide for every answer.
"""
import io
import json
import random
import re
import time
from datetime import date

from pathlib import Path

import pymupdf
import requests

import ingest
import llm

# Files with these words in the name are skipped: exams/solutions (we don't want to copy them), and
# seating charts / rosters / syllabus pages (no course content, and they can contain students' names)
EXAM_FILE_WORDS = re.compile(
    r"midterm|final|exam|solution|practice|quiz|curve|formula|"
    r"seat|center|roster|syllabus|_sa\b|\bsa\b|_mt\d",
    re.I,
)
LETTERS = "ABCD"

# The Fetch logo, shared with the extension (shown in the exam header if found)
LOGO_DIR = Path(__file__).resolve().parent.parent / "extension" / "icons"
HAS_LOGO = (LOGO_DIR / "logo.png").exists()

OLLAMA_URL = "http://localhost:11434/api/generate"
TIME_LIMIT_SECONDS = 120   # stop writing new questions after this, and use what's done
MAX_REPLY_TOKENS = 300     # keeps the model from rambling (a question + answer fits easily)


# ---------- 1. Picking passages ----------
def is_clean(text: str) -> bool:
    """Skip passages that are mostly symbols (equations often extract from PDFs as garbage)."""
    words = text.split()
    if len(words) < 40:
        return False
    real = sum(1 for w in words if re.fullmatch(r"[A-Za-z][A-Za-z'\-]*[.,;:?!)]?", w))
    return real / len(words) >= 0.6


def pick_passages(course: str, n: int, seed: int | None = None) -> list[dict]:
    """Choose up to n passages, spread across as many lecture files as possible."""
    got = ingest.collection.get(where={"course": course}, include=["documents", "metadatas"])
    by_file: dict[str, list[dict]] = {}
    for text, meta in zip(got["documents"], got["metadatas"]):
        if EXAM_FILE_WORDS.search(meta["file"]) or not is_clean(text):
            continue
        by_file.setdefault(meta["file"], []).append({"text": text, **meta})

    rng = random.Random(seed)
    files = list(by_file)
    rng.shuffle(files)
    for f in files:
        rng.shuffle(by_file[f])

    # Round-robin: one passage from each file, then a second from each, and so on
    picked = []
    while len(picked) < n and any(by_file[f] for f in files):
        for f in files:
            if by_file[f] and len(picked) < n:
                picked.append(by_file[f].pop())
    return picked


# ---------- 2. Writing questions ----------
MC_PROMPT = """You are writing one exam question for a college student, based ONLY on this course passage.

Passage:
{text}

Write ONE multiple-choice question that tests understanding of an important idea in the passage.
Rules:
- The question must end with a question mark.
- Give exactly 4 answer choices. Each choice is a full phrase, never just a letter.
- Only one choice is correct, and it must match the passage. Make the wrong choices believable.
- Do not ask about people, seats, dates, or anything that isn't course content.
- The question must make sense on its own to someone who can't see the passage. Never say "the given model" or "the passage": write out any equation or setup the student needs.
- Write about the passage's topic, NOT the example's topic.

Example of the format only (its topic has nothing to do with this course):
{{"question": "Why do plant cells need chloroplasts?", "choices": ["To turn sunlight into chemical energy", "To store water for dry seasons", "To build the cell wall", "To copy the cell's DNA"], "answer": "A", "explanation": "Chloroplasts carry out photosynthesis, which turns light energy into sugar."}}

Reply with ONLY JSON in that same format."""

SHORT_PROMPT = """You are writing one exam question for a college student, based ONLY on this course passage.

Passage:
{text}

Write ONE short-answer question (answerable in 2 to 4 sentences) that tests understanding of an important idea in the passage.
The question must end with a question mark, and the model answer must match the passage.
Do not ask about people, seats, dates, or anything that isn't course content.
The question must make sense on its own to someone who can't see the passage. Never say "the given model" or "the passage".
Write about the passage's topic, NOT the example's topic.

Example of the format only (its topic has nothing to do with this course):
{{"question": "Why do plant cells need chloroplasts?", "answer": "Chloroplasts carry out photosynthesis. They capture sunlight and use it to turn carbon dioxide and water into sugar, which the plant uses for energy."}}

Reply with ONLY JSON in that same format."""


def parse_json(reply: str) -> dict | None:
    """Pull the first {...} block out of the model's reply."""
    m = re.search(r"\{.*\}", reply, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def clean_choice(c: str) -> str:
    """Models often add their own "A) " in front of choices; remove it so it isn't doubled."""
    return re.sub(r"^\s*\(?[A-Da-d][).:]\s+", "", str(c)).strip()


def answer_letter(q: dict) -> str | None:
    """Turn the model's answer into A-D. Handles "B", "b)", "(C)", or the full text of a choice."""
    ans = str(q.get("answer") or "").strip()
    if not ans:
        return None
    m = re.fullmatch(r"\(?([A-Da-d])\)?[).:]?(\s.*)?", ans)
    if m:
        return m.group(1).upper()
    for letter, choice in zip(LETTERS, q["choices"]):
        if ans.lower() == clean_choice(choice).lower():
            return letter
    return None


EXAMPLE_WORDS = re.compile(r"chloroplast|photosynth|plant cell", re.I)
UNSEEN_CONTEXT = re.compile(r"\bthe (given|above|following|passage|slide|text|figure|table)\b|\bthis (passage|slide)\b", re.I)


def good_question(text) -> bool:
    text = str(text or "").strip()
    return (len(text.split()) >= 5 and text.endswith("?")
            and not EXAMPLE_WORDS.search(text)     # copied the format example
            and not UNSEEN_CONTEXT.search(text))   # refers to something the student can't see


def valid_mc(q: dict | None) -> bool:
    if not (q and good_question(q.get("question"))
            and isinstance(q.get("choices"), list) and len(q["choices"]) == 4):
        return False
    choices = [clean_choice(c) for c in q["choices"]]
    # Reject placeholder choices like "C" or "E", and repeated choices
    if any(len(c) < 2 or re.fullmatch(r"[A-Za-z]", c) for c in choices):
        return False
    if len({c.lower() for c in choices}) < 4:
        return False
    if EXAMPLE_WORDS.search(" ".join(choices)):
        return False
    return answer_letter(q) is not None


def valid_short(q: dict | None) -> bool:
    return bool(q and good_question(q.get("question")) and len(str(q.get("answer", "")).split()) >= 8
                and not EXAMPLE_WORDS.search(str(q.get("answer", ""))))


def ask_model(prompt: str) -> str:
    """Ask Ollama for a JSON reply. JSON mode makes the model stick to the format,
    which means far fewer broken replies and retries. Falls back to llm.chat if needed."""
    try:
        res = requests.post(OLLAMA_URL, timeout=90, json={
            "model": getattr(llm, "MODEL", "llama3.2:1b"),
            "prompt": prompt,
            "format": "json",
            "stream": False,
            "options": {"num_predict": MAX_REPLY_TOKENS, "temperature": 0.4},
        })
        res.raise_for_status()
        return res.json().get("response", "")
    except Exception as e:
        print(f"[mock-exam] JSON mode failed ({type(e).__name__}), using the normal chat instead")
        return llm.chat(prompt)


def write_question(passage: dict, kind: str) -> dict | None:
    """Ask the model for one question about the passage. Try twice, then give up on this passage."""
    prompt = (MC_PROMPT if kind == "mc" else SHORT_PROMPT).format(text=passage["text"])
    check = valid_mc if kind == "mc" else valid_short
    for _ in range(2):
        try:
            q = parse_json(ask_model(prompt))
            if not check(q):
                continue
            q["kind"] = kind
            q["source"] = f"{passage['file']}, {ingest.cite(passage)}"
            if kind == "mc":
                # Small models nearly always put the right answer first, so shuffle the choices
                correct = clean_choice(q["choices"][LETTERS.index(answer_letter(q))])
                choices = [clean_choice(c) for c in q["choices"]]
                random.shuffle(choices)
                q["choices"] = choices
                q["answer"] = LETTERS[choices.index(correct)]
            return q
        except Exception as e:  # one bad reply should never sink the whole exam
            print(f"[mock-exam] skipped a reply: {type(e).__name__} {e}")
    return None


def write_exam(course: str, num_mc: int = 3, num_short: int = 2, seed: int | None = None,
               time_limit: float = TIME_LIMIT_SECONDS) -> list[dict]:
    """Write the questions. Picks extra passages so a few failed questions don't shrink the exam.
    Stops after time_limit seconds and keeps whatever questions are finished."""
    wanted = num_mc + num_short
    passages = pick_passages(course, wanted * 2, seed)
    questions, mc, short = [], 0, 0
    start = time.monotonic()
    for p in passages:
        if mc >= num_mc and short >= num_short:
            break
        if time.monotonic() - start > time_limit:
            print(f"[mock-exam] time limit reached, using the {len(questions)} questions written so far")
            break
        # Alternate types (MC, short, MC, ...) so stopping early still leaves a mix
        if mc >= num_mc:
            kind = "short"
        elif short >= num_short:
            kind = "mc"
        else:
            kind = "mc" if mc <= short else "short"
        q = write_question(p, kind)
        if q:
            questions.append(q)
            mc += kind == "mc"
            short += kind == "short"
    return questions


# ---------- 3. Building the PDF ----------
CSS = """
* { font-family: sans-serif; }
body { font-size: 11pt; line-height: 1.4; color: #1c1c1e; }
h1 { font-size: 20pt; color: #182b49; margin: 0 0 2pt 0; }
.brand { font-size: 9pt; color: #182b49; font-weight: bold; letter-spacing: 1pt; margin: 0 0 6pt 0; }
.sub { font-size: 10pt; color: #6b7280; margin: 0 0 10pt 0; }
.bar { border-bottom: 3pt solid #ffcd00; margin-bottom: 12pt; }
h2 { font-size: 13pt; color: #182b49; margin: 14pt 0 6pt 0; }
.box { border: 1pt solid #d5d9e0; background-color: #f5f6f8; padding: 6pt 8pt; font-size: 10pt; margin-bottom: 8pt; }
.q { margin: 0 0 4pt 0; font-weight: bold; }
.choice { margin: 0 0 2pt 16pt; }
.gap { margin-bottom: 12pt; }
.line { border-bottom: 1pt solid #c4c9d2; height: 20pt; }
.ans { margin: 0 0 2pt 0; }
.why { margin: 0 0 2pt 0; color: #374151; }
.src { margin: 0 0 12pt 0; font-size: 9pt; color: #6b7280; }
"""


def esc(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def brand_line() -> str:
    """Small logo + FETCH above each section title."""
    logo = "<img src='logo.png' width='22' height='22'> " if HAS_LOGO else ""
    return f"<p class='brand'>{logo}FETCH</p>"


def ordered(questions: list[dict]) -> list[dict]:
    """Multiple choice first, then short answer, so numbering matches between exam and key."""
    return [q for q in questions if q["kind"] == "mc"] + [q for q in questions if q["kind"] == "short"]


def exam_blocks(course: str, questions: list[dict]) -> list[str]:
    questions = ordered(questions)
    blocks = [
        f"{brand_line()}<h1>{esc(course)} Mock Exam</h1>"
        f"<p class='sub'>Made by Fetch on {date.today():%B %d, %Y} from your course files. Practice only.</p>"
        "<div class='bar'></div>"
        "<div class='box'>Name: ______________________________ &nbsp;&nbsp; Score: ______ / "
        f"{len(questions)}<br>Answer without notes first, then check yourself with the answer key at the end.</div>"
    ]
    part2_started = False
    for n, q in enumerate(questions, start=1):
        if q["kind"] == "mc":
            head = "<h2>Part I: Multiple Choice</h2>" if n == 1 else ""
            choices = "".join(f"<p class='choice'>{letter}. {esc(c)}</p>" for letter, c in zip(LETTERS, q["choices"]))
            blocks.append(f"{head}<p class='q'>{n}. {esc(q['question'])}</p>{choices}<div class='gap'></div>")
        else:
            head = "" if part2_started else "<h2>Part II: Short Answer</h2>"
            part2_started = True
            lines = "<div class='line'></div>" * 5
            blocks.append(f"{head}<p class='q'>{n}. {esc(q['question'])}</p>{lines}<div class='gap'></div>")
    return blocks


def key_blocks(course: str, questions: list[dict]) -> list[str]:
    blocks = [
        f"{brand_line()}<h1>Answer Key</h1>"
        f"<p class='sub'>{esc(course)} Mock Exam. AI-written: if an answer looks wrong, check the source slide.</p>"
        "<div class='bar'></div>"
    ]
    for n, q in enumerate(ordered(questions), start=1):
        if q["kind"] == "mc":
            i = LETTERS.index(q["answer"])
            html = f"<p class='ans'><b>{n}. {q['answer']}.</b> {esc(q['choices'][i])}</p>"
            if q.get("explanation"):
                html += f"<p class='why'>{esc(q['explanation'])}</p>"
        else:
            html = f"<p class='ans'><b>{n}.</b> {esc(q['answer'])}</p>"
        blocks.append(html + f"<p class='src'>Source: {esc(q['source'])}</p>")
    return blocks


def make_story(html: str):
    archive = pymupdf.Archive(str(LOGO_DIR)) if HAS_LOGO else None
    return pymupdf.Story(html=html, user_css=CSS, archive=archive)


def place_blocks(writer, page, area, blocks: list[str]) -> None:
    """Lay out HTML blocks top to bottom. A block that doesn't fit in the space left on the page
    moves to the next page whole, so a question never gets split from its choices."""
    dev = writer.begin_page(page)
    y = area.y0
    for html in blocks:
        # Measure the block on a very tall page first. (Checking "did it fit" alone misses
        # blank answer lines, which have no text and get silently dropped at the page edge.)
        _, measured = make_story(html).place(pymupdf.Rect(area.x0, 0, area.x1, 10000))
        height = pymupdf.Rect(measured).height
        story = make_story(html)
        if y + height > area.y1 and y > area.y0:  # won't fit in what's left: new page
            writer.end_page()
            dev = writer.begin_page(page)
            y = area.y0
        more, filled = story.place(pymupdf.Rect(area.x0, y, area.x1, area.y1))
        story.draw(dev)
        while more:  # only if a single block is taller than a whole page
            writer.end_page()
            dev = writer.begin_page(page)
            more, filled = story.place(area)
            story.draw(dev)
        y = pymupdf.Rect(filled).y1 + 4
    writer.end_page()


def build_pdf(course: str, questions: list[dict]) -> bytes:
    """Exam first, then the answer key starting on a new page, with page numbers."""
    out = io.BytesIO()
    writer = pymupdf.DocumentWriter(out)
    page = pymupdf.paper_rect("letter")
    area = page + (54, 54, -54, -60)  # 0.75 inch margins, room for page numbers
    for blocks in (exam_blocks(course, questions), key_blocks(course, questions)):
        place_blocks(writer, page, area, blocks)  # each section starts on a fresh page
    writer.close()

    # Add "Page X of N" at the bottom of every page
    doc = pymupdf.open("pdf", out.getvalue())
    for i, p in enumerate(doc, start=1):
        p.insert_text((page.width / 2 - 25, page.height - 30), f"Page {i} of {len(doc)}",
                      fontsize=8, color=(0.42, 0.45, 0.5))
    result = doc.tobytes()
    doc.close()
    return result
