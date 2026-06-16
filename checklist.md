# Evaluation Checklist

_Architecture-neutral should-haves._

## Baseline

### 1. Backend installs cleanly: `pip install -r backend/requirements.txt` succeeds without resolution conflicts *(baseline)*

**Scale:** yes/no  
**Review angles:**
- pip output
- version pinning sanity

### 2. Frontend installs cleanly: `cd frontend && npm install` succeeds without unmet peer-dep errors *(baseline)*

**Scale:** yes/no  
**Review angles:**
- npm output
- lockfile presence
- Node version compatibility

### 3. Frontend builds without type or compile errors (`npm run build` or equivalent) *(baseline)*

**Scale:** yes/no  
**Review angles:**
- build output
- tsc errors
- next/vite warnings

### 4. Backend starts and the documented health/root endpoint returns 2xx *(baseline)*

**Scale:** yes/no  
**Review angles:**
- startup logs
- curl response
- CORS headers

### 5. Frontend dev server starts and the entry route renders without an error overlay *(baseline)*

**Scale:** yes/no  
**Review angles:**
- dev-server console
- browser network tab
- no Next/Vite error overlay

### 6. Frontend uses a modern React framework (Next.js 14+ or Vite + React 18) with TypeScript *(baseline)*

**Scale:** yes/no  
**Review angles:**
- package.json deps
- tsconfig.json present
- app/ or src/ layout

### 7. UI uses a real styling/component system (Tailwind + shadcn/ui or comparable) rather than ad-hoc inline styles *(baseline)*

**Scale:** yes/no  
**Review angles:**
- tailwind.config presence
- components/ folder with reusable parts
- no large inline <style> blocks

### 8. No uncaught JavaScript page errors on first render of the entry route *(baseline)*

**Scale:** yes/no  
**Review angles:**
- browser pageerror events
- console.error from app code (ignore favicon)

### 9. Visible UI quality is at v0/shadcn level: consistent spacing scale, deliberate typography hierarchy, accessible contrast, no default-browser look *(baseline)*

**Scale:** 1-5  
**Review angles:**
- heading vs body type scale
- padding/margin rhythm
- color palette discipline
- interactive states (hover/focus)

### 10. Primary user flow has loading, empty, and error states (not just the happy path) *(baseline)*

**Scale:** yes/no  
**Review angles:**
- loading indicators / skeletons
- empty-state copy + illustration
- error message UI

### 11. Responsive layout: usable without horizontal scroll at 1280×800 and 768×1024 *(baseline)*

**Scale:** yes/no  
**Review angles:**
- flex/grid breakpoints
- no fixed-pixel desktop-only layout

### 12. Frontend ↔ backend wiring works end-to-end: at least one primary user action hits the backend and renders the response *(baseline)*

**Scale:** yes/no  
**Review angles:**
- fetch/axios call in code
- 2xx on the main API path
- rendered result reflects backend response

### 13. README contains the exact backend and frontend run commands and they match the actual ports/scripts *(baseline)*

**Scale:** yes/no  
**Review angles:**
- README contents
- ports match code
- no missing setup steps

### 14. Interactive elements respond visibly: clicking buttons, links, and content nodes produces a state change or clear feedback (no dead-click controls) *(baseline)*

**Scale:** yes/no  
**Review angles:**
- interactive_probe no_change_interactions list
- console errors triggered by interaction
- implied next actions the UI actually exposes

### 15. Page geometry is clean: no overlapping sibling elements, no content clipped behind overflow:hidden containers *(baseline)*

**Scale:** yes/no  
**Review angles:**
- eval_layout.json sibling-overlap issues
- content-clipped warnings
- screenshot corroboration

## Added in Cycle 1

### 16. The system presents content as discrete nodes on a 2D canvas (not a linear chat transcript) so users can spatially arrange, group, and revisit pieces of an exploration. *([Zhang et al. 2024](https://arxiv.org/abs/2410.10570))*

**Scale:** yes/no  
**Review angles:**
- spatial arrangement
- nonlinear navigation

### 17. Each node represents a single granular piece of content (one idea, one question, one comment) rather than a long mixed response, so individual pieces can be independently manipulated. *([Jiang et al. 2023](https://arxiv.org/abs/2305.11473): "LLM interfaces often present long-winded responses, making it difficult for people to quickly comprehend and interact flexibly with various pieces of information")*

**Scale:** yes/no  
**Review angles:**
- information granularity
- manipulability

### 18. The graph supports moving between levels of abstraction (e.g., zoom, collapse, summarize subgraphs) so users can switch between foraging detail and high-level sensemaking. *([Suh et al. 2023](https://arxiv.org/abs/2305.11483))*

