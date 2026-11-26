"""llm.py: the only network door. The openai client is replaced by a scripted fake."""

import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import openai
import pytest
from pydantic import BaseModel

from poagent.config import Config, load_config
from poagent.llm import (
    BudgetExceededError,
    LLMError,
    MissingReplyError,
    OpenRouterClient,
    RecordedClient,
    complete_model,
    make_client,
    request_key,
)

BASE = Path(__file__).parents[2]
REQUEST = httpx.Request("POST", "https://example.invalid/v1")


def _response(status: int, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, request=REQUEST, headers=headers)


def _reply(text: str, cost: float | None = 0.001) -> SimpleNamespace:
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5, cost=cost)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))], usage=usage
    )


class FakeOpenAI:
    """Plays a script: an item is a reply object or an exception to raise."""

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    base = load_config(BASE / "config.yaml")
    llm = base.llm.model_copy(update={"cache_dir": str(tmp_path / "cache"), "min_interval_s": 0.0})
    return base.model_copy(update={"llm": llm})  # pacing off unless a test turns it on


def make(
    cfg: Config, fake: FakeOpenAI, sleeps: list[float] | None = None, **kw: Any
) -> OpenRouterClient:
    sleeps = [] if sleeps is None else sleeps
    now = [0.0]  # a fake clock that moves only when the client sleeps

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    return OpenRouterClient(cfg, client=fake, sleep=sleep, clock=lambda: now[0], **kw)  # type: ignore[arg-type]


class Answer(BaseModel):
    value: int


def test_success_then_cache_hit(cfg: Config) -> None:
    fake = FakeOpenAI(_reply('{"value": 1}'))
    client = make(cfg, fake)
    first = client.complete("m", "sys", "user")
    second = client.complete("m", "sys", "user")
    assert (first.text, first.cached, first.cost_usd) == ('{"value": 1}', False, 0.001)
    assert (second.text, second.cached, second.cost_usd) == ('{"value": 1}', True, 0.001)
    assert len(fake.calls) == 1 and fake.calls[0]["temperature"] == 0
    assert client.spent_usd() == pytest.approx(0.001)


def test_cost_falls_back_to_a_token_estimate(cfg: Config) -> None:
    client = make(cfg, FakeOpenAI(_reply("x", cost=None)))
    assert client.complete("m", "s", "u").cost_usd == pytest.approx(15e-6)


def test_json_schema_is_requested_and_falls_back_to_json_object(cfg: Config) -> None:
    bad = openai.BadRequestError("no schema support", response=_response(400), body=None)
    fake = FakeOpenAI(bad, _reply("{}"))
    make(cfg, fake).complete("m", "s", "u", json_schema={"type": "object"})
    assert [c["response_format"]["type"] for c in fake.calls] == ["json_schema", "json_object"]


