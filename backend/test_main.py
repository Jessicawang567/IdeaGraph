"""Backend tests. Claude is always faked: no key is needed and nothing is billed."""
import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

import ai
import main
from ai import AIError, Replies, Reply, Step, Steps

client = TestClient(main.app)
KEY = {"X-Claude-Key": "test-key"}


def body(**changes):
    return {"action": "ai-expand", "node_kind": "user", "node_text": "A bike library", **changes}


@pytest.fixture
def fake_claude(monkeypatch):
    """Replace ask_claude; returns what it was called with and lets tests set the reply."""
    state = {"reply": [Reply(kind="ai-question", text="Who is it for?")], "calls": []}

    async def fake(prompt, api_key):
        state["calls"].append((prompt, api_key))
        if isinstance(state["reply"], Exception):
            raise state["reply"]
        return state["reply"]

    monkeypatch.setattr(main, "ask_claude", fake)
    return state


def test_health():
    assert client.get("/api/health").json() == {"ok": True}


def test_returns_cards_and_uses_the_visitors_key(fake_claude):
    r = client.post("/api/generate", json=body(), headers=KEY)
    assert r.status_code == 200
    assert r.json() == {"children": [{"kind": "ai-question", "text": "Who is it for?"}]}
    prompt, key = fake_claude["calls"][0]
    assert key == "test-key"
    assert "A bike library" in prompt


@pytest.mark.parametrize("headers", [{}, {"X-Claude-Key": "  "}])
def test_no_key_never_calls_claude(fake_claude, monkeypatch, headers):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "owner-key")
    assert client.post("/api/generate", json=body(), headers=headers).status_code == 401
    assert fake_claude["calls"] == []


def test_errors_reach_the_visitor_without_the_key(fake_claude):
    fake_claude["reply"] = AIError(429, "Too many requests")
    r = client.post("/api/generate", json=body(), headers=KEY)
    assert r.status_code == 429
    assert r.json()["detail"] == "Too many requests"
    assert "test-key" not in r.text


def test_wrong_kinds_blank_cards_and_extras_are_cleaned_up(fake_claude):
    fake_claude["reply"] = [
        Reply(kind="AI-Comment", text="Good start."),
        Reply(kind="poem", text="Roses are red"),
        Reply(kind="ai-content", text="   "),
        Reply(kind="ai-content", text="One too many"),
    ]
    cards = client.post("/api/generate", json=body(), headers=KEY).json()["children"]
    assert cards == [
        {"kind": "ai-comment", "text": "Good start."},
        {"kind": "ai-question", "text": "Roses are red"},
    ]


def test_empty_reply_is_an_error(fake_claude):
    fake_claude["reply"] = []
    assert client.post("/api/generate", json=body(), headers=KEY).status_code == 502


@pytest.mark.parametrize("text", ["", "   ", "x" * 5001])
def test_bad_card_text_is_refused(fake_claude, text):
    assert client.post("/api/generate", json=body(node_text=text), headers=KEY).status_code == 422
    assert fake_claude["calls"] == []


def test_summary_describes_the_branch_as_below_the_card():
    prompt = main.build_prompt(
        main.GenerateRequest(
            **body(action="summarize", descendants=[{"kind": "ai-content", "text": "Lend by the week"}])
        )
    )
    above, below = prompt.split("Cards branching from the current node:")
    assert "Lend by the week" in below
    assert "Lend by the week" not in above


def test_every_action_has_instructions():
    for action in main.ActionKind.__args__:
        assert main.build_prompt(main.GenerateRequest(**body(action=action)))


def test_oversized_requests_are_refused_before_parsing(fake_claude):
    chunks = (b"[" + b"{}," * 100_000 for _ in range(1000))  # no Content-Length
    r = client.post("/api/generate", content=chunks, headers={**KEY, "Origin": "http://localhost:5173"})
    assert r.status_code == 413
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_the_largest_allowed_map_fits_in_any_language(fake_claude):
    branch = [{"kind": "user", "text": "🚲" * 4900}] * 20
    assert client.post("/api/generate", json=body(descendants=branch), headers=KEY).status_code == 200


def test_too_much_text_in_a_branch_is_refused(fake_claude):
    branch = [{"kind": "user", "text": "x" * 5000}] * 21
    r = client.post("/api/generate", json=body(descendants=branch), headers=KEY)
    assert r.status_code == 422 and "too long" in r.json()["detail"]
    assert fake_claude["calls"] == []


def test_errors_do_not_send_the_text_back():
    r = client.post("/api/generate", json=body(node_text="private " * 1000), headers=KEY)
    assert r.status_code == 422
    assert "private" not in r.text and isinstance(r.json()["detail"], list)


# --- Action plan ------------------------------------------------------------


def plan_body(**changes):
    cards = [
        {"kind": "user", "text": "A bike library", "depth": 0},
        {"kind": "ai-question", "text": "Who is it for?", "depth": 1},
    ]
    return {"topic": "Cycling", "cards": cards, **changes}


@pytest.fixture
def fake_steps(monkeypatch):
    state = {"reply": [Step(text="Ask three neighbours", time="1 hour")], "calls": []}

    async def fake(prompt, api_key):
        state["calls"].append((prompt, api_key))
        if isinstance(state["reply"], Exception):
            raise state["reply"]
        return state["reply"]

    monkeypatch.setattr(main, "ask_for_steps", fake)
    return state


