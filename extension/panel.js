const SERVER = "http://localhost:8000";
const messages = document.getElementById("messages");
const input = document.getElementById("question");
const sendBtn = document.getElementById("send");

function scrollToBottom() {
  messages.scrollTop = messages.scrollHeight;
}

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

function showTyping() {
  const div = document.createElement("div");
  div.className = "msg bot typing";
  div.innerHTML = "<span></span><span></span><span></span>";
  messages.appendChild(div);
  scrollToBottom();
  return div;
}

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
      body: JSON.stringify({ question }),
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
const attachBtn = document.getElementById("attach");
const fileInput = document.getElementById("file-input");

function addStatus(text, kind = "") {
  const div = document.createElement("div");
  div.className = "status " + kind;
  div.textContent = text;
  messages.appendChild(div);
  scrollToBottom();
  return div;
}

async function uploadFiles(files) {
  attachBtn.disabled = true;
  for (const file of files) {
    const status = addStatus(`Uploading ${file.name}...`);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch(`${SERVER}/upload`, { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Upload failed");
      status.textContent = `Added ${data.file}. You can ask about it now.`;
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
}

attachBtn.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  if (fileInput.files.length) uploadFiles([...fileInput.files]);
});

sendBtn.addEventListener("click", send);
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter") send();
});
input.focus();
