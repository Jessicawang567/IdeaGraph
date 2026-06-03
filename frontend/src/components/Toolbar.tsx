import * as React from "react";
import { Plus, RotateCcw, Save, FolderOpen } from "lucide-react";
import { Button } from "./Button";

interface Props {
  onAddRoot: () => void;
  onReset: () => void;
  topic: string;
  onTopicChange: (v: string) => void;
  onSave: () => void;
  onOpen: () => void;
}

export function Toolbar({ onAddRoot, onReset, topic, onTopicChange, onSave, onOpen }: Props) {
  return (
    <header className="flex items-center gap-3 border-b border-border bg-panel/80 backdrop-blur px-5 py-3">
      <div className="flex-1 min-w-0">
        <label className="block text-[10px] uppercase tracking-wider text-muted mb-0.5">
          Topic
        </label>
        <input
          value={topic}
          onChange={(e) => onTopicChange(e.target.value)}
          placeholder="What are you exploring?"
          className="w-full max-w-xl bg-transparent text-slate-100 text-sm font-medium placeholder:text-slate-500 focus:outline-none border-b border-transparent focus:border-indigo-500/60 py-0.5"
        />
      </div>
      <Button variant="ghost" onClick={onOpen} title="Open saved graph">
        <FolderOpen className="h-4 w-4" /> Open
      </Button>
      <Button variant="ghost" onClick={onSave} title="Save graph">
        <Save className="h-4 w-4" /> Save
      </Button>
      <Button variant="secondary" onClick={onAddRoot}>
        <Plus className="h-4 w-4" /> New root idea
      </Button>
      <Button variant="ghost" onClick={onReset} title="Reset graph">
        <RotateCcw className="h-4 w-4" /> Reset
      </Button>
    </header>
  );
}
