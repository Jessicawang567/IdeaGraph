export type NodeKind = "user" | "ai-question" | "ai-comment" | "ai-content";

export type ActionKind =
  | "ai-expand"
  | "ai-answer"
  | "rephrase-question"
  | "ai-elaborate"
  | "ai-counter"
  | "expand"
  | "critique"
  | "branch-alternative"
  | "summarize";

export type NodeAction = ActionKind | "user-expand" | "summarize-subtree";

/** One card, as it is saved. */
export interface RawNode {
  id: string;
  parentId: string | null;
  kind: NodeKind;
  text: string;
  x: number;
  y: number;
  collapsed?: boolean;
  summary?: string;
  /** The summary is a demo sample, not written by AI. */
  summarySample?: boolean;
  edited?: boolean;
  /** The card is a demo sample, not written by AI. */
  sample?: boolean;
}

export interface PlanStep {
  text: string;
  /** Roughly how long it takes, in words. */
  time?: string;
  done?: boolean;
}

export interface Plan {
  steps: PlanStep[];
  /** Made from the cards without AI. */
  sample?: boolean;
}

export interface Graph {
  topic: string;
  nodes: RawNode[];
  plan?: Plan;
}

export interface IdeaNodeData {
  kind: NodeKind;
  text: string;
  loading?: boolean;
  collapsed?: boolean;
  descendantCount?: number;
  summary?: string;
  summarySample?: boolean;
  edited?: boolean;
  sample?: boolean;
  /** Unfinished edits by card id, kept while a card is hidden. */
  drafts: Map<string, string>;
  onAction: (action: NodeAction, nodeId: string) => void;
  onEdit: (nodeId: string, text: string) => void;
  onDelete: (nodeId: string) => void;
  onToggleCollapse: (nodeId: string) => void;
}
