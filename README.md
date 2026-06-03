# AI Idea Explorer

A graph-based idea exploration tool. Each node is a granular thought — your idea, an AI question, AI comment, or AI-generated idea. The AI helps you branch, critique, answer, and elaborate as you go.

## Run

**Backend** (port 8000):
```bash
cd backend && pip install -r requirements.txt && python main.py
```

**Frontend** (port 5173):
```bash
cd frontend && npm install && npm run dev
```

Then open http://localhost:5173.

## Interactions

- **Your idea (user node)** — `AI expand` to branch out, or `Add child` to write another thought yourself.
- **AI question** — `Answer` (write your own), `AI answer`, or `Rephrase`.
- **AI comment** — `Reply`, `Elaborate`, or `Counter`.
- **AI idea** — `Expand`, `Critique`, `Alternative`, or `Add child`.

All AI generations include the full ancestor chain so the model has context for what you've been exploring.