**Scale:** yes/no  
**Review angles:**
- hierarchy
- sensemaking

### 19. The AI can generate context-aware questions (not just answers) that prompt the user to reflect and expand their ideas, framed as nodes the user can engage with. *([Kang et al. 2026](https://arxiv.org/abs/2603.01314): "We reframe large language models not as co-authors but as maieutic partners—tools that guide reflection through context-aware questioning rather than producing text on behalf of the user.")*

**Scale:** yes/no  
**Review angles:**
- divergent prompting
- reflection support

### 20. Nodes are clearly differentiated by source (user idea, AI question, AI comment, AI-generated idea) via visible UI cues so users can tell who authored what. *([He et al. 2025](https://arxiv.org/abs/2502.18357))*

**Scale:** yes/no  
**Review angles:**
- provenance
- attribution

### 21. Each node exposes explicit UI controls (e.g., expand, ask, critique, branch, summarize) that let users invoke AI actions on that specific node. *([Jiang et al. 2023](https://arxiv.org/abs/2305.11473): "Graphologue is an interactive system that converts text-based responses from LLMs into graphical diagrams to facilitate information-seeking and question-answering tasks, and enables graphical, non-linear dialogues between humans and LLMs")*

**Scale:** yes/no  
**Review angles:**
- direct manipulation
- action affordances

### 22. When the user interacts with a node, the AI's follow-up reflects the local graph context (parent/child/neighbor nodes) rather than treating the request in isolation. *([Zhang et al. 2024](https://arxiv.org/abs/2410.10570): "their linear interaction methods often force users to repeatedly compare and copy contextual information when handling complex tasks, increasing cognitive load and operational costs")*

**Scale:** yes/no  
**Review angles:**
- context grounding
- conversational memory

### 23. Users can control when and how proactively the AI contributes (e.g., on-demand vs. ambient suggestions) to preserve their sense of agency and ownership. *([Singh et al. 2025](https://arxiv.org/abs/2506.21333): "systems offering high user control lead to greater satisfaction, trust, and a stronger sense of ownership over creative outcomes, and proactive systems, when adaptive and context sensitive, can enhance collaboration")*

**Scale:** yes/no  
**Review angles:**
- agency
- controllability

### 24. The tool explicitly supports the divergent/prewriting phase (ideation, illumination, implementation) where many partially-developed ideas coexist, rather than forcing premature convergence. *([Wan et al. 2023](https://arxiv.org/abs/2307.10811): "there appears to be a three-stage iterative Human-AI Co-creativity process that includes Ideation, Illumination, and Implementation stages that champions the human in a dominant role")*

**Scale:** yes/no  
**Review angles:**
- divergent thinking
- creative process

### 25. Users can choose the granularity of AI contributions (e.g., a short question vs. a full sub-branch of ideas) to balance cognitive offloading against preserved agency. *([Tao et al. 2025](https://www.semanticscholar.org/paper/fbe95d553e2fbd9880d0288664874253d053e8d3): "writing tools in the future should have adjustable granularity mechanisms to make the best experiences for people and machines working together")*

**Scale:** yes/no  
**Review angles:**
- cognitive load
- customization

### 26. AI contributions appear as separate suggestions/views (e.g., adjacent nodes) rather than overwriting user-authored content, preserving authorship integrity. *([Kim et al. 2024](https://arxiv.org/abs/2403.01055): "Textfocals supports the writing process by providing LLM-generated summaries, questions, and advice (i.e., LLM views) in a sidebar of a text editor")*

**Scale:** yes/no  
**Review angles:**
- authorship preservation
- non-destructive editing

## Added in Cycle 2

### 27. Users can spatially arrange granular pieces of AI/user content on a 2D canvas rather than being constrained to a linear chat transcript. *([Suh et al. 2023](https://arxiv.org/abs/2305.11483): "they often require working in a nonlinear manner — e.g., to arrange information spatially to organize and make sense of it, current interfaces for interacting with LLMs are generally linear to support conversational interaction.")*

**Scale:** yes/no  
**Review angles:**
- free node placement
- edges/links between nodes

### 28. The tool offers affordances for divergent thinking (multiple alternative branches/questions from a node) rather than only producing a single rendered answer. *([Wen et al. 2025](https://arxiv.org/abs/2512.18388): "popular chatbot-based interfaces often prioritize execution, generating fully rendered artifacts right away. This issue can lead to premature convergence and design fixation, where users are being anchored to initial outputs.")*

**Scale:** yes/no  
**Review angles:**
- branching alternatives per prompt
- controls to diverge vs converge

