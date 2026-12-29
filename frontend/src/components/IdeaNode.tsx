import * as React from "react";
import { Handle, Position, type NodeProps } from "reactflow";
import {
  Sparkles,
  Plus,
  HelpCircle,
  MessageSquare,
  Lightbulb,
  User,
  Loader2,
  Trash2,
  Pencil,
  Check,
  X,
  GitBranch,
  Reply,
  Wand2,
  ShieldAlert,
  ChevronDown,
  ChevronRight,
  Layers,
  RefreshCw,
} from "lucide-react";
import { Button } from "./Button";
import type { IdeaNodeData, NodeAction, NodeKind } from "@/lib/types";
import { cn } from "@/lib/utils";

const KIND_META: Record<NodeKind, { label: string; Icon: React.ElementType; accent: string; ring: string; chip: string }> = {
  user: {
    label: "Your idea",
    Icon: User,
    accent: "from-indigo-500/15 to-indigo-500/5",
    ring: "border-indigo-400/40",
    chip: "bg-indigo-500/20 text-indigo-200 border-indigo-400/30",
  },
  "ai-question": {
    label: "AI question",
    Icon: HelpCircle,
    accent: "from-amber-500/10 to-amber-500/0",
    ring: "border-amber-400/40",
    chip: "bg-amber-500/20 text-amber-200 border-amber-400/30",
  },
  "ai-comment": {
    label: "AI comment",
    Icon: MessageSquare,
    accent: "from-rose-500/10 to-rose-500/0",
    ring: "border-rose-400/40",
    chip: "bg-rose-500/20 text-rose-200 border-rose-400/30",
  },
  "ai-content": {
    label: "AI idea",
    Icon: Lightbulb,
    accent: "from-emerald-500/10 to-emerald-500/0",
    ring: "border-emerald-400/40",
    chip: "bg-emerald-500/20 text-emerald-200 border-emerald-400/30",
  },
};

interface ActionDef {
  action: NodeAction;
  label: string;
  Icon: React.ElementType;
  variant?: "primary" | "secondary" | "ghost";
}

function actionsFor(kind: NodeKind): ActionDef[] {
  switch (kind) {
    case "user":
      return [
        { action: "ai-expand", label: "AI expand", Icon: Sparkles, variant: "primary" },
        { action: "user-expand", label: "Add child", Icon: Plus, variant: "secondary" },
      ];
    case "ai-question":
      return [
        { action: "user-expand", label: "Answer", Icon: Reply, variant: "primary" },
        { action: "ai-answer", label: "AI answer", Icon: Sparkles },
        { action: "rephrase-question", label: "Rephrase", Icon: Wand2 },
      ];
    case "ai-comment":
      return [
        { action: "user-expand", label: "Reply", Icon: Reply, variant: "primary" },
        { action: "ai-elaborate", label: "Elaborate", Icon: Sparkles },
        { action: "ai-counter", label: "Counter", Icon: ShieldAlert },
      ];
    case "ai-content":
      return [
        { action: "expand", label: "Expand", Icon: Sparkles, variant: "primary" },
        { action: "critique", label: "Critique", Icon: ShieldAlert },
        { action: "branch-alternative", label: "Alternative", Icon: GitBranch },
        { action: "user-expand", label: "Add child", Icon: Plus },
      ];
  }
}

