# Cycle 1 — research-swe-eval
_2026-06-03 12:50:58 → 2026-06-03 13:05:32  ·  14m33s  ·  $5.2214_

## Prototype
- Files: +34 created · ~1 modified · -0 deleted  (LOC +1847 / -0)
- SWE time: 5m18s  ·  diff range: `3381a6af9939df5d015ae76b6ee292407a931d1b..43fc3b3`
- SWE tools: Write×22, Bash×7

**Created:**
- `README.md`
- `backend/main.py`
- `backend/requirements.txt`
- `eval_backend.log`
- `eval_explore.json`
- `eval_explore/step_000_initial.png`
- `eval_explore/step_001.png`
- `eval_explore/step_006.png`
- `eval_explore/step_007.png`
- `eval_explore/step_008.png`
- `eval_frontend.log`
- `eval_layout.json`
- `eval_probe.json`
- `eval_probe_mobile.json`
- `eval_screenshot.png`
- `eval_screenshot_mobile.png`
- `frontend/index.html`
- `frontend/package.json`
- `frontend/postcss.config.js`
- `frontend/src/App.tsx`
- `frontend/src/components/Button.tsx`
- `frontend/src/components/EmptyState.tsx`
- `frontend/src/components/IdeaNode.tsx`
- `frontend/src/components/Sidebar.tsx`
- `frontend/src/components/Toast.tsx`
- `frontend/src/components/Toolbar.tsx`
- `frontend/src/index.css`
- `frontend/src/lib/api.ts`
- `frontend/src/lib/types.ts`
- `frontend/src/lib/utils.ts`
- `frontend/src/main.tsx`
- `frontend/tailwind.config.js`
- `frontend/tsconfig.json`
- `frontend/vite.config.ts`

**Modified:**
- `progress.md`

**SWE final output (tail):**

```
/icon-coded per kind (user/question/comment/idea), with editing, delete, loading spinner, and **kind-specific action buttons** (per your clarification):
  - User node → `AI expand`, `Add child`
  - AI question → `Answer` (user), `AI answer`, `Rephrase`
  - AI comment → `Reply` (user), `Elaborate`, `Counter`
  - AI idea → `Expand`, `Critique`, `Alternative`, `Add child`
- `Sidebar` — legend, node count, tips.
- `Toolbar` — topic input, new-root, reset.
- `Button`, `Toast`, `EmptyState` — supporting components.
- Dark theme, responsive (sidebar hides on mobile), proper loading & error (toast) states; edges animate while the parent is "thinking".

Run with the two commands in `README.md` (backend `python main.py` on :8000, frontend `npm run dev` on :5173 — Vite proxies `/api` to the backend).
```

## Eval
- Verdict: **weak-disapprove**  ·  eval time: 8m45s
- Gates: runtime ✓  ·  visual/interaction ✓
- Baseline 13/15 (86%)  ·  Research 10/11 (90%)

> A polished Vite+React+TS+Tailwind prototype with a real 2D node canvas and well-modeled AI action vocabulary (user/question/comment/content kinds, ancestor-aware prompts). UI quality, responsiveness, and research-concept coverage are strong. However, runtime end-to-end wiring is broken: the Save endpoint returns 404 (frontend shows error toast in the interaction probe) and POST /api/generate returns 500 'Empty response from LLM' in this environment, so the primary user flow does not complete.

**Gaps:**
- Save button triggers HTTP 404 — backend only exposes /api/generate and /api/health (verified via routes dump); error toast 'Save failed: {detail: Not Found}' visible in eval_explore/step_006.png.
- POST /api/generate returns 500 'Empty response from LLM' (curl-verified) — primary 'Expand with AI' flow does not return content at runtime.
- requirements.txt pins pydantic==2.9.2 which fails to build (pydantic-core wheel) on Python 3.14 hosts; either loosen pin or document a supported interpreter.
- No zoom/collapse/summarize-subgraph UI controls visible — levels-of-abstraction navigation is absent (only a flat canvas with absolute-positioned cards).
- Backend startup slow on Windows-mounted FS: polling loop exceeded 120s default Bash timeout (recovered via direct curl — both servers were actually responsive).

