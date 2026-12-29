# IdeaGraph

Turn one rough idea into a map of questions, comments and new ideas, with AI helping you branch out.

**[Try it live → jessicawang567-ideagraph.onrender.com](https://jessicawang567-ideagraph.onrender.com)**

![An idea about a bike library branching into a question, ideas and a comment](docs/screenshots/map.jpg)

## What it does

- **Branch ideas on a canvas.** Each card is one thought. Expand it, critique it, answer it or explore an alternative.
- **AI adds, never overwrites.** New cards appear under yours, and AI cards are marked.
- **Turn it into an action plan.** Get a short list of steps to tick off, then copy or download it.
- **Nothing gets lost.** Every change can be undone, and your graph saves in your browser as you work.
- **Take it with you.** Download a graph as a file and open it again later.
- **Try it for free.** Demo mode uses prepared sample replies. Add your own Claude API key for real ones.

![The action plan made from that map, with five steps to tick off](docs/screenshots/action-plan.jpg)

The pictures show demo mode, so the replies are samples.

## Your API key

The key stays in the page's memory until you refresh. It passes through the backend with each request to reach Claude, and is never saved or logged. You pay Anthropic for what you use.

## Run it on your computer

You need Python 3.11 or newer and Node.js 22.12 or newer.

Backend, in one terminal:

```bash
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt   # macOS and Linux: .venv/bin/python
.venv/Scripts/python -m uvicorn main:app --port 8000
```

Frontend, in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Or run `./run.sh` (in Git Bash on Windows) to do all of this at once.

Then open http://localhost:5173. Demo mode works without the backend.

## Tests

```bash
cd backend && .venv/Scripts/python -m pytest
cd frontend && npm test
```

## How it was made

Claude Code agents wrote most of this version. I set the goals and limits, tried the result and approved each stage. One agent built each part and a different one reviewed it before it was saved. The project rules and the reviewer's instructions are in `CLAUDE.md` and `.claude/agents/`.

## Hosting

`render.yaml` sets up both halves on Render's free plan. The page is always on. The server for live AI sleeps when nobody uses it, so the first live reply can take about a minute. After a merge, choose Manual Deploy on Render to update the site.

## Built with

React, TypeScript, React Flow, Tailwind CSS and Vite on the front. FastAPI and the Anthropic SDK on the back.

Optional settings are listed in `.env.example`. Set `VITE_API_BASE` when building the frontend if the backend runs at another address.