def test_plan_uses_the_whole_map_and_the_visitors_key(fake_steps):
    r = client.post("/api/plan", json=plan_body(), headers=KEY)
    assert r.json() == {"steps": [{"text": "Ask three neighbours", "time": "1 hour"}]}
    prompt, key = fake_steps["calls"][0]
    assert key == "test-key"
    assert "- USER_IDEA: A bike library\n  - QUESTION: Who is it for?" in prompt


def test_plan_without_a_key_never_calls_claude(fake_steps, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "owner-key")
    assert client.post("/api/plan", json=plan_body()).status_code == 401
    assert fake_steps["calls"] == []


@pytest.mark.parametrize(
    "cards",
    [
        [],
        [{"kind": "user", "text": "  ", "depth": 0}],
        [{"kind": "user", "text": "x" * 5000, "depth": 0}] * 21,
    ],
)
def test_empty_or_huge_maps_are_refused(fake_steps, cards):
    assert client.post("/api/plan", json=plan_body(cards=cards), headers=KEY).status_code == 422
    assert fake_steps["calls"] == []


def test_odd_plans_are_cleaned_up(fake_steps):
    fake_steps["reply"] = [Step(text="  ", time="1 min")] + [Step(text=f" Step {i} ", time="") for i in range(20)]
    steps = client.post("/api/plan", json=plan_body(), headers=KEY).json()["steps"]
    assert [s["text"] for s in steps] == [f"Step {i}" for i in range(8)]


def test_plan_problems_are_clear(fake_steps):
    fake_steps["reply"] = []
    assert client.post("/api/plan", json=plan_body(), headers=KEY).status_code == 502
    fake_steps["reply"] = AIError(429, "Too many requests")
    r = client.post("/api/plan", json=plan_body(), headers=KEY)
    assert (r.status_code, r.json()["detail"]) == (429, "Too many requests")


# --- ai.py, with the network replaced -------------------------------------


def use_network(monkeypatch, handler):
    real = anthropic.AsyncAnthropic

    def fake_client(**kwargs):
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
        return real(**kwargs, http_client=http, max_retries=0)

    monkeypatch.setattr(ai.anthropic, "AsyncAnthropic", fake_client)


def message(text, stop_reason="end_turn"):
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": text}] if text is not None else [],
        "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def test_full_request_to_claude(monkeypatch):
    seen = {}

    def handler(request):
        seen["key"] = request.headers["authorization"]
        seen["body"] = request.content.decode()
        reply = Replies(cards=[Reply(kind="ai-content", text="Lend by the week")])
        return httpx2.Response(200, json=message(reply.model_dump_json()))

    use_network(monkeypatch, handler)
    r = client.post("/api/generate", json=body(), headers=KEY)
    assert r.json() == {"children": [{"kind": "ai-content", "text": "Lend by the week"}]}
    assert seen["key"] == "Bearer test-key"
    assert "claude-haiku-5-5" in seen["body"] and "json_schema" in seen["body"]


@pytest.mark.parametrize(
    "response, status",
    [
        ((401, {"type": "error", "error": {"type": "authentication_error", "message": "bad"}}), 401),
        ((403, {"type": "error", "error": {"type": "permission_error", "message": "no"}}), 403),
        ((429, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow"}}), 429),
        ((400, {"type": "error", "error": {"type": "invalid_request_error", "message": "credit"}}), 502),
        ((529, {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}), 502),
        ((200, message("not json")), 502),
        ((200, message('{"cards": [{"kind": "ai-con', "max_tokens")), 502),
        ((200, message(None, "refusal")), 422),
    ],
)
def test_claude_problems_become_clear_errors(monkeypatch, response, status):
    code, payload = response
    use_network(monkeypatch, lambda request: httpx2.Response(code, json=payload))
    r = client.post("/api/generate", json=body(), headers=KEY)
    assert r.status_code == status
    assert isinstance(r.json()["detail"], str)
    assert "test-key" not in r.text


def test_full_plan_request_to_claude(monkeypatch):
    reply = Steps(steps=[Step(text="Ask three neighbours", time="1 hour")]).model_dump_json()
    use_network(monkeypatch, lambda request: httpx2.Response(200, json=message(reply)))
    r = client.post("/api/plan", json=plan_body(), headers=KEY)
    assert r.json() == {"steps": [{"text": "Ask three neighbours", "time": "1 hour"}]}


@pytest.mark.parametrize(
    "text", ["not json", "[]", '{"steps": "none"}', '{"steps": [{"text": 5}]}', '{"steps": []}', '{"cards": []}']
)
def test_broken_plans_from_claude(monkeypatch, text):
    use_network(monkeypatch, lambda request: httpx2.Response(200, json=message(text)))
    assert client.post("/api/plan", json=plan_body(), headers=KEY).status_code == 502


def test_no_connection(monkeypatch):
    def handler(request):
        raise httpx2.ConnectError("offline")

    use_network(monkeypatch, handler)
    assert client.post("/api/generate", json=body(), headers=KEY).status_code == 502
