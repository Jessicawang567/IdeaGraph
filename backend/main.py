"""AI Idea Explorer backend.

Single endpoint ``POST /api/generate`` that, given the current node and the
requested action, asks the LLM to produce 1+ new pieces of content to attach
as children in the idea graph.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
from typing import List, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# Wire up the AI backend (`ai_switch` + its `claude_code` dependency).
#
# For a shippable, self-contained app these are vendored under ``vendor/``
# (see vendor/ai_switch and vendor/claude_code). We add that directory to
# ``sys.path`` so ``import ai_switch`` and ``import claude_code`` resolve to
# the bundled copies. If the vendored copy is absent (e.g. running straight
# from the original dev checkout) we fall back to the in-repo location two
# directories up.
_APP_ROOT = pathlib.Path(__file__).resolve().parent.parent  # ai-idea-graph-0603-12/
_VENDOR_DIR = _APP_ROOT / "vendor"
if (_VENDOR_DIR / "ai_switch").is_dir():
    sys.path.insert(0, str(_VENDOR_DIR))
else:  # dev-checkout fallback: playground/ai_switch + prototype-v2/base_claude
    sys.path.insert(0, str(_APP_ROOT.parent))
from ai_switch import get_base_claude_client  # noqa: E402


def _select_ai_mode() -> str:
    """Pick which AI backend to talk to.

    Resolution order:
      1. Explicit ``AI_MODE`` env var — ``"apikey"`` (direct Anthropic API),
         ``"copilot"`` (local copilot-api proxy), or ``"trapi"``.
      2. Auto: if ``ANTHROPIC_API_KEY`` is set, use direct API-key mode — the
         simplest path for a fresh clone (no proxy needed).
      3. Fallback: the copilot-api proxy.
    """
    mode = os.environ.get("AI_MODE", "").strip().lower()
    if mode:
        return mode
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "apikey"
    return "copilot"


app = FastAPI(title="AI Idea Explorer")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

NodeKind = Literal["user", "ai-question", "ai-comment", "ai-content"]

ActionKind = Literal[
    # user node
    "ai-expand",
    # ai-question
    "ai-answer",
    "rephrase-question",
    # ai-comment
    "ai-elaborate",
    "ai-counter",
    # ai-content
    "expand",
    "critique",
    "branch-alternative",
    # generic
    "summarize",
]


class Ancestor(BaseModel):
    kind: NodeKind
    text: str


class GenerateRequest(BaseModel):
    action: ActionKind
    node_kind: NodeKind
    node_text: str
    ancestors: List[Ancestor] = Field(default_factory=list)
    root_topic: Optional[str] = None


class GeneratedChild(BaseModel):
    kind: NodeKind
    text: str


class GenerateResponse(BaseModel):
    children: List[GeneratedChild]


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

ACTION_SPECS: dict[ActionKind, dict] = {
    "ai-expand": {
        "instruction": (
            "Expand the user's idea below into 2-3 short follow-ups. Mix the kinds: "
            "ideally one probing QUESTION, one short CONTENT idea that builds on it, "
            "and optionally one COMMENT/observation."
        ),
        "out_kinds": ["ai-question", "ai-content", "ai-comment"],
        "count": 3,
    },
    "ai-answer": {
        "instruction": "Answer the question below concisely (2-4 sentences) as a CONTENT node.",
        "out_kinds": ["ai-content"],
        "count": 1,
    },
    "rephrase-question": {
        "instruction": "Rephrase the question below as a sharper, more specific QUESTION.",
        "out_kinds": ["ai-question"],
        "count": 1,
    },
    "ai-elaborate": {
        "instruction": "Elaborate on the comment below with one short CONTENT node giving more detail or evidence.",
        "out_kinds": ["ai-content"],
        "count": 1,
    },
    "ai-counter": {
        "instruction": "Offer a thoughtful COUNTER-COMMENT pushing back on the comment below.",
        "out_kinds": ["ai-comment"],
        "count": 1,
    },
    "expand": {
        "instruction": "Expand the idea below into 2 deeper CONTENT sub-points.",
        "out_kinds": ["ai-content", "ai-content"],
        "count": 2,
    },
    "critique": {
        "instruction": "Critique the idea below with one sharp COMMENT identifying its biggest weakness.",
        "out_kinds": ["ai-comment"],
        "count": 1,
    },
    "branch-alternative": {
        "instruction": "Propose one ALTERNATIVE CONTENT idea that diverges from the one below.",
        "out_kinds": ["ai-content"],
        "count": 1,
    },
    "summarize": {
        "instruction": "Write a short CONTENT summary capturing the essence of the node and its ancestors.",
        "out_kinds": ["ai-content"],
        "count": 1,
    },
}


KIND_LABEL = {
    "user": "USER_IDEA",
    "ai-question": "QUESTION",
    "ai-comment": "COMMENT",
    "ai-content": "CONTENT",
}


def build_prompt(req: GenerateRequest) -> str:
    spec = ACTION_SPECS[req.action]
    ctx_lines = []
    if req.root_topic:
        ctx_lines.append(f"Root topic: {req.root_topic}")
    for i, a in enumerate(req.ancestors):
        ctx_lines.append(f"  ancestor[{i}] ({KIND_LABEL[a.kind]}): {a.text}")
    ctx_block = "\n".join(ctx_lines) if ctx_lines else "(no ancestors)"

    allowed_kinds = ", ".join(sorted(set(spec["out_kinds"])))
    n = spec["count"]

    return f"""You are helping a user explore ideas in a knowledge graph. Each new piece you create becomes a child node.