def test_images_are_sent_as_base64_and_change_the_cache_key(cfg: Config) -> None:
    fake = FakeOpenAI(_reply("a"), _reply("b"))
    client = make(cfg, fake)
    client.complete("m", "s", "u", images=[b"png-bytes"])
    client.complete("m", "s", "u")
    content = fake.calls[0]["messages"][1]["content"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert request_key("m", "s", "u", None, [b"x"]) != request_key("m", "s", "u", None, [])


@pytest.mark.parametrize(
    "failure",
    [
        openai.APITimeoutError(request=REQUEST),
        openai.InternalServerError("oops", response=_response(500), body=None),
    ],
    ids=["timeout", "server_error"],
)
def test_retries_with_exponential_backoff_then_gives_up(cfg: Config, failure: Exception) -> None:
    attempts = cfg.llm.max_retries + 1
    fake, sleeps = FakeOpenAI(*[failure] * attempts), []
    with pytest.raises(LLMError, match=f"after {attempts} attempts"):
        make(cfg, fake, sleeps).complete("m", "s", "u")
    assert sleeps == [2.0**i for i in range(cfg.llm.max_retries)]


def test_rate_limit_then_success(cfg: Config) -> None:
    limit = openai.RateLimitError("slow down", response=_response(429), body=None)
    fake, sleeps = FakeOpenAI(limit, _reply("ok")), []
    assert make(cfg, fake, sleeps).complete("m", "s", "u").text == "ok"
    assert sleeps == [cfg.llm.rate_limit_wait_s]  # no Retry-After: our own first wait


def _limit(retry_after: str | None = None) -> openai.RateLimitError:
    headers = {"retry-after": retry_after} if retry_after is not None else None
    return openai.RateLimitError("slow down", response=_response(429, headers), body=None)


@pytest.mark.parametrize(
    ("header", "expected"), [("7", 7.0), ("600", 60.0), ("Wed, 21 Oct 2027 07:28:00 GMT", None)]
)
def test_rate_limit_honours_retry_after_capped_at_a_minute(
    cfg: Config, header: str, expected: float | None
) -> None:
    fake, sleeps = FakeOpenAI(_limit(header), _reply("ok")), []
    assert make(cfg, fake, sleeps).complete("m", "s", "u").text == "ok"
    assert sleeps == [expected if expected is not None else cfg.llm.rate_limit_wait_s]


def test_rate_limits_wait_longer_each_time_then_give_up(cfg: Config) -> None:
    tries = cfg.llm.max_rate_limit_retries + 1
    fake, sleeps = FakeOpenAI(*[_limit()] * tries), []
    with pytest.raises(LLMError, match=f"rate-limited {tries} times"):
        make(cfg, fake, sleeps).complete("m", "s", "u")
    expected = [min(cfg.llm.rate_limit_wait_s * 2.0**i, 60.0) for i in range(tries - 1)]
    assert sleeps == expected


def test_calls_to_the_same_model_are_paced_other_models_are_not(cfg: Config) -> None:
    paced = cfg.model_copy(update={"llm": cfg.llm.model_copy(update={"min_interval_s": 3.5})})
    fake, sleeps = FakeOpenAI(_reply("a"), _reply("b"), _reply("c")), []
    client = make(paced, fake, sleeps)
    client.complete("m1", "s", "first")
    client.complete("m2", "s", "other model")  # no wait: a different model has its own limit
    client.complete("m1", "s", "second")  # same model straight after: waits the interval
    assert sleeps == [3.5]


def test_budget_cap_stops_before_the_next_call(cfg: Config) -> None:
    small = cfg.model_copy(
        update={"budget": cfg.budget.model_copy(update={"max_api_spend_eur": Decimal("0.002")})}
    )
    fake = FakeOpenAI(_reply("a", cost=0.0015), _reply("b", cost=0.0015), _reply("never"))
    client = make(small, fake)
    client.complete("m", "s", "1")
    client.complete("m", "s", "2")
    with pytest.raises(BudgetExceededError, match="budget"):
        client.complete("m", "s", "3")
    assert len(fake.calls) == 2


def test_missing_key_gives_a_clear_message_and_never_leaks_it(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(LLMError, match="OPENROUTER_API_KEY is not set"):
        OpenRouterClient(cfg).complete("m", "s", "u")
    (tmp_path / ".env").write_text("OPENROUTER_API_KEY=sk-from-dotenv\n")
    assert OpenRouterClient(cfg).api_key() == "sk-from-dotenv"
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret-123")
    broken = FakeOpenAI(*[openai.APITimeoutError(request=REQUEST)] * (cfg.llm.max_retries + 1))
    with pytest.raises(LLMError) as raised:
        make(cfg, broken).complete("m", "s", "u")
    assert "sk-secret-123" not in str(raised.value)


def test_complete_model_retries_once_with_the_validation_error(cfg: Config) -> None:
    fake = FakeOpenAI(_reply("not json"), _reply('{"value": 7}'))
    value, cost, _ms = complete_model(make(cfg, fake), "m", "s", "u", Answer)
    assert value.value == 7 and cost == pytest.approx(0.002)
    assert "previous reply was invalid" in fake.calls[1]["messages"][1]["content"]


def test_complete_model_fails_after_one_retry(cfg: Config) -> None:
    fake = FakeOpenAI(_reply('{"value": "x"}'), _reply("{}"))
    with pytest.raises(LLMError, match="not valid after one retry"):
        complete_model(make(cfg, fake), "m", "s", "u", Answer)
    assert len(fake.calls) == 2


def test_recording_then_replay_needs_no_key(cfg: Config, tmp_path: Path) -> None:
    record_dir = tmp_path / "recorded"
    make(cfg, FakeOpenAI(_reply("hello")), record_dir=record_dir).complete("m", "s", "u")
    replayed = RecordedClient(record_dir).complete("m", "s", "u")
    assert replayed.text == "hello" and replayed.cached
    assert json.loads(next(record_dir.glob("*.json")).read_text())["model"] == "m"


def test_replay_of_an_unrecorded_request_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(MissingReplyError, match="poagent record"):
        RecordedClient(tmp_path).complete("m", "s", "never recorded")


@pytest.mark.parametrize(
    ("mode", "kind"), [("rule", type(None)), ("cached", RecordedClient), ("live", OpenRouterClient)]
)
def test_make_client_follows_the_extractor_mode(cfg: Config, mode: str, kind: type) -> None:
    changed = cfg.model_copy(update={"extractor": cfg.extractor.model_copy(update={"mode": mode})})
    assert isinstance(make_client(changed), kind)


def test_a_recording_keeps_what_the_call_cost_and_took(cfg: Config, tmp_path: Path) -> None:
    ticks = iter([0.0, 10.0, 10.25])  # pacing note, request start, request end
    record_dir = tmp_path / "recorded"
    client = OpenRouterClient(
        cfg,
        client=FakeOpenAI(_reply("hello")),
        clock=lambda: next(ticks),
        record_dir=record_dir,  # type: ignore[arg-type]
    )
    client.complete("m", "s", "u")
    replayed = RecordedClient(record_dir).complete("m", "s", "u")
    assert (replayed.cost_usd, replayed.ms) == (0.001, pytest.approx(250.0))


def test_a_recording_from_before_cost_and_ms_were_kept_replays_with_zeros(tmp_path: Path) -> None:
    old = tmp_path / f"{request_key('m', 's', 'u', None, [])}.json"
    old.write_text(json.dumps({"model": "m", "text": "hello"}))
    replayed = RecordedClient(tmp_path).complete("m", "s", "u")
    assert (replayed.text, replayed.cost_usd, replayed.ms) == ("hello", 0.0, 0.0)