**Strengths:**
- Clean Tailwind design system with reusable Button/Toolbar/Sidebar/IdeaNode/Toast/EmptyState components.
- Strong node-kind taxonomy in backend (user / ai-question / ai-comment / ai-content) with per-kind action vocabulary and ancestor-chain context.
- Provenance is visually obvious — legend + per-node ROOT/YOU/IDEA chips make authorship attribution clear.
- Interactive Add Idea works (step 6 shows new IDEA node created), and dead-click probe entries are decorative SVG paths, not real controls.

**Interaction issues:**
- Save button hits a non-existent backend route — visible 'Save failed: {detail: Not Found}' toast in eval_explore/step_006.png and step_008.png.
- Primary 'Expand with AI' action: backend returns 500 'Empty response from LLM' (curl-confirmed); user clicking the button would get no generated children in this env.
- Probe recorded 20 no-response interactions on bare SVG <path>/<circle> elements; these are decorative (edges + dot-grid) so not bugs, but they suggest the SVG layer could set pointer-events:none to avoid misleading click targets.

**Screenshots:**
- `.master/eval/cycle-1/eval_screenshot.png`
- `.master/eval/cycle-1/eval_screenshot_mobile.png`

_Raw eval output: `.master/eval/cycle-1/eval_raw.txt`_

## Research
- Papers: **2** cumulative  ·  Checklist: **26** items (+11 this cycle)