Context (ancestors from root to parent):
{ctx_block}

Current node ({KIND_LABEL[req.node_kind]}):
{req.node_text}

Task: {spec['instruction']}

Reply with ONLY a JSON array of {n} object(s), each shaped like:
  {{"kind": "<one of: {allowed_kinds}>", "text": "<short, ~1-3 sentences>"}}

Rules:
- QUESTION nodes must end with '?'.
- Keep each `text` under 280 characters.
- No preamble, no markdown fences, just the JSON array.
"""


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------

async def _collect_text(prompt: str) -> str:
    client = get_base_claude_client(_select_ai_mode())
    chunks: list[str] = []
    async for event in client.query(prompt, max_turns=1):
        # Best-effort extraction across possible event shapes.
        # ai_switch yields dataclass events like AssistantTextDelta(content=...),
        # plus UsageUpdate / TurnComplete which should be ignored.
        ev_type = getattr(event, "type", None) or (
            event.get("type") if isinstance(event, dict) else None
        )
        # Only collect text-bearing events; skip usage/turn-complete/etc.
        if ev_type and ev_type not in (
            "assistant_text_delta",
            "assistant_message",
            "text",
            "content_block_delta",
            "message",
        ):
            continue

        if isinstance(event, dict):
            for key in ("content", "text", "delta", "message"):
                v = event.get(key)
                if isinstance(v, str):
                    chunks.append(v)
                elif isinstance(v, dict) and isinstance(v.get("text"), str):
                    chunks.append(v["text"])
                elif isinstance(v, list):
                    for item in v:
                        if isinstance(item, dict) and isinstance(item.get("text"), str):
                            chunks.append(item["text"])
        else:
            for attr in ("content", "text", "delta"):
                v = getattr(event, attr, None)
                if isinstance(v, str):
                    chunks.append(v)
                    break
    return "".join(chunks).strip()


def _extract_json_array(raw: str) -> list:
    s = raw.strip()
    # strip code fences if present
    if s.startswith("```"):
        s = s.strip("`")
        # drop optional leading language tag
        nl = s.find("\n")
        if nl != -1:
            s = s[nl + 1 :]
        if s.endswith("```"):
            s = s[:-3]
    # find first '[' and last ']'
    lb, rb = s.find("["), s.rfind("]")
    if lb != -1 and rb != -1 and rb > lb:
        s = s[lb : rb + 1]
    return json.loads(s)


@app.post("/api/generate", response_model=GenerateResponse)
async def generate(req: GenerateRequest) -> GenerateResponse:
    if req.action not in ACTION_SPECS:
        raise HTTPException(400, f"Unknown action {req.action}")
    prompt = build_prompt(req)
    try:
        raw = await _collect_text(prompt)
    except Exception as e:  # pragma: no cover
        raise HTTPException(502, f"LLM call failed: {e}")
    if not raw:
        raise HTTPException(502, "Empty response from LLM")
    try:
        arr = _extract_json_array(raw)
    except Exception:
        # fallback: treat the whole reply as one CONTENT node
        return GenerateResponse(children=[GeneratedChild(kind="ai-content", text=raw[:280])])

    children: list[GeneratedChild] = []
    spec = ACTION_SPECS[req.action]
    allowed = set(spec["out_kinds"])
    for item in arr if isinstance(arr, list) else []:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind", "ai-content")
        if kind not in allowed:
            kind = next(iter(allowed))
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        children.append(GeneratedChild(kind=kind, text=text[:500]))

    if not children:
        children.append(GeneratedChild(kind="ai-content", text=raw[:280]))
    return GenerateResponse(children=children)


_GRAPH_STORE = pathlib.Path(__file__).resolve().parent / "_graph_store.json"


class SaveRequest(BaseModel):
    graph: dict
    name: Optional[str] = "default"


@app.post("/api/save")
def save_graph(req: SaveRequest) -> dict:
    try:
        data = {}
        if _GRAPH_STORE.exists():
            try:
                data = json.loads(_GRAPH_STORE.read_text())
            except Exception:
                data = {}
        data[req.name or "default"] = req.graph
        _GRAPH_STORE.write_text(json.dumps(data, indent=2))
        return {"ok": True, "name": req.name or "default"}
    except Exception as e:
        raise HTTPException(500, f"Save failed: {e}")


@app.get("/api/open")
def open_graph(name: str = "default") -> dict:
    if not _GRAPH_STORE.exists():
        raise HTTPException(404, "No saved graph")
    try:
        data = json.loads(_GRAPH_STORE.read_text())
    except Exception as e:
        raise HTTPException(500, f"Read failed: {e}")
    if name not in data:
        raise HTTPException(404, f"No graph named {name!r}")
    return {"graph": data[name], "name": name}


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
