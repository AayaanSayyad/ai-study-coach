"""Talks to Ollama, the app that runs the AI model on your laptop."""
import requests

OLLAMA_URL = "http://localhost:11434"
MODEL = "llama3.2:3b"  # small default; try a larger model later (check names at ollama.com/library)


def _chat_main(prompt: str, system: str | None = None, model: str = MODEL) -> str:
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    response = requests.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.2},  # lower = sticks closer to the sources
        },
        timeout=300,
    )
    response.raise_for_status()
    return response.json()["message"]["content"]

def _chat_quiz(prompt: str, json_mode: bool = False, temperature: float | None = None) -> str:
    """Send one prompt and return the reply.

    json_mode=True makes Ollama return valid JSON (used by Quiz).
    temperature: lower = more predictable, higher = more varied. None keeps Ollama's default.
    """
    body = {"model": MODEL, "messages": [{"role": "user", "content": prompt}], "stream": False}
    if json_mode:
        body["format"] = "json"
    if temperature is not None:
        body["options"] = {"temperature": temperature}
    response = requests.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=300)
    response.raise_for_status()
    return response.json()["message"]["content"]



def chat(prompt, system=None, model=MODEL, json_mode=False, temperature=None):
    # Quiz calls use json_mode/temperature; chat calls use system/model
    if json_mode or temperature is not None:
        return _chat_quiz(prompt, json_mode=json_mode, temperature=temperature)
    return _chat_main(prompt, system=system, model=model)