export function IdeaNode({ id, data, selected }: NodeProps<IdeaNodeData>) {
  const meta = KIND_META[data.kind];
  const [editing, setEditing] = React.useState(() => data.drafts.has(id));
  const [draft, setDraft] = React.useState(() => data.drafts.get(id) ?? data.text);

  React.useEffect(() => {
    if (!editing) setDraft(data.text);
  }, [data.text, editing]);

  const actions = actionsFor(data.kind);

  return (
    <div
      className={cn(
        "w-[280px] rounded-xl border bg-panel shadow-lg backdrop-blur",
        "bg-gradient-to-br", meta.accent,
        meta.ring,
        selected && "ring-2 ring-indigo-400/60"
      )}
    >
      <Handle type="target" position={Position.Top} />
      <div className="p-3.5">
        <div className="flex items-center justify-between mb-2">
          <span className={cn("inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide", meta.chip)}>
            <meta.Icon className="h-3 w-3" />
            {data.sample ? meta.label.replace("AI", "Sample") : meta.label}
          </span>
          <div className="flex items-center gap-0.5">
            {(data.descendantCount ?? 0) > 0 && (
              <button
                onClick={() => data.onToggleCollapse(id)}
                className="p-1 rounded text-slate-400 hover:text-slate-100 hover:bg-slate-700/60 flex items-center gap-0.5"
                aria-label={data.collapsed ? "Expand subtree" : "Collapse subtree"}
                title={data.collapsed ? `Expand (${data.descendantCount} hidden)` : "Collapse subtree"}
              >
                {data.collapsed ? <ChevronRight className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                <span className="text-[10px] tabular-nums">{data.descendantCount}</span>
              </button>
            )}
            {(data.descendantCount ?? 0) > 0 && !data.loading && (
              <button
                onClick={() => data.onAction("summarize-subtree", id)}
                className="p-1 rounded text-slate-400 hover:text-indigo-200 hover:bg-indigo-500/10"
                aria-label="Summarize this branch"
                title="Summarize and collapse this branch"
              >
                <Layers className="h-3.5 w-3.5" />
              </button>
            )}
            {!editing && (
              <button
                onClick={() => setEditing(true)}
                className="p-1 rounded text-slate-400 hover:text-slate-100 hover:bg-slate-700/60"
                aria-label="Edit"
              >
                <Pencil className="h-3.5 w-3.5" />
              </button>
            )}
            <button
              onClick={() => data.onDelete(id)}
              className="p-1 rounded text-slate-400 hover:text-red-300 hover:bg-red-500/10"
              aria-label="Delete"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {editing ? (
          <div className="space-y-2">
            <textarea
              autoFocus
              maxLength={5000}
              aria-label="Card text"
              value={draft}
              onChange={(e) => {
                setDraft(e.target.value);
                data.drafts.set(id, e.target.value);
              }}
              rows={3}
              className="w-full resize-none rounded-md border border-slate-700 bg-slate-900/80 px-2 py-1.5 text-sm text-slate-100 focus:outline-none focus:ring-1 focus:ring-indigo-400 nodrag nowheel"
            />
            <div className="flex gap-1 justify-end">
              <Button size="sm" variant="ghost" onClick={() => { data.drafts.delete(id); setEditing(false); setDraft(data.text); }}>
                <X className="h-3 w-3" /> Cancel
              </Button>
              <Button
                size="sm"
                variant="primary"
                onClick={() => {
                  const t = draft.trim();
                  if (t) data.onEdit(id, t);
                  data.drafts.delete(id);
                  setEditing(false);
                }}
              >
                <Check className="h-3 w-3" /> Save
              </Button>
            </div>
          </div>
        ) : (
          <p className="text-sm text-slate-100 whitespace-pre-wrap break-words leading-relaxed">
            {data.text || <span className="text-muted italic">Empty — click edit to write</span>}
          </p>
        )}

        {data.summary && !editing && (
          <div className="mt-2 rounded-md border border-indigo-400/30 bg-indigo-500/5 px-2 py-1.5">
            <p className="text-[10px] uppercase tracking-wider text-indigo-300 mb-0.5 flex items-center gap-1">
              <Layers className="h-3 w-3" /> {data.summarySample ? "Sample summary" : "AI summary of this branch"}
            </p>
            <p className="text-xs text-indigo-100 leading-snug whitespace-pre-wrap break-words">{data.summary}</p>
          </div>
        )}

        {data.loading && (
          <div className="mt-3 flex items-center gap-2 text-xs text-indigo-300">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            Thinking…
          </div>
        )}

        {!editing && !data.loading && (
          <div className="mt-3 flex flex-wrap gap-1.5 pt-2 border-t border-slate-700/60">
            {data.edited && data.kind !== "user" && (
              <Button
                size="sm"
                variant="primary"
                onClick={() => data.onAction("critique", id)}
                className="nodrag"
                title="Get a critique of your edited text"
              >
                <RefreshCw className="h-3 w-3" />
                Critique my edit
              </Button>
            )}
            {actions.map((a) => (
              <Button
                key={a.action}
                size="sm"
                variant={a.variant ?? "ghost"}
                onClick={() => data.onAction(a.action, id)}
                className="nodrag"
              >
                <a.Icon className="h-3 w-3" />
                {a.label}
              </Button>
            ))}
          </div>
        )}
      </div>
      <Handle type="source" position={Position.Bottom} />
    </div>
  );
}
