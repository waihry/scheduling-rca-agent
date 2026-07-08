from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


class LlmError(RuntimeError):
    pass


class LlmClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: int | None = None,
    ) -> None:
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY") or os.environ.get("NEKOCLAW_API_KEY")
        self.base_url = (base_url or os.environ.get("NEKOCLAW_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.model = model or os.environ.get("NEKOCLAW_MODEL") or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini"
        self.timeout_seconds = timeout_seconds or int(os.environ.get("RCA_LLM_TIMEOUT_SECONDS", "60"))

    def available(self) -> bool:
        return bool(self.api_key and self.model)

    def chat_json(self, *, system: str, user: str, temperature: float = 0.0) -> str:
        return self.chat(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=temperature,
            response_format={"type": "json_object"},
        )

    def chat_text(self, *, system: str, user: str, temperature: float = 0.2) -> str:
        return self.chat(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=temperature,
        )

    def chat(self, *, messages: list[dict[str, str]], temperature: float, response_format: dict[str, Any] | None = None) -> str:
        if not self.available():
            raise LlmError("LLM is not configured. Set OPENAI_API_KEY and NEKOCLAW_MODEL.")

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if response_format:
            payload["response_format"] = response_format

        request = urllib.request.Request(
            self._chat_url(),
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise LlmError(f"LLM HTTP {exc.code}: {body[:1000]}") from exc
        except Exception as exc:
            raise LlmError(f"LLM request failed: {exc}") from exc

        try:
            return str(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise LlmError(f"Invalid LLM response: {data}") from exc

    def _chat_url(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        if self.base_url.endswith("/v1"):
            return f"{self.base_url}/chat/completions"
        if "deepseek.com" in self.base_url:
            return f"{self.base_url}/chat/completions"
        return f"{self.base_url}/v1/chat/completions"
