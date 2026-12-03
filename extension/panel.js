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
const syncBtn = document.getElementById("sync");
const examBtn = document.getElementById("exam");

let courses = []; // [{ name, files: [...], canvasId? }] from the server, Canvas, and new empty ones
let lastPicked = ALL;
let canvasCourses = []; // [{ id, name }] this quarter's classes from Canvas
let canvasNote = "";    // shown under the dropdown if Canvas couldn't be reached
let lastDetectedId = null;
let filesOpen = false;  // whether the course's file list is expanded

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
      const where = p.unit === "slide" ? `slide ${p.page}` : p.unit === "part" ? `part ${p.page}` : `p.${p.page}`;
      chip.textContent = `${p.file.replace(/\.(pdf|pptx|docx)$/i, "")} · ${where}`;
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
  div.innerHTML = "<em class='typing-label'>Fetching</em><span></span><span></span><span></span>";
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
  // Only Canvas classes can be synced
  const current = courses.find((c) => c.name === selectedCourse());
  syncBtn.hidden = !(current && current.canvasId);
  examBtn.hidden = !(current && current.files.length);

  if (canvasNote) {
    courseFiles.textContent = canvasNote;
    return;
  }
  const name = selectedCourse();
  if (!name) {
    const total = courses.reduce((n, c) => n + c.files.length, 0);
    courseFiles.textContent = total ? `Searching all ${total} files` : "No files yet. Pick a course and click 📎 to add one.";
    return;
  }
  const c = courses.find((x) => x.name === name);
  if (!c || !c.files.length) {
    courseFiles.textContent = "No files yet. Click 📎 to add one.";
    return;
  }

  // Short summary with a toggle, so a long file list doesn't take over the panel
  courseFiles.textContent = "";
  const count = document.createElement("span");
  count.textContent = `${c.files.length} file${c.files.length > 1 ? "s" : ""} · `;
  const toggle = document.createElement("button");
  toggle.className = "file-toggle";
  toggle.textContent = filesOpen ? "hide list" : "show list";
  toggle.addEventListener("click", () => {
    filesOpen = !filesOpen;
    showCourseFiles();
  });
  courseFiles.append(count, toggle);

  if (filesOpen) {
    const list = document.createElement("ul");
    list.className = "file-list";
    for (const f of c.files) {
      const li = document.createElement("li");
      li.textContent = f;
      li.title = f;
      list.appendChild(li);
    }
    courseFiles.appendChild(list);
  }
}

// ---------- Canvas ----------
// Turn a Canvas course into a short name like "ECON 120C" so it matches the course folders.
function shortCourseName(course) {
  const text = `${course.course_code || ""} ${course.name || ""}`;
  const terms = new Set(["FA", "WI", "SP", "SU", "SS", "S1", "S2"]); // quarter codes like "FA26"
  for (const m of text.matchAll(/\b([A-Z]{2,5})\s?(\d{1,3}[A-Z]{0,2})\b/g)) {
    if (!terms.has(m[1])) return `${m[1]} ${m[2]}`;
  }
  return (course.course_code || course.name || "").replace(/[^A-Za-z0-9 _-]/g, "").trim().slice(0, 40);
}

// The class list is saved by content.js whenever the student opens any Canvas page.
async function loadCanvasCourses() {
  try {
    const { canvasCourses: saved } = await chrome.storage.local.get("canvasCourses");
    if (!saved) {
      canvasNote = "Open Canvas once to load your classes.";
      return;
    }
    canvasCourses = saved
      .filter((c) => c.name && !c.access_restricted_by_date)
      .map((c) => ({ id: String(c.id), name: shortCourseName(c) }))
      .filter((c) => c.name);
    canvasNote = "";
  } catch (e) {
    canvasNote = "Couldn't load classes from Canvas.";
  }
}

// When content.js saves a fresh class list, update the dropdown right away
try {
  chrome.storage.onChanged.addListener(async (changes) => {
    if (changes.canvasCourses) {
      await loadCanvasCourses();
      await loadCourses(courseSelect.value);
      detectOpenCourse();
    } else if (changes.canvasOpenCourse) {
      lastDetectedId = null;
      detectOpenCourse();
    }
  });
} catch (e) { /* not running as an extension */ }

// If the current tab is a Canvas course page, return that course's ID.
function canvasIdFromUrl(url) {
  const m = (url || "").match(/^https:\/\/canvas\.ucsd\.edu\/courses\/(\d+)/);
  return m ? m[1] : null;
}

async function detectOpenCourse() {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const id = canvasIdFromUrl(tab && tab.url);
    if (!id || id === lastDetectedId) return;
    const match = courses.find((c) => c.canvasId === id);
    if (!match) return;
    lastDetectedId = id;
    if (courseSelect.value !== match.name) {
      renderCourses(match.name);
      remember("course", match.name);
      addStatus(`Switched to ${match.name} (open in Canvas)`, "ok");
    }
  } catch (e) { /* tabs not available, e.g. when opened as a normal page */ }
}

