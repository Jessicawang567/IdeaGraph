# AI Idea Explorer

> Think out loud on an infinite canvas — and let an AI think *with* you.

**AI Idea Explorer** turns a single rough thought into a living graph of ideas.
Every node is one granular piece of thinking — *your* idea, a question the AI
raises, a comment, or an AI‑generated idea. Click a node and the AI expands,
critiques, answers, or branches it, always using the surrounding context so its
suggestions stay on‑topic. The result is a visual map of how your thinking
evolves, instead of a wall of text.

![Node types: your idea, AI question, AI comment, AI idea](#) <!-- replace with a screenshot when you have one -->

---

## Features

- **Graph canvas** — pan, zoom, and drag nodes on a React Flow canvas with a minimap.
- **Four node types** — your ideas, AI questions, AI comments, and AI ideas, each colour‑coded.
- **Context‑aware AI** — every generation receives the full ancestor chain from the root to the current node.
- **Per‑node actions** — expand, critique, answer, rephrase, elaborate, counter, or branch alternatives.
- **Non‑destructive** — AI output always lands as *new* child nodes; your text is never overwritten.
- **Save & reload** — persist a graph to the backend and open it again later.

---

## How it works

```
┌──────────────┐     /api/*  (Vite proxy)   ┌─────────────────┐      ┌───────────────────────┐
│  Frontend    │  ───────────────────────▶  │  Backend         │ ───▶ │  AI backend            │
│  React + Vite│   localhost:5173 → :8000   │  FastAPI (:8000) │      │  vendor/ai_switch  →   │
│  React Flow  │  ◀───────────────────────  │                  │ ◀─── │  vendor/claude_code    │
└──────────────┘        JSON responses      └─────────────────┘      └──────────┬────────────┘
                                                                                 │ Anthropic-style API
                                                                                 ▼
                                                           Anthropic API  ·  or copilot-api proxy
```

- **Frontend** (`frontend/`) — React 18 + TypeScript + Vite + Tailwind. Calls the backend with relative `/api/*` requests; the Vite dev server proxies them to port 8000.
- **Backend** (`backend/main.py`) — FastAPI with a single AI endpoint plus save/open/health.
- **AI backend** (`vendor/`) — the app is **self‑contained**: the `ai_switch` and `claude_code` packages it needs are bundled under `vendor/`. They can talk to the LLM two ways: **(A)** directly with your own **Anthropic API key** (recommended — nothing else to run), or **(B)** through a local **copilot-api** proxy backed by a GitHub Copilot subscription.

---

## Prerequisites

| Tool | Version | Notes |
|------|---------|-------|
| **Python** | 3.11 or newer | Required by the bundled `claude_code` package. |
| **Node.js** | 18 or newer | Needed for the Vite frontend. |
| **An AI credential** | — | Either an **Anthropic API key** (recommended — get one at [console.anthropic.com](https://console.anthropic.com/)), **or** a running [`copilot-api`](https://github.com/ericc-ch/copilot-api) proxy with a GitHub Copilot subscription. |

> **The app does not ship any API keys.** You supply your own credential. The
> simplest option is an Anthropic API key — set `ANTHROPIC_API_KEY` and the app
> calls the Anthropic API directly, no extra services to run.

---

## Quick start

The fastest path uses an **Anthropic API key**. From the project folder:

```bash
# 1) Point the app at your Anthropic key
cp .env.example .env            # then edit .env and set ANTHROPIC_API_KEY=sk-ant-...
#   Windows PowerShell: Copy-Item .env.example .env

# 2) Backend (one terminal)
cd backend && pip install -r requirements.txt && python main.py

# 3) Frontend (a second terminal)
cd frontend && npm install && npm run dev
```

Open **http://localhost:5173** and start typing your idea.

> Prefer GitHub Copilot instead of an API key? See
> [Option B — copilot-api proxy](#option-b--copilot-api-proxy) below.

---

## Detailed setup guide

Follow these if the quick start didn't "just work".

### Step 1 — Choose an AI backend

The app needs one AI credential. Pick **one** of the two options.

#### Option A — Anthropic API key (recommended)

1. Create a key at **https://console.anthropic.com/** (it starts with `sk-ant-`).
2. In the **project root**, copy the example config and add your key:
   ```bash
   cp .env.example .env            # macOS / Linux / WSL
   # Copy-Item .env.example .env   # Windows PowerShell
   ```
   Then edit `.env`:
   ```ini
   ANTHROPIC_API_KEY=sk-ant-your-key-here
   # optional: ANTHROPIC_MODEL=claude-3-5-sonnet-latest
   ```
3. That's it — when `ANTHROPIC_API_KEY` is set the app auto-selects API-key mode.
   Skip to Step 2.

#### Option B — copilot-api proxy

Use this if you'd rather authenticate with a GitHub Copilot subscription.

```bash
npx copilot-api@latest start --port 4141
```

- On **first run** it prints a URL and a device code — open the URL, sign in to
  GitHub, and authorize. The proxy then stays running on `http://localhost:4141`.
- Enterprise/org Copilot seat? Add `--account-type enterprise`.
- List models your account can use: `npx copilot-api@latest models`. Put one in
  `.env` as `COPILOT_PROXY_MODEL=...` (the built-in default won't exist on a
  public proxy). Leave this terminal running.

### Step 2 — Set up and run the backend

In a second terminal:

```bash
cd backend

# (recommended) create an isolated environment
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux / WSL:
# source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

The backend starts on **http://localhost:8000**. Verify it:

```bash
curl http://localhost:8000/api/health      # -> {"ok":true}
```

### Step 3 — Set up and run the frontend

In a third terminal:

```bash
cd frontend
npm install
npm run dev
```

Vite serves the app on **http://localhost:5173** and proxies `/api` calls to the
backend automatically.

### Step 4 — If AI actions fail

If nodes show an error like *"LLM call failed"* when you click an AI action:

- **API-key mode** — confirm `ANTHROPIC_API_KEY` is set in `.env` (project root)
  and valid. If your account doesn't have the default model, set
  `ANTHROPIC_MODEL` to one it does. Restart the backend after editing `.env`.
- **Proxy mode** — make sure the `copilot-api` proxy is running and set
  `COPILOT_PROXY_MODEL` to a model it lists. Restart the backend.

### Step 5 — Use it

Open **http://localhost:5173**, type your starting idea into the root node, and
click **AI expand**.

---

## Configuration

All settings are **optional** and live in a `.env` file in the project root
(copy `.env.example` to get started). The app **auto-selects** its AI backend:
if `ANTHROPIC_API_KEY` is set it uses API-key mode, otherwise it falls back to
the copilot proxy. Force a choice with `AI_MODE`.

| Variable | Default | Purpose |
|----------|---------|---------|
| `ANTHROPIC_API_KEY` | — | **Recommended.** Your Anthropic key; enables direct API mode. |
| `ANTHROPIC_MODEL` | `claude-3-5-sonnet-latest` | Model to use in API-key mode. |
| `ANTHROPIC_BASE_URL` | Anthropic API | Optional Anthropic-compatible gateway URL. |
| `AI_MODE` | auto | Force a backend: `apikey`, `copilot`, or `trapi`. |
| `COPILOT_PROXY_BASE_URL` | `http://localhost:4141` | Where the copilot-api proxy is listening. |
| `COPILOT_PROXY_MODEL` | *(internal default)* | Set to a model your proxy exposes. |
| `BASE_CLAUDE_SANDBOX_DIR` | safe default | Working directory the AI agent treats as home. |

Advanced users can also switch to **Microsoft TRAPI** (Azure AD auth) with
`AI_MODE=trapi` — see the commented `TRAPI_*` block in `.env.example`. That mode
additionally needs `pip install azure-identity` and `az login`.

---

## Using the app

Each node type offers different AI actions:

- **Your idea** (user node) — **AI expand** to branch out, or **Add child** to write another thought yourself.
- **AI question** — **Answer** (write your own), **AI answer**, or **Rephrase**.
- **AI comment** — **Reply**, **Elaborate**, or **Counter**.
- **AI idea** — **Expand**, **Critique**, **Alternative**, or **Add child**.

Every AI generation includes the full ancestor chain (root → parent), so the
model always has the context of what you've been exploring. Use **Save** to
persist your graph and **Open** to reload it later.

---

## Project structure

```
ai-idea-graph-0603-12/
├── backend/             FastAPI app
│   ├── main.py          API endpoints + prompt construction
│   └── requirements.txt Python dependencies
├── frontend/            React + Vite + Tailwind UI
│   └── src/
│       ├── App.tsx      graph canvas + state
│       ├── lib/api.ts   calls to /api/*
│       └── components/  node, toolbar, sidebar, toasts…
├── vendor/              bundled AI backend (self-contained)
│   ├── ai_switch/       backend selector (apikey / copilot / TRAPI)
│   └── claude_code/     Anthropic-API client library
├── .env.example         optional configuration template
├── run.sh               one-command setup (macOS/Linux/WSL)
└── README.md
```

---

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| AI actions fail with *"LLM call failed"* or a 502 | Check your credential. **API-key mode:** is `ANTHROPIC_API_KEY` set/valid and is `ANTHROPIC_MODEL` one you can access? **Proxy mode:** is the proxy running and `COPILOT_PROXY_MODEL` valid? Restart the backend after editing `.env`. |
| *"API-key mode requires an Anthropic API key"* | `AI_MODE=apikey` (or auto-detect) but no key found. Set `ANTHROPIC_API_KEY` in `.env` at the project root. |
| `Connection refused` to `localhost:4141` | You're in proxy mode but the `copilot-api` proxy isn't running. Start it (Step 1, Option B) or switch to API-key mode. |
| Frontend loads but `/api` calls 404/500 | The backend isn't running on port 8000, or it crashed on startup — check that terminal. |
| `ModuleNotFoundError: ai_switch` / `claude_code` | Run the backend from inside `backend/` so it can find `../vendor`. Reinstall with `pip install -r requirements.txt`. |
| `python: command not found` | Use `python3` (and `python3 -m venv`). Ensure Python ≥ 3.11. |
| Port already in use | Stop whatever owns 8000/5173/4141, or change the port (backend: edit `main.py`; frontend: `vite.config.ts`; proxy: `--port`). |

---

## Notes

- The app stores saved graphs in `backend/_graph_store.json` (created on first save).
- The `vendor/` directory is bundled so the app runs without the original
  development repo. Treat it as third‑party code — edit `backend/` and
  `frontend/` for app changes.
- Never commit your real `.env` or any credentials.
