# IdeaGraph

**Turn one rough idea into a map, then into a plan.** Write a thought on a card, branch it into questions, comments and new ideas with AI, and finish with steps you can tick off.

**[Try it live → jessicawang567-ideagraph.onrender.com](https://jessicawang567-ideagraph.onrender.com)**
<sub>Free to try, with no account or API key.</sub>

![Demo: an idea for a bike library is typed on a card, branches into a question, an idea and a comment, and becomes an action plan with two steps ticked off](docs/screenshots/demo.gif)

---

## What you can do

- **Branch any thought.** Ask for questions, critiques, answers or alternatives. New cards appear under yours and never replace them.
- **Turn the map into an action plan.** Get a short list of steps with rough times to tick off, copy or download.
- **Change your mind.** Adding, editing, moving and deleting can all be undone.
- **Pick up where you left off.** Your map saves in your browser as you work, and you can download it as a file.
- **Use real AI if you want it.** Demo mode gives prepared samples. Add your own Claude API key for replies about your idea.

| The map | The action plan |
|---|---|
| ![A map with seven cards about a bike library, neatly spaced under the main idea](docs/screenshots/map.png) | ![An action plan with five steps, two of them ticked](docs/screenshots/action-plan.png) |

<sub>The pictures show demo mode, so the replies are samples.</sub>

---

## How it works

```mermaid
flowchart LR
    B["Browser<br/>React + TypeScript<br/>map, undo, autosave, demo mode"] -- "only for live AI,<br/>with the visitor's key" --> A["FastAPI server<br/>checks and prompts"]
    A --> C["Claude API"]
```

The browser does almost everything. The server's only job is to turn a card or a map into a prompt, send it to Claude and check the reply.

## Design choices

**Why is there a demo mode?** Most visitors won't have an API key, and paying for everyone's AI use wasn't an option. Demo mode lets anyone try the whole app for free. Every sample is labelled, so nobody mistakes it for a real reply.

**Why are API keys never saved?** A key can spend someone's money. It stays in the page's memory, goes to the server with one request at a time and is forgotten on refresh. The server doesn't store or log it, and has no key of its own.

**Why save maps in the browser?** There are no accounts to create and no database of people's ideas to protect. The trade-off is that a map stays on one device unless you download it.

**Why do cards place themselves?** Replies vary in length, so fixed spacing made cards overlap. New cards now use the measured height of the cards around them and take the nearest free space.

## Problems found and fixed

These came up while testing and reviewing the app.

| Problem | Fix |
|---|---|
| An old tab could overwrite newer work when it closed | A tab only saves its own changes, and open tabs stay in sync |
| Dragging several cards filled the undo history with tiny steps | One drag is now one undo step |
| A summary could hide a card while someone was typing on it, losing the text | Unfinished text is kept until it's saved or cancelled |
| A 5 MB request could use over 600 MB of the server's memory | Requests over 500 KB are refused before they're read as data |
| The sample plan told people to answer questions they had already answered | It now checks which cards have replies |

---

## Run it on your computer

You need Python 3.11 or newer and Node.js 22.12 or newer.

```bash
./run.sh
```

On Windows, use Git Bash. Then open http://localhost:5173.

<details>
<summary>Start each half yourself</summary>

Server, in one terminal:

```bash
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt   # macOS and Linux: .venv/bin/python
.venv/Scripts/python -m uvicorn main:app --port 8000
```

Page, in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Demo mode works without the server. Optional settings are in `.env.example`.

</details>

### Tests

There are 81 automated tests. Claude is always faked in them, so they need no key and cost nothing.

```bash
cd backend && .venv/Scripts/python -m pytest
cd frontend && npm test
```

## Built with

| Part | Tools | Hosted on |
|---|---|---|
| Page | React 18, TypeScript, React Flow, Tailwind CSS, Vite | Render static site |
| Server | Python, FastAPI, Anthropic SDK | Render web service |

`render.yaml` sets up both on Render's free plan. The page is always on. The server sleeps when nobody uses it, so the first live AI reply can take about a minute. After a merge, choose Manual Deploy on Render to update the site.
