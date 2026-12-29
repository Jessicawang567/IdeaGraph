import * as React from "react";
import { Copy, Download, Loader2 } from "lucide-react";
import { planText } from "@/lib/plan";
import type { Plan } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Button } from "./Button";

interface Props {
  topic: string;
  plan?: Plan;
  live: boolean;
  busy: boolean;
  problem: string;
  onMake: () => void;
  /** Set right after a new plan replaced an old one. */
  onBringBack?: () => void;
  onTick: (index: number) => void;
  onDownload: () => void;
  onClose: () => void;
}

export function PlanDialog({ topic, plan, live, busy, problem, onMake, onBringBack, onTick, onDownload, onClose }: Props) {
  const ref = React.useRef<HTMLDialogElement>(null);
  const [copied, setCopied] = React.useState("");
  React.useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);
  React.useEffect(() => setCopied(""), [plan]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(planText(topic, plan!));
      setCopied("Copied.");
    } catch {
      setCopied("Your browser blocked copying. Use Download instead.");
    }
  };
  const done = plan?.steps.filter((s) => s.done).length ?? 0;

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      aria-labelledby="plan-title"
      className="w-[min(92vw,560px)] max-h-[88vh] overflow-y-auto rounded-xl border border-border bg-panel p-6 text-slate-200 shadow-2xl backdrop:bg-black/60"
    >
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <h2 id="plan-title" className="text-lg font-semibold text-slate-100">Action plan</h2>
        {plan?.sample && (
          <span className="rounded border border-slate-600 px-1.5 py-0.5 text-xs font-medium text-slate-300">Sample plan</span>
        )}
        {plan && <span className="ml-auto text-sm text-slate-300">{done} of {plan.steps.length} done</span>}
      </div>

      {!plan && (
        <p className="text-sm leading-relaxed text-slate-300 mb-4">
          Turn your map into a short list of steps you can tick off. Your cards stay as they are.
        </p>
      )}
      {(plan ? plan.sample : !live) && (
        <p className="text-sm leading-relaxed text-slate-300 mb-4">
          {plan ? "This sorts your cards into steps without AI, and the times are rough guesses." : "In demo mode, this sorts your cards into steps without AI."}
        </p>
      )}

      {plan && (
        <ol className="mb-4 divide-y divide-border">
          {plan.steps.map((s, i) => (
            <li key={i}>
              <label className="flex cursor-pointer items-start gap-3 py-2.5 text-sm leading-relaxed">
                <input
                  type="checkbox"
                  checked={!!s.done}
                  onChange={() => onTick(i)}
                  className="mt-1 h-4 w-4 shrink-0 accent-indigo-500"
                />
                <span className={cn("min-w-0 flex-1 break-words", s.done && "text-slate-400 line-through")}>{s.text}</span>
                {s.time && <span className="shrink-0 text-xs leading-6 text-slate-400">{s.time}</span>}
              </label>
            </li>
          ))}
        </ol>
      )}

      <p role="alert" className={cn("text-sm text-red-300", problem && "mb-3")}>{problem}</p>
      <p role="status" className={cn("text-sm text-slate-300", copied && "mb-3")}>{copied}</p>

      {onBringBack && (
        <p className="mb-3 text-sm text-slate-300">
          This replaced your old plan.{" "}
          <button className="font-semibold text-indigo-300 hover:text-indigo-200" onClick={onBringBack}>Bring it back</button>
        </p>
      )}

      <div className="flex flex-wrap justify-end gap-2">
        {plan && (
          <>
            <Button variant="secondary" onClick={copy}><Copy className="h-4 w-4" /> Copy</Button>
            <Button variant="secondary" onClick={onDownload}><Download className="h-4 w-4" /> Download</Button>
          </>
        )}
        <Button variant={plan ? "secondary" : "primary"} onClick={onMake} disabled={busy}>
          {busy && <Loader2 className="h-4 w-4 animate-spin" />}
          {busy ? "Making your plan…" : plan ? "Make a new plan" : "Make my plan"}
        </Button>
        <Button variant="ghost" onClick={onClose}>Close</Button>
      </div>
    </dialog>
  );
}
