const SERVER = "http://localhost:8000";
const ALL = "__all__";
const NEW = "__new__";

const messages = document.getElementById("messages");
const input = document.getElementById("question");
const sendBtn = document.getElementById("send");
const attachBtn = document.getElementById("attach");
const fileInput = document.getElementById("file-input");
const courseSelect = document.getElementById("course");
const courseFiles = document.getElementById("course-files");
const newCourseBox = document.getElementById("new-course");
const newCourseName = document.getElementById("new-course-name");

let courses = []; // [{ name, files: [...] }] from the server, plus any new empty ones
let lastPicked = ALL;

// ---------- Small helpers ----------
function scrollToBottom() {
  messages.scrollTop = messages.scrollHeight;
}

function remember(key, value) {
  try { localStorage.setItem(key, value); } catch (e) { /* storage not available */ }
}

function recall(key) {
  try { return localStorage.getItem(key); } catch (e) { return null; }
}

function selectedCourse() {
  const v = courseSelect.value;
  return v === ALL || v === NEW ? null : v;
}

// ---------- Messages ----------
function addMessage(text, className = "bot", sources = []) {
  const div = document.createElement("div");
  div.className = "msg " + className;
  div.textContent = text;

  if (sources.length) {
    const box = document.createElement("div");
    box.className = "sources";
    // Show each file/page once, with a shorter label like "Chapter2 · p.2"
    const seen = new Set();
    for (const p of sources) {
      const key = `${p.file}|${p.page}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = `${p.file.replace(/\.pdf$/i, "")} · p.${p.page}`;
      box.appendChild(chip);
    }
    div.appendChild(box);
  }

  messages.appendChild(div);
  scrollToBottom();
  return div;
}

function addStatus(text, kind = "") {
  const div = document.createElement("div");
  div.className = "status " + kind;
  div.textContent = text;
  messages.appendChild(div);
  scrollToBottom();
  return div;
}

function showTyping() {
  const div = document.createElement("div");
  div.className = "msg bot typing";
  div.innerHTML = "<span></span><span></span><span></span>";
  messages.appendChild(div);
  scrollToBottom();
  return div;
}

// ---------- Courses ----------
function renderCourses(pick) {
  courseSelect.innerHTML = "";
  const add = (value, label) => {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = label;
    courseSelect.appendChild(opt);
  };
  add(ALL, "All courses");
  for (const c of courses) add(c.name, c.name);
  add(NEW, "+ New course...");

  const exists = [...courseSelect.options].some((o) => o.value === pick);
  courseSelect.value = exists ? pick : ALL;
  lastPicked = courseSelect.value;
  showCourseFiles();
}

function showCourseFiles() {
  const name = selectedCourse();
  if (!name) {
    const total = courses.reduce((n, c) => n + c.files.length, 0);
    courseFiles.textContent = total ? `Searching all ${total} files` : "No files yet. Pick a course and click 📎 to add one.";
    return;
  }
  const c = courses.find((x) => x.name === name);
  courseFiles.textContent = c && c.files.length
    ? `${c.files.length} file${c.files.length > 1 ? "s" : ""}: ${c.files.join(", ")}`
    : "No files yet. Click 📎 to add one.";
}

async function loadCourses(pick) {
  try {
    const res = await fetch(`${SERVER}/courses`);
    const data = await res.json();
    // Keep new courses that don't have files on the server yet
    const empty = courses.filter((c) => !c.files.length && !data.courses.some((s) => s.name === c.name));
    courses = [...data.courses, ...empty];
  } catch (e) {
    courseFiles.textContent = "Couldn't reach the server. Is it running?";
  }
  renderCourses(pick ?? recall("course") ?? ALL);
}

function openNewCourse() {
  newCourseBox.classList.add("open");
  newCourseName.value = "";
  newCourseName.focus();
}

function closeNewCourse() {
  newCourseBox.classList.remove("open");
}

function addCourse() {
  const name = newCourseName.value.replace(/[^A-Za-z0-9 _-]/g, "").trim();
  if (!name) return newCourseName.focus();
  if (!courses.some((c) => c.name.toLowerCase() === name.toLowerCase())) {
    courses.push({ name, files: [] });
  }
  closeNewCourse();
  const match = courses.find((c) => c.name.toLowerCase() === name.toLowerCase());
  renderCourses(match.name);
  remember("course", match.name);
}

courseSelect.addEventListener("change", () => {
  if (courseSelect.value === NEW) {
    courseSelect.value = lastPicked; // go back until the new course is added
    openNewCourse();
    return;
  }
  lastPicked = courseSelect.value;
  remember("course", courseSelect.value);
  closeNewCourse();
  showCourseFiles();
});
document.getElementById("new-course-add").addEventListener("click", addCourse);
document.getElementById("new-course-cancel").addEventListener("click", closeNewCourse);
newCourseName.addEventListener("keydown", (e) => {
  if (e.key === "Enter") addCourse();
  if (e.key === "Escape") closeNewCourse();
});

// ---------- Asking ----------
async function send() {
  const question = input.value.trim();
  if (!question || sendBtn.disabled) return;

  addMessage(question, "you");
  input.value = "";
  sendBtn.disabled = true;
  const typing = showTyping();

  try {
    const res = await fetch(`${SERVER}/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, course: selectedCourse() }),
    });
    if (!res.ok) throw new Error("Server error");
    const data = await res.json();
    typing.remove();
    const notFound = /couldn't find/i.test(data.answer);
    addMessage(data.answer, "bot", notFound ? [] : data.sources || []);
  } catch (err) {
    typing.remove();
    addMessage(
      "Couldn't get an answer. Is the server running (uvicorn main:app --reload) and Ollama open?",
      "bot error"
    );
  } finally {
    sendBtn.disabled = false;
    input.focus();
  }
}

// ---------- Uploading your own files ----------
async function uploadFiles(files) {
  const course = selectedCourse();
  if (!course) {
    addStatus("Pick a course first (or make a new one), then click 📎.", "bad");
    return;
  }

  attachBtn.disabled = true;
  for (const file of files) {
    const status = addStatus(`Uploading ${file.name} to ${course}...`);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("course", course);
      const res = await fetch(`${SERVER}/upload`, { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Upload failed");
      status.textContent = `Added ${data.file} to ${data.course}. You can ask about it now.`;
      status.className = "status ok";
    } catch (err) {
      status.textContent = err.message.includes("fetch")
        ? "Couldn't reach the server. Is it running?"
        : err.message;
      status.className = "status bad";
    }
  }
  attachBtn.disabled = false;
  fileInput.value = ""; // so picking the same file again still works
  await loadCourses(course);
}

attachBtn.addEventListener("click", () => {
  if (!selectedCourse()) {
    addStatus("Pick a course first (or make a new one), then click 📎.", "bad");
    return;
  }
  fileInput.click();
});
fileInput.addEventListener("change", () => {
  if (fileInput.files.length) uploadFiles([...fileInput.files]);
});

sendBtn.addEventListener("click", send);
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter") send();
});

loadCourses();
input.focus();
