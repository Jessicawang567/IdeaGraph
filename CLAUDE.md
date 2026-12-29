# IdeaGraph

A canvas where a rough idea grows into a graph of cards. React Flow frontend, small FastAPI backend.

## Layout
- `frontend/src/App.tsx`: the canvas and what each button does
- `frontend/src/lib/graph.ts`: card placement and tree helpers (pure functions, tested)
- `frontend/src/lib/useHistory.ts`: undo and redo
- `frontend/src/lib/storage.ts`: autosave in the browser, open and download files
- `frontend/src/lib/plan.ts`: the action plan: sample steps and export text
- `frontend/src/lib/demo.ts`: sample replies for visitors without an API key
- `backend/main.py`: the web API and the prompts
- `backend/ai.py`: the only file that calls Claude
- `render.yaml`: hosting. Visitors' keys go to `VITE_API_BASE`, so it must always be our own server

## Commands
- Backend (in `backend/`): `.venv\Scripts\python.exe -m uvicorn main:app --port 8000`
- Backend tests (in `backend/`): `.venv\Scripts\python.exe -m pytest -q`
- Frontend (in `frontend/`): `npm run dev`, `npm test`, `npm run build`

## Rules
- Never store, log or return a visitor's API key. It lives in page memory and is sent with one request at a time.
- Never spend the site owner's money: the backend has no API key of its own.
- Sample cards must always be labelled as samples.
- Every change to the graph must be undoable.
- A saved graph from an older version must still open.
- Done means the tests and the build pass, and you tried the change in the browser.
- Keep commits small. Ask before pushing, merging or deploying.
