"""IdeaGraph backend.

Two AI endpoints: ``POST /api/generate`` asks Claude for new cards, and
``POST /api/plan`` turns a whole map into steps. Graphs are saved in the visitor's browser, not here.
"""
import os

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Literal, Optional

from ai import AIError, ask_claude, ask_for_steps

load_dotenv()

app = FastAPI(title="IdeaGraph")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173").split(",")
        if origin.strip()
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Claude-Key"],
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


MAX_TEXT = 5000


class ContextCard(BaseModel):
    kind: NodeKind
    text: str = Field(max_length=MAX_TEXT)


class GenerateRequest(BaseModel):
    action: ActionKind
    node_kind: NodeKind
    node_text: str = Field(min_length=1, max_length=MAX_TEXT)
    ancestors: list[ContextCard] = Field(default_factory=list, max_length=200)
    descendants: list[ContextCard] = Field(default_factory=list, max_length=500)
    root_topic: Optional[str] = Field(default=None, max_length=MAX_TEXT)


class GeneratedChild(BaseModel):
    kind: NodeKind
    text: str


class GenerateResponse(BaseModel):
    children: list[GeneratedChild]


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
        "instruction": "Write a short CONTENT summary of the current node and everything branching from it.",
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


def _card_lines(cards: list[ContextCard]) -> str:
    return "\n".join(f"- {KIND_LABEL[c.kind]}: {c.text}" for c in cards) or "(none)"


def build_prompt(req: GenerateRequest) -> str:
    spec = ACTION_SPECS[req.action]
    allowed_kinds = ", ".join(sorted(set(spec["out_kinds"])))
    below = ""
    if req.descendants:
        below = f"\nCards branching from the current node:\n{_card_lines(req.descendants)}\n"

    return f"""You are helping a user explore ideas in a graph. Each new piece you write becomes a card attached to the current node.

Root topic: {req.root_topic or "(none)"}

Cards from the root down to the current node's parent:
{_card_lines(req.ancestors)}

Current node ({KIND_LABEL[req.node_kind]}):
{req.node_text}
{below}
Task: {spec['instruction']}

Write at most {spec['count']} card(s). For each card:
- `kind` is one of: {allowed_kinds}. QUESTION is ai-question, COMMENT is ai-comment, CONTENT is ai-content.
- `text` is 1-3 short sentences, under 280 characters, in plain text.
- An ai-question ends with "?".
"""


def visitor_key(header: Optional[str]) -> str:
    """The visitor's own key, or an error. There is no other key to fall back on."""
    key = (header or "").strip()
    if not key:
        raise HTTPException(401, "Add your Claude API key to use live AI.")
    if not key.isascii() or not key.isprintable():
        raise HTTPException(401, "That doesn't look like a Claude API key.")
    return key


@app.post("/api/generate", response_model=GenerateResponse)
async def generate(
    req: GenerateRequest, x_claude_key: Optional[str] = Header(default=None)
) -> GenerateResponse:
    key = visitor_key(x_claude_key)
    if not req.node_text.strip():
        raise HTTPException(422, "Write something on the card first.")

    try:
        replies = await ask_claude(build_prompt(req), key)
    except AIError as e:
        raise HTTPException(e.status, e.message) from None

    spec = ACTION_SPECS[req.action]
    children = []
    for reply in replies[: spec["count"]]:
        text = reply.text.strip()
        if not text:
            continue
        kind = reply.kind.strip().lower()
        if kind not in spec["out_kinds"]:
            kind = spec["out_kinds"][0]
        children.append(GeneratedChild(kind=kind, text=text))
    if not children:
        raise HTTPException(502, "Claude sent back an empty reply. Try again.")
    return GenerateResponse(children=children)


# ---------------------------------------------------------------------------
# Action plan
# ---------------------------------------------------------------------------

MAX_STEPS = 8
MAX_MAP = 100_000  # characters in all cards together


class PlanCard(ContextCard):
    depth: int = Field(ge=0, le=1000)


class PlanRequest(BaseModel):
    topic: str = Field(default="", max_length=MAX_TEXT)
    cards: list[PlanCard] = Field(min_length=1, max_length=500)


class PlanStep(BaseModel):
    text: str
    time: str


class PlanResponse(BaseModel):
    steps: list[PlanStep]


def build_plan_prompt(req: PlanRequest) -> str:
    cards = "\n".join(f"{'  ' * min(c.depth, 20)}- {KIND_LABEL[c.kind]}: {c.text}" for c in req.cards)
    return f"""Turn this person's idea map into an action plan they can follow.

Topic: {req.topic.strip() or "(none)"}

The map, with each card indented under the card it came from:
{cards}

Write 4 to {MAX_STEPS} steps in the order to do them. For each step:
- `text` is one specific action, starting with a verb, under 160 characters, in plain text without a number.
- `time` is a rough guess at how long it takes, such as "20 min" or "2 days".

The first step is something they can finish today. Use what is on the map: settle important open questions early, and deal with serious problems the comments raise. Where the map offers alternatives, include a step to choose between them. Don't invent facts, names or prices.
"""


@app.post("/api/plan", response_model=PlanResponse)
async def plan(req: PlanRequest, x_claude_key: Optional[str] = Header(default=None)) -> PlanResponse:
    key = visitor_key(x_claude_key)
    if not any(c.text.strip() for c in req.cards):
        raise HTTPException(422, "Write something on a card first.")
    if sum(len(c.text) for c in req.cards) > MAX_MAP:
        raise HTTPException(422, "This map is too big to turn into one plan. Remove some cards first.")

    try:
        written = await ask_for_steps(build_plan_prompt(req), key)
    except AIError as e:
        raise HTTPException(e.status, e.message) from None

    steps = [PlanStep(text=s.text.strip(), time=s.time.strip()) for s in written if s.text.strip()]
    if not steps:
        raise HTTPException(502, "Claude sent back an empty plan. Try again.")
    return PlanResponse(steps=steps[:MAX_STEPS])


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