async function loadCourses(pick) {
  let serverCourses = [];
  try {
    const res = await fetch(`${SERVER}/courses`);
    serverCourses = (await res.json()).courses;
  } catch (e) {
    canvasNote = "Couldn't reach the server. Is it running?";
  }

  // Merge: server folders + Canvas classes + new empty courses, no duplicates
  const merged = serverCourses.map((c) => ({ ...c }));
  const find = (name) => merged.find((c) => c.name.toLowerCase() === name.toLowerCase());
  for (const cc of canvasCourses) {
    const existing = find(cc.name);
    if (existing) existing.canvasId = cc.id;
    else merged.push({ name: cc.name, files: [], canvasId: cc.id });
  }
  for (const c of courses) {
    if (!find(c.name)) merged.push(c);
  }
  courses = merged;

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
  filesOpen = false;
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

// ---------- Syncing files from Canvas ----------
async function syncFromCanvas() {
  const course = courses.find((c) => c.name === selectedCourse());
  if (!course || !course.canvasId) return;

  // The Canvas page does the reading, so a Canvas tab has to be the one that's open
  let tab;
  try {
    [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  } catch (e) { /* ignore */ }
  if (!tab || !/^https:\/\/canvas\.ucsd\.edu\//.test(tab.url || "")) {
    addStatus("Open Canvas in this tab first, then click Sync.", "bad");
    return;
  }

  syncBtn.disabled = true;
  const status = addStatus(`Looking for files in ${course.name} on Canvas...`);
  try {
    let list;
    try {
      list = await chrome.tabs.sendMessage(tab.id, { type: "listCourseFiles", courseId: course.canvasId });
    } catch (e) {
      throw new Error("Refresh your Canvas tab, then click Sync again.");
    }
    if (!list || list.error) throw new Error(list ? list.error : "Couldn't read files from Canvas.");
    if (!list.files.length) {
      throw new Error(`No PDFs, slides, or Word files found for ${course.name} on Canvas. You can still add files with 📎.`);
    }

    const where = list.source === "modules" ? " (from Modules)" : "";
    status.textContent = `Found ${list.files.length} files${where}. Downloading and loading them... this can take a minute.`;

    // Canvas only hands out files to logged-in users, so pass the login cookies to the
    // local server (localhost only) so it can download as the student
    let cookies = [];
    try {
      cookies = (await chrome.cookies.getAll({ url: "https://canvas.ucsd.edu/" }))
        .map((c) => ({ name: c.name, value: c.value }));
    } catch (e) { /* cookies permission missing */ }

    const res = await fetch(`${SERVER}/sync`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ course: course.name, files: list.files, cookies }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Sync failed.");

    const parts = [];
    if (data.added.length) parts.push(`added ${data.added.length}`);
    if (data.skipped.length) parts.push(`${data.skipped.length} already up to date`);
    if (data.failed.length) parts.push(`${data.failed.length} couldn't be downloaded`);
    status.textContent = `${course.name}: ${parts.join(", ")}.`;
    status.className = data.added.length || data.skipped.length ? "status ok" : "status bad";
    await loadCourses(course.name);
  } catch (err) {
    status.textContent = /fetch/i.test(err.message) ? "Couldn't reach the server. Is it running?" : err.message;
    status.className = "status bad";
  } finally {
    syncBtn.disabled = false;
  }
}

syncBtn.addEventListener("click", syncFromCanvas);

// ---------- Mock exam ----------
async function makeMockExam() {
  const course = selectedCourse();
  if (!course) return;
  examBtn.disabled = true;
  const status = addStatus(`Writing a mock exam from your ${course} slides... this takes a minute or two.`);
  try {
    const res = await fetch(`${SERVER}/mock-exam`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ course }),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.detail || "Couldn't make the exam.");
    }
    // Save the PDF to the student's Downloads folder
    const blob = await res.blob();
    const filename = `${course.replace(/\s+/g, "")}_mock_exam.pdf`;
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);

    const count = res.headers.get("X-Question-Count");
    status.textContent = `Saved ${filename} to Downloads${count ? ` (${count} questions + answer key)` : ""}.`;
    status.className = "status ok";
  } catch (err) {
    status.textContent = /fetch/i.test(err.message) ? "Couldn't reach the server. Is it running?" : err.message;
    status.className = "status bad";
  } finally {
    examBtn.disabled = false;
  }
}

examBtn.addEventListener("click", makeMockExam);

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

// Start up: get classes from Canvas and the server, then match the open tab
(async () => {
  await loadCanvasCourses();
  await loadCourses();
  // A Canvas problem shouldn't hide the file list forever; show it after a few seconds
  if (canvasNote) setTimeout(() => { canvasNote = ""; showCourseFiles(); }, 6000);
  detectOpenCourse();
})();

// Follow the student as they switch tabs or click into another Canvas course
try {
  chrome.tabs.onActivated.addListener(() => { lastDetectedId = null; detectOpenCourse(); });
  chrome.tabs.onUpdated.addListener((tabId, info, tab) => {
    if (info.url && tab.active) detectOpenCourse();
  });
} catch (e) { /* not running as an extension */ }

input.focus();
