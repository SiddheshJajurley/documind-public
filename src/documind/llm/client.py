"""A client for a llama.cpp server (`llama-server`, OpenAI-compatible HTTP API).

The model runs in its own container, like Tesseract (docs/PHASE3_DESIGN.md):

    docker run -d --name documind-llm -p 127.0.0.1:8090:8080 -v <repo>/var/models:/models:ro \\
        ghcr.io/ggml-org/llama.cpp:server -m /models/Qwen3.5-2B-Q4_K_M.gguf -c 4096 -t 8

`DOCUMIND_LLM_URL` (e.g. http://127.0.0.1:8090) points DocuMind at it. Answers are constrained by
a JSON Schema (llama.cpp turns it into a grammar), at temperature 0, with "thinking" off.
Standard library only.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from decimal import Decimal


class LlmUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Answer:
    data: dict
    seconds: float
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None


class LlmClient:
    def __init__(self, url: str, timeout: float = 180.0) -> None:
        self.url, self.timeout = url.rstrip("/"), timeout

    @classmethod
    def from_env(cls) -> LlmClient | None:
        url = os.environ.get("DOCUMIND_LLM_URL")
        return cls(url) if url else None

    def complete_json(self, system: str, user: str, schema: dict, max_tokens: int = 300) -> Answer:
        body = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "fields", "schema": schema, "strict": True},
            },
            "chat_template_kwargs": {"enable_thinking": False},
        }
        request = urllib.request.Request(
            f"{self.url}/v1/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                reply = json.loads(response.read())
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise LlmUnavailable(f"LLM server at {self.url}: {e}") from e
        content = reply["choices"][0]["message"]["content"]
        usage = reply.get("usage") or {}
        try:
            data = json.loads(content, parse_float=Decimal)  # amounts exactly
        except json.JSONDecodeError as e:  # the grammar should make this impossible
            raise LlmUnavailable(f"the LLM's answer is not JSON: {content[:200]!r}") from e
        return Answer(
            data,
            time.perf_counter() - started,
            reply.get("model", "?"),
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
        )