### 29. A node, once produced by AI, can be critiqued or revised in place by the user and re-processed by AI with that critique attached. *([Liu 2025](https://arxiv.org/abs/2507.17774))*

**Scale:** yes/no  
**Review angles:**
- edit-in-place on AI nodes
- re-run with user comment/critique attached

### 30. The graph (nodes, edges, positions, types) can be saved and reopened end-to-end; save/open endpoints exist and restore the prior state. *([Suh et al. 2023](https://arxiv.org/abs/2305.11483): "Sensecape, an interactive system designed to support complex information tasks with an LLM by enabling users to (1) manage the complexity of information through multilevel abstraction and (2) switch seamlessly between foraging and sensemaking.")*

**Scale:** yes/no  
**Review angles:**
- backend save + open endpoints implemented
- round-trip restores graph state

### 31. AI-produced nodes and edges appear on the canvas in real time as the user interacts, without forcing a full-page reload or blocking modal. *([Jiang et al. 2023](https://arxiv.org/abs/2305.11473))*

**Scale:** yes/no  
**Review angles:**
- incremental node insertion
- streaming or progressive rendering

## Added in Cycle 3

### 32. Users can directly edit the text of AI-generated content units (not only user-authored ones) in place within the canvas. *([Suh et al. 2023](https://arxiv.org/abs/2305.11483): "Sensecape is an interactive system designed to support complex information tasks with an LLM by enabling users to manage the complexity of information through multilevel abstraction and switch seamlessly between foraging and sensemaking.")*

**Scale:** yes/no  
**Review angles:**
- edit affordance parity between user and AI nodes
- preserved provenance after edit

### 33. After a user edits an AI node, the system offers an explicit affordance to re-invoke the model (e.g., critique/regenerate) using the edited text as input. *([Maram et al. 2025](https://arxiv.org/abs/2510.24469))*

**Scale:** yes/no  
**Review angles:**
- visibility of re-run trigger only when edits exist
- grounding the new call on the edited content

### 34. The interface supports iterative cycles of generate → user revision → re-generation visible as discrete steps the user controls. *([Huang et al. 2025](https://arxiv.org/abs/2504.14827): "LACE, a co-creative system enabling professional artists to leverage generative AI through controlled prompting and iterative refinement within Photoshop.")*

**Scale:** yes/no  
**Review angles:**
- turn-taking explicitness
- ability to branch/keep prior versions

### 35. The system represents LLM exchanges as a non-linear node-link graph rather than a linear chat, enabling navigation and re-engaging the model from arbitrary nodes. *([Jiang et al. 2023](https://arxiv.org/abs/2305.11473): "Graphologue is an interactive system that converts text-based responses from LLMs into graphical diagrams to facilitate information-seeking and question-answering tasks, and enables graphical, non-linear dialogues between humans and LLMs, facilitating information exploration, organization, and comprehension.")*

**Scale:** yes/no  
**Review angles:**
- graph layout fidelity to conceptual structure
- re-engaging the model from any node

### 36. Users can save the current graph state and later reopen it, restoring nodes, content, and structure end-to-end through the UI. *([Fok et al. 2024](https://arxiv.org/abs/2405.01501): "Marco is introduced, a mixed-initiative workspace supporting sensemaking over diverse business document collections that reduces the cognitive costs of extracting and structuring information, allowing users to prioritize comparative synthesis and decision making processes.")*

**Scale:** yes/no  
**Review angles:**
- round-trip fidelity of serialized state
- discoverability of Save/Open controls

### 37. When a model or backend call fails, the UI surfaces an actionable, human-readable error with guidance rather than a generic failure or silent no-op. *([Barman et al. 2024](https://www.semanticscholar.org/paper/47cc7251e4c37d92f1ffda328db78c5f28cb2027))*

**Scale:** yes/no  
**Review angles:**
- distinguishing auth/config vs. transient errors
- guidance for retry or recovery

### 38. Users can accept, edit, or discard any AI-generated node, with the AI never taking final-arbiter control over the canvas state. *([Ackerman 2025](https://arxiv.org/abs/2511.18182): "The CIL proposes a disciplined structure for dynamic human-AI collaboration, guiding the strategic integration of diverse AI teammates who function as collaborators while the human remains the final arbiter for ethical alignment and creative integrity.")*

**Scale:** yes/no  
**Review angles:**
- reversible AI actions
- human-final-arbiter pattern

### 39. The UI visually marks AI-generated content (vs. user-authored) and signals uncertainty/provenance to discourage overtrust in plausible-looking outputs. *([Li et al. 2025](https://arxiv.org/abs/2505.21512))*

**Scale:** yes/no  
**Review angles:**
- visual provenance markers
- provisional state for un-reviewed AI nodes