**New checklist items added this cycle (11):**
- [yes/no] The system presents content as discrete nodes on a 2D canvas (not a linear chat transcript) so users can spatially arrange, group, and revisit pieces of an exploration.  _(source: https://arxiv.org/abs/2410.10570)_
- [yes/no] Each node represents a single granular piece of content (one idea, one question, one comment) rather than a long mixed response, so individual pieces can be independently manipulated.  _(source: https://arxiv.org/abs/2305.11473)_
- [yes/no] The graph supports moving between levels of abstraction (e.g., zoom, collapse, summarize subgraphs) so users can switch between foraging detail and high-level sensemaking.  _(source: https://arxiv.org/abs/2305.11483)_
- [yes/no] The AI can generate context-aware questions (not just answers) that prompt the user to reflect and expand their ideas, framed as nodes the user can engage with.  _(source: https://arxiv.org/abs/2603.01314)_
- [yes/no] Nodes are clearly differentiated by source (user idea, AI question, AI comment, AI-generated idea) via visible UI cues so users can tell who authored what.  _(source: https://arxiv.org/abs/2502.18357)_
- [yes/no] Each node exposes explicit UI controls (e.g., expand, ask, critique, branch, summarize) that let users invoke AI actions on that specific node.  _(source: https://arxiv.org/abs/2305.11473)_
- [yes/no] When the user interacts with a node, the AI's follow-up reflects the local graph context (parent/child/neighbor nodes) rather than treating the request in isolation.  _(source: https://arxiv.org/abs/2410.10570)_
- [yes/no] Users can control when and how proactively the AI contributes (e.g., on-demand vs. ambient suggestions) to preserve their sense of agency and ownership.  _(source: https://arxiv.org/abs/2506.21333)_
- [yes/no] The tool explicitly supports the divergent/prewriting phase (ideation, illumination, implementation) where many partially-developed ideas coexist, rather than forcing premature convergence.  _(source: https://arxiv.org/abs/2307.10811)_
- [yes/no] Users can choose the granularity of AI contributions (e.g., a short question vs. a full sub-branch of ideas) to balance cognitive offloading against preserved agency.  _(source: https://www.semanticscholar.org/paper/fbe95d553e2fbd9880d0288664874253d053e8d3)_
- [yes/no] AI contributions appear as separate suggestions/views (e.g., adjacent nodes) rather than overwriting user-authored content, preserving authorship integrity.  _(source: https://arxiv.org/abs/2403.01055)_

<details><summary>Full cumulative checklist (26)</summary>

- [yes/no] Backend installs cleanly: `pip install -r backend/requirements.txt` succeeds without resolution conflicts
- [yes/no] Frontend installs cleanly: `cd frontend && npm install` succeeds without unmet peer-dep errors
- [yes/no] Frontend builds without type or compile errors (`npm run build` or equivalent)
- [yes/no] Backend starts and the documented health/root endpoint returns 2xx
- [yes/no] Frontend dev server starts and the entry route renders without an error overlay
- [yes/no] Frontend uses a modern React framework (Next.js 14+ or Vite + React 18) with TypeScript
- [yes/no] UI uses a real styling/component system (Tailwind + shadcn/ui or comparable) rather than ad-hoc inline styles
- [yes/no] No uncaught JavaScript page errors on first render of the entry route
- [1-5] Visible UI quality is at v0/shadcn level: consistent spacing scale, deliberate typography hierarchy, accessible contrast, no default-browser look
- [yes/no] Primary user flow has loading, empty, and error states (not just the happy path)
- [yes/no] Responsive layout: usable without horizontal scroll at 1280×800 and 768×1024
- [yes/no] Frontend ↔ backend wiring works end-to-end: at least one primary user action hits the backend and renders the response
- [yes/no] README contains the exact backend and frontend run commands and they match the actual ports/scripts
- [yes/no] Interactive elements respond visibly: clicking buttons, links, and content nodes produces a state change or clear feedback (no dead-click controls)
- [yes/no] Page geometry is clean: no overlapping sibling elements, no content clipped behind overflow:hidden containers
- [yes/no] The system presents content as discrete nodes on a 2D canvas (not a linear chat transcript) so users can spatially arrange, group, and revisit pieces of an exploration.
- [yes/no] Each node represents a single granular piece of content (one idea, one question, one comment) rather than a long mixed response, so individual pieces can be independently manipulated.
- [yes/no] The graph supports moving between levels of abstraction (e.g., zoom, collapse, summarize subgraphs) so users can switch between foraging detail and high-level sensemaking.
- [yes/no] The AI can generate context-aware questions (not just answers) that prompt the user to reflect and expand their ideas, framed as nodes the user can engage with.
- [yes/no] Nodes are clearly differentiated by source (user idea, AI question, AI comment, AI-generated idea) via visible UI cues so users can tell who authored what.
- [yes/no] Each node exposes explicit UI controls (e.g., expand, ask, critique, branch, summarize) that let users invoke AI actions on that specific node.
- [yes/no] When the user interacts with a node, the AI's follow-up reflects the local graph context (parent/child/neighbor nodes) rather than treating the request in isolation.
- [yes/no] Users can control when and how proactively the AI contributes (e.g., on-demand vs. ambient suggestions) to preserve their sense of agency and ownership.
- [yes/no] The tool explicitly supports the divergent/prewriting phase (ideation, illumination, implementation) where many partially-developed ideas coexist, rather than forcing premature convergence.
- [yes/no] Users can choose the granularity of AI contributions (e.g., a short question vs. a full sub-branch of ideas) to balance cognitive offloading against preserved agency.
- [yes/no] AI contributions appear as separate suggestions/views (e.g., adjacent nodes) rather than overwriting user-authored content, preserving authorship integrity.

</details>

_Raw researcher transcript: `.master/research/cycle-1/research_raw.txt`_

## Next action
**Scope:** targeted

1. Fix broken Save wiring (criterion: Frontend↔backend wiring works end-to-end): the frontend Save button hits an endpoint that returns 404 — backend only exposes /api/generate and /api/health. Either implement POST /api/save (and /api/open) in backend/main.py to persist/load the graph (JSON file on disk is fine), or remove the Save/Open buttons from the frontend if out of scope. Verify with curl and confirm the toast no longer shows 'Save failed: Not Found'.
2. Loosen backend pins (criterion: Backend installs cleanly): in backend/requirements.txt relax pydantic==2.9.2 (and fastapi pin if similarly tight) to >= ranges (e.g. pydantic>=2.9,<3) so pydantic-core wheels resolve on Python 3.13/3.14 hosts. Re-test `pip install -r backend/requirements.txt` in a fresh venv.
3. Add a real levels-of-abstraction affordance (criterion: Levels of abstraction (zoom/collapse/summarize)): the 'summarize' action exists in the backend enum but nothing exposes hierarchy at runtime. In src/App.tsx (or a new CanvasControls component) add (a) pan/zoom controls on the canvas, and (b) a per-node collapse/expand toggle on IdeaNode.tsx that hides descendant subtrees, plus wire the existing 'summarize' action into a node action so a parent can be replaced/annotated with an AI summary of its subtree.
