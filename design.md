# System Design
_Generated: 2026-06-03 13:42_

## What This System Does

build me an AI assisted idea explorer. It should take the form of a graph. each node should be a granular p
iece of content. It can be user's idea, AI generated question, comments, or even idea. There should be clear UI
 for the user to interact with the AI stuff and after being interacted with, the AI content should act accordin
gly

## Clarifications
**Q:** What specific AI interactions should be available on each node (e.g., 'ask AI to expand', 'generate counter-questions', 'critique', 'summarize children'), and when the user interacts, should the AI create new connected child nodes, modify the existing node's content, or both?  
**A:** on a user written node, there should only be AI expand and user expand. On an ai generated node, there should be proper options for the user to interact with it depending on its type (question, comment, or content)

**Q:** For each AI node type, what specific user interactions should be available and what should they produce? Specifically: (1) AI question node — options like 'answer it' (creates user node), 'ask AI to answer', 'dismiss'? (2) AI comment node — options like 'reply', 'ask AI to elaborate', 'agree/disagree'? (3) AI content/idea node — options like 'expand', 'critique', 'branch alternative'? Please confirm or adjust, and clarify whether each action creates a new child node or modifies the current one.  
**A:** Analyze each case yourself and use your best judgement


## Reference Papers
- [Introduces a node-link canvas where LLMs extract key info from spoken thoughts into manipulable clusters, supporting users in clarifying and developing ideas via verbal re-extraction commands.](https://arxiv.org/abs/2603.02544)
- [AI system using evolving concept co-occurrence graphs over 260M publications to support interdisciplinary ideation by surfacing concept relationships.](https://www.semanticscholar.org/paper/ae2ac9bf56e2eb8a0213c47d1389e8d47085c358)

## Implementation Notes
Built over 3 cycle(s). Final verdict: approve.
See `progress.md` for per-cycle details and `activity_log.md` for the full worker timeline.

## Getting Started

Run `bash run.sh` from this folder (WSL on Windows; bash on Linux/macOS). See `README.md` for further details.
