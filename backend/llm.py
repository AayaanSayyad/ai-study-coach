"""Talks to Ollama, the app that runs the AI model on your laptop."""
import requests

OLLAMA_URL = "http://localhost:11434"
MODEL = "llama3.2:3b"  # small default; try a larger model later (check names at ollama.com/library)


def chat(prompt: str, json_mode: bool = False, temperature: float | None = None,
         max_tokens: int | None = None, timeout: int = 300) -> str:
    """Send one prompt and return the reply.

    json_mode=True makes Ollama return valid JSON (used by Quiz).
    temperature: lower = more predictable, higher = more varied. None keeps Ollama's default.
    max_tokens: stop the reply after about this many tokens. Small models in JSON mode can
        keep printing blank space after the JSON ends, so Quiz always sets this.
    """
    body = {"model": MODEL, "messages": [{"role": "user", "content": prompt}], "stream": False}
    options = {}
    if json_mode:
        body["format"] = "json"
    if temperature is not None:
        options["temperature"] = temperature
    if max_tokens is not None:
        options["num_predict"] = max_tokens
    if options:
        body["options"] = options
    response = requests.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=timeout)
    response.raise_for_status()
    return response.json()["message"]["content"]
