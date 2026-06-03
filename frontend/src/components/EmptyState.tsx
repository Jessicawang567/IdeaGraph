import { Sparkles } from "lucide-react";
import { Button } from "./Button";

export function EmptyState({ onSeed }: { onSeed: () => void }) {
  return (
    <div className="absolute inset-0 grid place-items-center pointer-events-none">
      <div className="pointer-events-auto max-w-md text-center rounded-2xl border border-border bg-panel/80 backdrop-blur p-8 shadow-xl">
        <div className="inline-flex h-12 w-12 items-center justify-center rounded-full bg-indigo-500/20 border border-indigo-400/40 mb-4">
          <Sparkles className="h-6 w-6 text-indigo-300" />
        </div>
        <h2 className="text-lg font-semibold text-slate-100 mb-1.5">Start exploring</h2>
        <p className="text-sm text-muted mb-5 leading-relaxed">
          Drop a seed idea on the canvas. Then let the AI ask questions, raise
          counter-points, and branch new directions you can dig into.
        </p>
        <Button variant="primary" onClick={onSeed}>
          <Sparkles className="h-4 w-4" /> Create first idea
        </Button>
      </div>
    </div>
  );
}
