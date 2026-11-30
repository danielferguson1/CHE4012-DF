"""Small local Ollama HTTP client using the Python standard library."""
from __future__ import annotations
import json
import urllib.request
import urllib.error


class OllamaClient:
    def __init__(self, config):
        self.url = config["ollama_url"].rstrip("/")
        self.model = config["model"]
        self.timeout = config.get("llm_timeout_s", 180)
        # Local requests must not be sent through a configured corporate proxy.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, path, body=None):
        data = None if body is None else json.dumps(body, allow_nan=False).encode("utf-8")
        req = urllib.request.Request(self.url + path, data=data,
                                     headers={"Content-Type": "application/json"})
        try:
            with self.opener.open(req, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1200]
            raise RuntimeError(f"Ollama HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(f"Cannot complete Ollama request at {self.url}: {exc}. Check the server and model.") from exc

    def chat(self, messages, tools):
        reply = self.request("/api/chat", {
            "model": self.model, "messages": messages, "tools": tools,
            "stream": False, "think": False,
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 1600},
            "keep_alive": "10m",
        })
        if "error" in reply:
            raise RuntimeError("Ollama: " + str(reply["error"]))
        message = reply.get("message")
        if not isinstance(message, dict):
            raise RuntimeError("Ollama returned no assistant message.")
        return message

    def info(self):
        version = self.request("/api/version")
        models = self.request("/api/tags").get("models", [])
        selected = next((x for x in models if x.get("name") == self.model or x.get("model") == self.model), None)
        if selected is None:
            raise RuntimeError(f"Model {self.model} is not installed. Run: ollama pull {self.model}")
        return {"ollama": version, "model": selected}
