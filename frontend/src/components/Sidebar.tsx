import * as React from "react";
import { Brain, HelpCircle, Lightbulb, MessageSquare, User } from "lucide-react";

const LEGEND = [
  { Icon: User, color: "text-indigo-300", label: "Your idea", desc: "Write your own thought. AI-expand to branch out." },
  { Icon: HelpCircle, color: "text-amber-300", label: "AI question", desc: "Answer it, let the AI answer, or rephrase." },
  { Icon: MessageSquare, color: "text-rose-300", label: "AI comment", desc: "Reply, ask AI to elaborate, or counter it." },
  { Icon: Lightbulb, color: "text-emerald-300", label: "AI idea", desc: "Expand, critique, or branch an alternative." },
];

export function Sidebar({ nodeCount, saved }: { nodeCount: number; saved: boolean }) {
  return (
    <aside className="hidden md:flex w-72 shrink-0 flex-col gap-5 border-r border-border bg-panel/60 p-5">
      <div className="flex items-center gap-2.5">
        <div className="rounded-lg bg-indigo-500/20 p-2 border border-indigo-400/30">
          <Brain className="h-5 w-5 text-indigo-300" />
        </div>
        <div>
          <h1 className="text-base font-semibold text-slate-100 leading-tight">IdeaGraph</h1>
          <p className="text-xs text-muted">Think in branches, with AI</p>
        </div>
      </div>

      <div className="rounded-lg border border-border bg-slate-900/40 p-3">
        <p className="text-[11px] uppercase tracking-wider text-muted mb-1">Graph</p>
        <p className="text-2xl font-semibold text-slate-100 tabular-nums">{nodeCount}</p>
        <p className="text-xs text-muted">{nodeCount === 1 ? "card" : "cards"}</p>
        <p className={`text-xs mt-1 ${saved ? "text-emerald-300" : "text-red-300"}`}>
          {saved ? "Saved in this browser" : "Not saved: this browser's storage is full or blocked. Download a copy."}
        </p>
      </div>

      <div>
        <p className="text-[11px] uppercase tracking-wider text-muted mb-2">Node types</p>
        <ul className="space-y-3">
          {LEGEND.map((l) => (
            <li key={l.label} className="flex gap-2.5">
              <l.Icon className={`h-4 w-4 mt-0.5 shrink-0 ${l.color}`} />
              <div>
                <p className="text-sm text-slate-200 font-medium">{l.label}</p>
                <p className="text-xs text-muted leading-snug">{l.desc}</p>
              </div>
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-auto text-[11px] text-muted leading-relaxed">
        <p className="font-medium text-slate-300 mb-1">Tips</p>
        <ul className="space-y-1 list-disc pl-4">
          <li>Drag cards to rearrange them.</li>
          <li>Scroll to move around. Pinch or Ctrl+scroll to zoom.</li>
          <li>Ctrl+Z undoes any change to your graph.</li>
        </ul>
      </div>
    </aside>
  );
}
