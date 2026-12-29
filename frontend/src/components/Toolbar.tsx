import * as React from "react";
import { Download, FolderOpen, KeyRound, LayoutGrid, ListChecks, Plus, Redo2, RotateCcw, Undo2 } from "lucide-react";
import { Button } from "./Button";

interface Props {
  topic: string;
  live: boolean;
  canUndo: boolean;
  canRedo: boolean;
  onTopicChange: (v: string) => void;
  onAddRoot: () => void;
  onReset: () => void;
  onUndo: () => void;
  onRedo: () => void;
  onTidy: () => void;
  onDownload: () => void;
  onOpenFile: (file: File) => void;
  onPlan: () => void;
  onKey: () => void;
}

export function Toolbar(p: Props) {
  const file = React.useRef<HTMLInputElement>(null);
  const tool = (label: string, Icon: React.ElementType, onClick: () => void, disabled = false) => (
    <Button variant="ghost" onClick={onClick} disabled={disabled} title={label} aria-label={label} className="px-2.5">
      <Icon className="h-4 w-4" />
      <span className="hidden 2xl:inline">{label}</span>
    </Button>
  );
  return (
    <header className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border bg-panel/80 px-4 py-3">
      <div className="min-w-0 basis-full xl:basis-0 xl:flex-1">
        <label htmlFor="topic" className="block text-xs text-muted mb-0.5">Topic</label>
        <input
          id="topic"
          value={p.topic}
          maxLength={300}
          onChange={(e) => p.onTopicChange(e.target.value)}
          placeholder="What are you exploring?"
          className="w-full max-w-xl bg-transparent text-slate-100 text-sm font-medium placeholder:text-slate-500 focus:outline-none border-b border-transparent focus:border-indigo-500/60 py-0.5"
        />
      </div>
      <div className="flex flex-wrap items-center gap-1">
        {tool("Undo", Undo2, p.onUndo, !p.canUndo)}
        {tool("Redo", Redo2, p.onRedo, !p.canRedo)}
        {tool("Tidy up", LayoutGrid, p.onTidy)}
        {tool("Open file", FolderOpen, () => file.current?.click())}
        {tool("Download", Download, p.onDownload)}
        {tool("Start over", RotateCcw, p.onReset)}
        <input
          ref={file}
          type="file"
          accept=".json,application/json"
          className="hidden"
          aria-label="Open a saved graph"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) p.onOpenFile(f);
            e.target.value = "";
          }}
        />
      </div>
      <Button variant="secondary" onClick={p.onAddRoot}>
        <Plus className="h-4 w-4" /> New idea
      </Button>
      <Button variant="primary" onClick={p.onPlan}>
        <ListChecks className="h-4 w-4" /> Action plan
      </Button>
      <Button variant="secondary" onClick={p.onKey}>
        <KeyRound className="h-4 w-4" /> {p.live ? "Live AI" : "Demo mode"}
      </Button>
    </header>
  );
}
