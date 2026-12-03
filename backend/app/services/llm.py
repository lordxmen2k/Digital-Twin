"""Local LLM client (Ollama)."""
from __future__ import annotations

import asyncio
from typing import Any

import httpx
import structlog

from app.core.config import get_settings
from app.services.chat_messages import sanitize_messages

logger = structlog.get_logger(__name__)


class ContextWindowExceeded(RuntimeError):
    """The prompt was larger than the model's context window.

    The role-play model's chat template refuses a history it cannot
    render: when Ollama truncates an over-long prompt it drops an odd
    number of leading messages, the list stops alternating
    user/assistant, and the template raises. That surfaces as an opaque
    HTTP 400 ("Unable to generate parser for this template"), so it is
    translated here into something the caller can reason about.
    """


def _is_context_error(body: str) -> bool:
    """True when an Ollama error body is the template refusing the prompt."""
    lowered = body.lower()
    return (
        "unable to generate parser" in lowered
        or "must alternate user/assistant" in lowered
        or "context" in lowered and "exceed" in lowered
    )


class OllamaClient:
    """Async client for local Ollama server."""

    def __init__(self, base_url: str | None = None, timeout: int | None = None):
        s = get_settings()
        self.settings = s
        self.base_url = base_url or s.ollama_base_url
        self.timeout = timeout or s.ollama_timeout
        self.llm_model = s.ollama_llm_model
        self.utility_model = s.ollama_utility_model
        self.embed_model = s.ollama_embed_model
        self._context_tokens: dict[str, int] = {}
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "OllamaClient":
        self._client = httpx.AsyncClient(
            base_url=self.base_url, timeout=httpx.Timeout(self.timeout)
        )
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._client:
            await self._client.aclose()

    async def _ensure_client(self) -> httpx.AsyncClient:
        if not self._client:
            self._client = httpx.AsyncClient(
                base_url=self.base_url, timeout=httpx.Timeout(self.timeout)
            )
        return self._client

    async def health_check(self) -> bool:
        """Check if Ollama is reachable and models are loaded."""
        try:
            client = await self._ensure_client()
            r = await client.get("/api/tags")
            r.raise_for_status()
            data = r.json()
            models = [m["name"] for m in data.get("models", [])]
            llm_loaded = any(self.llm_model in m for m in models)
            utility_loaded = any(self.utility_model in m for m in models)
            embed_loaded = any(self.embed_model in m for m in models)
            if not llm_loaded:
                logger.warning("llm_not_loaded", model=self.llm_model, available=models)
            if not utility_loaded:
                logger.warning("utility_model_not_loaded", model=self.utility_model, available=models)
            if not embed_loaded:
                logger.warning("embed_not_loaded", model=self.embed_model, available=models)
            return llm_loaded and utility_loaded and embed_loaded
        except Exception as e:
            logger.error("ollama_health_failed", error=str(e))
            return False

    async def context_length(self, model: str | None = None) -> int:
        """The model's context window, in tokens.

        Read from Ollama's own metadata (``/api/show``) so it always
        matches the model that is actually loaded -- the Modelfile sets
        ``num_ctx``, and hard-coding it here would be a second place to
        forget to update. Cached: the window does not change at runtime.
        """
        use_model = model or self.llm_model
        cached = self._context_tokens.get(use_model)
        if cached:
            return cached

        client = await self._ensure_client()
        tokens = 0
        try:
            r = await client.post("/api/show", json={"model": use_model})
            r.raise_for_status()
            parameters = r.json().get("parameters") or ""
            for line in parameters.splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[0] == "num_ctx" and parts[1].isdigit():
                    tokens = int(parts[1])
                    break
        except Exception as exc:  # noqa: BLE001
            logger.warning("ollama_context_length_failed", model=use_model, error=str(exc))

        if not tokens:
            tokens = self.settings.ollama_context_tokens
        self._context_tokens[use_model] = tokens
        return tokens

    async def chat(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        system: str | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        repeat_penalty: float | None = None,
        json_schema: dict[str, Any] | None = None,
    ) -> str:
        """
        Generate a chat completion. Messages format:
        [{"role": "user|assistant|system", "content": "..."}]

        json_schema, when given, is passed to Ollama as the "format" field,
        which constrains the sampler to emit JSON that matches the schema.
        The result is then guaranteed to parse, which matters for the
        structured tasks (memory extraction) that run on the local
        role-play model.
        """
        client = await self._ensure_client()
        use_model = model or self.llm_model

        # If system prompt provided separately, prepend to first user message
        # (Ollama's /api/chat accepts a system message, but be safe)
        if system and not any(m["role"] == "system" for m in messages):
            messages = [{"role": "system", "content": system}, *messages]

        # Normalise the history before it reaches the server. The local
        # role-play model's chat template is strict and raises (500) unless
        # the roles alternate user/assistant after an optional leading
        # system message -- see app/services/chat_messages.py.
        messages = sanitize_messages(messages)

        payload: dict[str, Any] = {
            "model": use_model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temperature,
            },
        }
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens
        if top_p is not None:
            payload["options"]["top_p"] = top_p
        if top_k is not None:
            payload["options"]["top_k"] = top_k
        if repeat_penalty is not None:
            payload["options"]["repeat_penalty"] = repeat_penalty
        if json_schema is not None:
            payload["format"] = json_schema

        logger.debug(
            "llm_chat_request",
            model=use_model,
            n_messages=len(messages),
            max_tokens=max_tokens,
        )

        try:
            r = await client.post("/api/chat", json=payload)
            r.raise_for_status()
            data = r.json()
            content = data.get("message", {}).get("content", "")
            logger.debug(
                "llm_chat_response",
                model=use_model,
                prompt_tokens=data.get("prompt_eval_count"),
                response_tokens=data.get("eval_count"),
                duration_ms=data.get("total_duration", 0) // 1_000_000,
            )
            return content.strip()
        except httpx.HTTPStatusError as e:
            body = e.response.text if e.response is not None else ""
            if e.response is not None and e.response.status_code == 400 and _is_context_error(body):
                logger.error(
                    "llm_chat_context_exceeded",
                    model=use_model,
                    n_messages=len(messages),
                    body=body[:200],
                )
                raise ContextWindowExceeded(
                    f"prompt exceeds the context window of {use_model}"
                ) from e
            logger.error("llm_chat_http_error", status=e.response.status_code, body=body)
            raise
        except Exception as e:
            logger.error("llm_chat_failed", error=str(e))
            raise

    async def generate(
        self,
        prompt: str,
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> str:
        """Single-prompt generation (no chat format)."""
        client = await self._ensure_client()
        use_model = model or self.llm_model

        payload: dict[str, Any] = {
            "model": use_model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": temperature},
        }
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens

        r = await client.post("/api/generate", json=payload)
        r.raise_for_status()
        data = r.json()
        return data.get("response", "").strip()

    async def embed(self, text: str, model: str | None = None) -> list[float]:
        """Generate a single embedding vector."""
        results = await self.embed_batch([text], model=model)
        return results[0]

    async def embed_batch(
        self, texts: list[str], model: str | None = None
    ) -> list[list[float]]:
        """Generate embeddings for a batch of texts. bge-large returns 1024-dim vectors."""
        if not texts:
            return []
        client = await self._ensure_client()
        use_model = model or self.embed_model

        # Ollama batch endpoint
        payload = {"model": use_model, "input": texts}
        r = await client.post("/api/embed", json=payload)
        r.raise_for_status()
        data = r.json()
        embeddings = data.get("embeddings", [])
        if not embeddings:
            # Fall back to single calls
            logger.warning("ollama_batch_embed_failed_falling_back")
            embeddings = []
            for t in texts:
                payload_one = {"model": use_model, "prompt": t}
                r = await client.post("/api/embeddings", json=payload_one)
                r.raise_for_status()
                embeddings.append(r.json()["embedding"])
        return embeddings


# Convenience singleton
_default_client: OllamaClient | None = None


async def get_llm() -> OllamaClient:
    """Get a default Ollama client (creates a new one each call; cheap)."""
    global _default_client
    if _default_client is None:
        _default_client = OllamaClient()
        await _default_client.__aenter__()
    return _default_client
