"""Gemini SDK client with disk response cache, structured JSON, and image/MP4 support.
Exists to centralize API calls, 429 backoff, two-tier fallback, and zero-cost reruns."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import time
from pathlib import Path
from typing import Any, Protocol

from google import genai
from google.genai import types
from pydantic import BaseModel

from llm.quota import QuotaExhaustedError, QuotaManager


class LLMResponse(BaseModel):
    """Normalized response returned by any LLM backend."""

    text: str
    parsed: Any = None
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached: bool = False


class LLMClient(Protocol):
    """Provider-agnostic LLM interface used by tools, agent, and evaluator."""

    def list_models(self) -> list[str]: ...

    def generate(
        self,
        model: str,
        prompt: str,
        *,
        system_prompt: str = "",
        media_paths: list[Path] | None = None,
        response_schema: type[BaseModel] | dict[str, Any] | None = None,
        temperature: float = 0.1,
        est_tokens: int = 1500,
    ) -> LLMResponse: ...


def _media_fingerprint(paths: list[Path]) -> list[dict[str, Any]]:
    """Build deterministic file fingerprint (name, size, sha256) for cache keys."""
    fps: list[dict[str, Any]] = []
    for p in paths:
        h = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        fps.append({"name": p.name, "size": p.stat().st_size, "sha": h})
    return fps


def _schema_key(schema: type[BaseModel] | dict[str, Any] | None) -> Any:
    if schema is None:
        return None
    if isinstance(schema, type) and issubclass(schema, BaseModel):
        return schema.model_json_schema()
    return schema


def _parse_json_lenient(text: str) -> Any:
    """Parse JSON from model output, tolerating markdown fences or trailing text after the first object."""
    cleaned = text.strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(cleaned):
        if ch in ("{", "["):
            try:
                obj, _ = decoder.raw_decode(cleaned[idx:])
                return obj
            except json.JSONDecodeError:
                continue
    return None


def _is_retryable_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        tok in msg
        for tok in ("429", "500", "502", "503", "504", "resource_exhausted", "unavailable", "rate limit", "quota", "high demand")
    )


class GeminiClient:
    """Official google-genai backend with disk cache, Files API polling, and fallback."""

    def __init__(
        self,
        api_key: str,
        cache_dir: Path,
        quota: QuotaManager | None = None,
        sdk_client: Any = None,
    ) -> None:
        if not api_key and sdk_client is None:
            raise ValueError("Missing Gemini API key (set API_KEY or GEMINI_API_KEY in root .env)")
        self._sdk = sdk_client or genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=60_000),
        )
        self.cache_dir = Path(cache_dir)
        self.resp_cache_dir = self.cache_dir / "llm_cache"
        self.resp_cache_dir.mkdir(parents=True, exist_ok=True)
        self.quota = quota or QuotaManager(self.cache_dir)

    def list_models(self) -> list[str]:
        """List available model IDs from the Gemini API without guessing names."""
        names: list[str] = []
        for m in self._sdk.models.list():
            name = getattr(m, "name", "")
            if name:
                names.append(name.removeprefix("models/"))
        return sorted(names)

    def _cache_path(
        self,
        model: str,
        prompt: str,
        system_prompt: str,
        media_paths: list[Path],
        response_schema: type[BaseModel] | dict[str, Any] | None,
    ) -> Path:
        payload = {
            "model": model,
            "system": system_prompt,
            "prompt": prompt,
            "media": _media_fingerprint(media_paths),
            "schema": _schema_key(response_schema),
        }
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
        return self.resp_cache_dir / f"{digest}.json"

    def _build_parts_and_uploads(self, prompt: str, media_paths: list[Path]) -> tuple[list[Any], list[Any]]:
        """Convert images to inline bytes and upload videos via Files API until ACTIVE."""
        parts: list[Any] = [prompt]
        uploaded_files: list[Any] = []
        for path in media_paths:
            mime, _ = mimetypes.guess_type(path.name)
            mime = mime or "application/octet-stream"
            if mime.startswith("video/"):
                fobj = self._sdk.files.upload(file=str(path))
                uploaded_files.append(fobj)
                deadline = time.monotonic() + 90.0
                while getattr(getattr(fobj, "state", None), "name", str(getattr(fobj, "state", ""))) != "ACTIVE":
                    state_str = getattr(getattr(fobj, "state", None), "name", str(getattr(fobj, "state", "")))
                    if state_str == "FAILED":
                        raise RuntimeError(f"Gemini Files API processing failed for {path.name}")
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"Timed out waiting for {path.name} to become ACTIVE")
                    time.sleep(2.0)
                    fobj = self._sdk.files.get(name=fobj.name)
                parts.append(fobj)
            else:
                parts.append(types.Part.from_bytes(data=path.read_bytes(), mime_type=mime))
        return parts, uploaded_files

    def generate(
        self,
        model: str,
        prompt: str,
        *,
        system_prompt: str = "",
        media_paths: list[Path] | None = None,
        response_schema: type[BaseModel] | dict[str, Any] | None = None,
        temperature: float = 0.1,
        est_tokens: int = 1500,
    ) -> LLMResponse:
        """Execute one cached Gemini generate_content call with optional JSON schema and media."""
        media = media_paths or []
        cpath = self._cache_path(model, prompt, system_prompt, media, response_schema)
        if cpath.exists():
            data = json.loads(cpath.read_text(encoding="utf-8"))
            return LLMResponse(**data, cached=True)

        cfg_kwargs: dict[str, Any] = {"temperature": temperature}
        if system_prompt:
            cfg_kwargs["system_instruction"] = system_prompt
        if response_schema is not None:
            cfg_kwargs["response_mime_type"] = "application/json"
            cfg_kwargs["response_json_schema"] = _schema_key(response_schema)
        config = types.GenerateContentConfig(**cfg_kwargs)

        self.quota.acquire(model, est_tokens=est_tokens)
        uploaded: list[Any] = []
        try:
            contents, uploaded = self._build_parts_and_uploads(prompt, media)
            resp = self._sdk.models.generate_content(model=model, contents=contents, config=config)
        finally:
            for fobj in uploaded:
                try:
                    self._sdk.files.delete(name=fobj.name)
                except Exception:
                    pass

        usage = getattr(resp, "usage_metadata", None)
        in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        self.quota.record_usage(model, in_tok, out_tok)

        text = getattr(resp, "text", None) or ""
        parsed: Any = None
        if response_schema is not None and text:
            parsed = _parse_json_lenient(text)

        out = LLMResponse(text=text, parsed=parsed, model=model, input_tokens=in_tok, output_tokens=out_tok, cached=False)
        cpath.write_text(json.dumps(out.model_dump(exclude={"cached"}), ensure_ascii=False), encoding="utf-8")
        return out

    def generate_with_fallback(
        self,
        models: list[str],
        prompt: str,
        *,
        system_prompt: str = "",
        media_paths: list[Path] | None = None,
        response_schema: type[BaseModel] | dict[str, Any] | None = None,
        temperature: float = 0.1,
        est_tokens: int = 1500,
        max_retries_per_model: int = 2,
        nonblocking_models: list[str] | None = None,
    ) -> LLMResponse:
        """Try primary models with backoff, then non-blocking fallbacks (0 retries on 429/0-quota)."""
        last_err: Exception | None = None
        nb_set = set(nonblocking_models or [])
        chain = list(models) + [m for m in (nonblocking_models or []) if m not in models]
        for model in chain:
            retries = 0 if model in nb_set else max_retries_per_model
            for attempt in range(retries + 1):
                try:
                    return self.generate(
                        model,
                        prompt,
                        system_prompt=system_prompt,
                        media_paths=media_paths,
                        response_schema=response_schema,
                        temperature=temperature,
                        est_tokens=est_tokens,
                    )
                except QuotaExhaustedError as exc:
                    last_err = exc
                    break
                except Exception as exc:
                    last_err = exc
                    if _is_retryable_error(exc) and attempt < retries:
                        time.sleep(2.0 * (2**attempt))
                        continue
                    break
        raise RuntimeError(f"All fallback models failed ({chain}): {last_err}")
