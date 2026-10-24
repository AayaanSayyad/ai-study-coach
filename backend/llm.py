"""Talks to Ollama, the app that runs the AI model on your laptop."""
import requests

OLLAMA_URL = "http://localhost:11434"
MODEL = "llama3.2:3b"  # small default; try a larger model later (check names at ollama.com/library)


def chat(prompt: str) -> str:
    response = requests.post(
        f"{OLLAMA_URL}/api/chat",
        json={"model": MODEL, "messages": [{"role": "user", "content": prompt}], "stream": False},
        timeout=300,
    )
    response.raise_for_status()
    return response.json()["message"]["content"]
