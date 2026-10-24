const SERVER = "http://localhost:8000";
const messages = document.getElementById("messages");
const input = document.getElementById("question");

function addMessage(text, className = "", sources = []) {
  const div = document.createElement("div");
  div.className = "msg " + className;
  div.textContent = text;
  if (sources.length) {
    const s = document.createElement("div");
    s.className = "sources";
    s.textContent = "Sources: " + sources.map((p) => `${p.file}, p.${p.page}`).join(" · ");
    div.appendChild(s);
  }
  messages.appendChild(div);
  messages.scrollTop = messages.scrollHeight;
}

async function send() {
  const question = input.value.trim();
  if (!question) return;
  addMessage(question, "you");
  input.value = "";
  try {
    const res = await fetch(`${SERVER}/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    });
    if (!res.ok) throw new Error("Server error");
    const data = await res.json();
    addMessage(data.answer, "", data.sources || []);
  } catch (err) {
    addMessage("Couldn't get an answer. Is the server running (uvicorn main:app --reload) and Ollama open?");
  }
}

document.getElementById("send").addEventListener("click", send);
input.addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });
