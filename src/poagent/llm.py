"""The only door to the network: OpenRouter calls with cache, retries, budget cap and replay."""

import base64
import hashlib
import json
import math
import os
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

import openai
import structlog
from dotenv import dotenv_values
from pydantic import BaseModel, ValidationError

from poagent.config import Config

log = structlog.get_logger()
_KEY_NAME = "OPENROUTER_API_KEY"
# Used only when the response carries no cost: a deliberate over-estimate (USD per token), so
# the budget cap still bites. The configured models cost 0.05 to 0.26 USD per million tokens.
_FALLBACK_USD_PER_TOKEN = 1e-6
_RETRYABLE = (openai.APITimeoutError, openai.APIConnectionError)
_MAX_WAIT_S = 60.0  # never sleep longer than this for one retry
_LEDGER_LOCK = threading.Lock()  # one lock for every client: they share one ledger file
_PAYMENT_REQUIRED = 402  # OpenRouter: out of credits


class LLMError(RuntimeError):
    """A model call failed in a way the caller should turn into a buyer-review route."""


class BudgetExceededError(LLMError):
    """The configured API spend cap was reached; the run must stop."""


class MissingReplyError(LLMError):
    """Replay mode found no recorded reply for this request."""


class LLMReply(BaseModel):
    text: str
    cost_usd: float
    ms: float
    cached: bool


class LLMClient(Protocol):
    def complete(
        self,
        model: str,
        system: str,
        user: str,
        *,
        json_schema: dict[str, Any] | None = None,
        images: Sequence[bytes] = (),
    ) -> LLMReply: ...


def request_key(
    model: str,
    system: str,
    user: str,
    json_schema: dict[str, Any] | None,
    images: Sequence[bytes],
) -> str:
    """Stable hash of everything that can change a reply; names cache and recording files."""
    image_hash = hashlib.sha256(b"".join(images)).hexdigest()
    payload = json.dumps([model, system, user, json_schema, image_hash], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def _read_reply(path: Path, cached: bool) -> LLMReply | None:
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    return LLMReply(
        text=data["text"],
        cost_usd=data.get("cost_usd", 0.0),  # files written before this field existed have none
        ms=data.get("ms", 0.0),
        cached=cached,
    )


def _messages(system: str, user: str, images: Sequence[bytes]) -> list[dict[str, Any]]:
    if not images:
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]
    parts: list[dict[str, Any]] = [{"type": "text", "text": user}]
    for image in images:
        url = "data:image/png;base64," + base64.b64encode(image).decode()
        parts.append({"type": "image_url", "image_url": {"url": url}})
    return [{"role": "system", "content": system}, {"role": "user", "content": parts}]


def _reply_json(model: str, reply: LLMReply) -> str:
    """The file content of a cached or recorded reply: text plus what the call cost and took."""
    fields = {"model": model, "text": reply.text, "cost_usd": reply.cost_usd, "ms": reply.ms}
    return json.dumps(fields)


class OpenRouterClient:
    """OpenAI-compatible client for OpenRouter with disk cache, backoff and a spend cap."""

    def __init__(
        self,
        cfg: Config,
        *,
        record_dir: Path | None = None,
        client: openai.OpenAI | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.cfg = cfg
        self.cache_dir = Path(cfg.llm.cache_dir)
        self.record_dir = record_dir
        self._client = client
        self._sleep = sleep
        self._clock = clock
        self._last_call: dict[str, float] = {}  # model -> time of its last request
        self._pace_lock = threading.Lock()
        self._ledger = self.cache_dir / "spend_usd.txt"

    def api_key(self) -> str:
        """The key from the environment or .env; a clear error if it is missing."""
        key = os.environ.get(_KEY_NAME) or dotenv_values(".env").get(_KEY_NAME)
        if not key:
            raise LLMError(f"{_KEY_NAME} is not set: put it in the environment or in .env")
        return key

    def _openai(self) -> openai.OpenAI:
        if self._client is None:
            self._client = openai.OpenAI(
                base_url=self.cfg.llm.base_url,
                api_key=self.api_key(),
                timeout=self.cfg.llm.timeout_s,
                max_retries=0,
            )
        return self._client

    def spent_usd(self) -> float:
        """Total spend recorded so far, across runs."""
        if not self._ledger.exists():
            return 0.0
        try:
            spent = float(self._ledger.read_text())
        except ValueError as error:
            raise BudgetExceededError(f"spend ledger {self._ledger} is corrupt") from error
        if not math.isfinite(spent) or spent < 0:
            raise BudgetExceededError(f"spend ledger {self._ledger} is corrupt")
        return spent

    def _check_budget(self) -> None:
        cap = float(self.cfg.budget.max_api_spend_eur)  # compared 1:1 with USD (conservative)
        if self.spent_usd() >= cap:
            raise BudgetExceededError(
                f"API budget of {cap:.2f} reached: stopping before another call"
            )

    def _add_spend(self, cost: float) -> None:
        self._ledger.parent.mkdir(parents=True, exist_ok=True)
        with _LEDGER_LOCK:
            temp = self._ledger.with_suffix(".tmp")
            temp.write_text(str(self.spent_usd() + cost))
            temp.replace(self._ledger)

    def _pace(self, model: str) -> None:
        """Keep at least min_interval_s between two requests to the same model.

        The app's workers share one client: a thread reserves its slot under a lock, then waits.
        """
        with self._pace_lock:
            now = self._clock()
            last = self._last_call.get(model)
            start = now if last is None else max(now, last + self.cfg.llm.min_interval_s)
            self._last_call[model] = start
        if start > now:
            self._sleep(start - now)

    def _rate_limit_wait(self, error: openai.RateLimitError, attempt: int) -> float:
        """The server's Retry-After if it sent one, else a growing wait; capped."""
        header = error.response.headers.get("retry-after") if error.response is not None else None
        try:
            asked = float(header) if header is not None else None
        except ValueError:  # an HTTP date instead of seconds: fall back to our own wait
            asked = None
        if asked is not None and math.isnan(asked):
            asked = None
        wait = asked if asked is not None else self.cfg.llm.rate_limit_wait_s * 2.0**attempt
        return min(max(wait, 0.0), _MAX_WAIT_S)

    def _request(
        self, model: str, messages: list[dict[str, Any]], response_format: dict[str, Any]
    ) -> tuple[Any, float]:
        """One chat call: paced per model, with backoff on rate limits, timeouts and 5xx.
        Returns the response and the milliseconds the successful request took (no pacing, no waits).
        """
        errors = limits = 0
        while True:
            self._pace(model)
            try:
                completions: Any = self._openai().chat.completions
                started = self._clock()
                response = completions.create(
                    model=model,
                    messages=messages,
                    temperature=0,
                    response_format=response_format,
                    extra_body={"usage": {"include": True}},
                )
                return response, (self._clock() - started) * 1000
            except openai.RateLimitError as error:
                if limits == self.cfg.llm.max_rate_limit_retries:
                    raise LLMError(
                        f"model call rate-limited {limits + 1} times: {error}"
                    ) from error
                wait = self._rate_limit_wait(error, limits)
                limits += 1
                log.warning("llm_rate_limited", attempt=limits, wait_s=round(wait, 1))
            except (openai.InternalServerError, *_RETRYABLE) as error:
                if errors == self.cfg.llm.max_retries:
                    raise LLMError(
                        f"model call failed after {errors + 1} attempts: {error}"
                    ) from error
                wait = 2.0**errors
                errors += 1
                log.warning("llm_retry", attempt=errors, error=type(error).__name__)
            except openai.BadRequestError:
                raise  # _call may retry it with a simpler response format
            except openai.APIError as error:  # auth, permission, 402, 404, 422 ...: not retryable
                log.warning("llm_call_failed", error=type(error).__name__)
                message = f"model call failed ({type(error).__name__}): {str(error)[:200]}"
                if getattr(error, "status_code", None) == _PAYMENT_REQUIRED:
                    raise BudgetExceededError(f"provider is out of credits: {message}") from error
                raise LLMError(message) from error
            self._sleep(wait)

    def _call(
        self,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any] | None,
        images: Sequence[bytes],
    ) -> tuple[str, float, float]:
        formats: list[dict[str, Any]]
        if schema is None:
            formats = [{"type": "text"}]
        else:
            named = {"name": "reply", "strict": False, "schema": schema}
            formats = [{"type": "json_schema", "json_schema": named}, {"type": "json_object"}]
        messages = _messages(system, user, images)
        for position, response_format in enumerate(formats):
            try:
                response, ms = self._request(model, messages, response_format)
                break
            except openai.BadRequestError as error:  # model without json_schema support
                if position == len(formats) - 1:
                    raise LLMError(f"model rejected the request: {error}") from error
        if not response.choices or response.choices[0].message.content is None:
            raise LLMError("model returned an empty reply")
        usage = response.usage
        cost = getattr(usage, "cost", None)
        if cost is None:
            tokens = (usage.prompt_tokens + usage.completion_tokens) if usage else 0
            cost = tokens * _FALLBACK_USD_PER_TOKEN
        return response.choices[0].message.content, float(cost), ms

    def complete(
        self,
        model: str,
        system: str,
        user: str,
        *,
        json_schema: dict[str, Any] | None = None,
        images: Sequence[bytes] = (),
    ) -> LLMReply:
        """Return the model's reply: from the disk cache if seen before, else from the API."""
        name = request_key(model, system, user, json_schema, images) + ".json"
        hit = _read_reply(self.cache_dir / name, cached=True)
        if hit is None:
            self._check_budget()
            text, cost, ms = self._call(model, system, user, json_schema, images)
            self._add_spend(cost)
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            hit = LLMReply(text=text, cost_usd=cost, ms=ms, cached=False)
            (self.cache_dir / name).write_text(_reply_json(model, hit))
        if self.record_dir is not None:
            self.record_dir.mkdir(parents=True, exist_ok=True)
            (self.record_dir / name).write_text(_reply_json(model, hit))
        return hit


class RecordedClient:
    """Replays recorded replies only; a request nobody recorded is an error, never a guess."""

    def __init__(self, record_dir: Path) -> None:
        self.record_dir = record_dir

    def complete(
        self,
        model: str,
        system: str,
        user: str,
        *,
        json_schema: dict[str, Any] | None = None,
        images: Sequence[bytes] = (),
    ) -> LLMReply:
        """Return the recorded reply for this exact request."""
        key = request_key(model, system, user, json_schema, images)
        reply = _read_reply(self.record_dir / f"{key}.json", cached=True)
        if reply is None:
            raise MissingReplyError(
                f"no recorded reply for model {model} (request {key[:12]}) in {self.record_dir}: "
                "run `poagent record --split <split>` with an API key"
            )
        return reply


def key_available() -> bool:
    """True if an OpenRouter key is set (environment or .env); the key itself is not returned."""
    return bool(os.environ.get(_KEY_NAME) or dotenv_values(".env").get(_KEY_NAME))


def make_client(cfg: Config) -> LLMClient | None:
    """None for the offline rule extractor, a replay client for 'cached', OpenRouter for 'live'."""
    if cfg.extractor.mode == "rule":
        return None
    if cfg.extractor.mode == "cached":
        return RecordedClient(Path(cfg.extractor.record_dir))
    return OpenRouterClient(cfg)


def complete_model[T: BaseModel](
    client: LLMClient,
    model: str,
    system: str,
    user: str,
    schema_type: type[T],
    *,
    images: Sequence[bytes] = (),
) -> tuple[T, float, float]:
    """Ask for JSON, validate it, retry once with the validation error.
    Returns (value, cost in USD, model milliseconds of the requests made).
    """
    schema = schema_type.model_json_schema()
    reply = client.complete(model, system, user, json_schema=schema, images=images)
    cost = reply.cost_usd
    try:
        return schema_type.model_validate_json(reply.text), cost, reply.ms
    except ValidationError as error:
        problem = str(error)[:1500]
    retry_user = (
        f"{user}\n\nYour previous reply was invalid:\n{problem}\nReturn corrected JSON only."
    )
    retry = client.complete(model, system, retry_user, json_schema=schema, images=images)
    try:
        return (
            schema_type.model_validate_json(retry.text),
            cost + retry.cost_usd,
            reply.ms + retry.ms,
        )
    except ValidationError as error:
        raise LLMError(f"model reply is not valid after one retry: {str(error)[:300]}") from error
