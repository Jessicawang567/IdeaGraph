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

export interface IdeaNodeData {
  kind: NodeKind;
  text: string;
  loading?: boolean;
  collapsed?: boolean;
  descendantCount?: number;
  summary?: string;
  edited?: boolean;
  onAction: (action: ActionKind | "user-expand" | "summarize-subtree", nodeId: string) => void;
  onEdit: (nodeId: string, text: string) => void;
  onDelete: (nodeId: string) => void;
  onToggleCollapse: (nodeId: string) => void;
}
