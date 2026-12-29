import * as React from "react";
import { Button } from "./Button";

interface Props {
  live: boolean;
  onUse: (key: string) => void;
  onDemo: () => void;
  onClose: () => void;
}

export function KeyDialog({ live, onUse, onDemo, onClose }: Props) {
  const ref = React.useRef<HTMLDialogElement>(null);
  const [key, setKey] = React.useState("");
  const [problem, setProblem] = React.useState("");
  React.useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      aria-labelledby="key-title"
      className="w-[min(92vw,460px)] rounded-xl border border-border bg-panel p-6 text-slate-200 shadow-2xl backdrop:bg-black/60"
    >
      <h2 id="key-title" className="text-lg font-semibold text-slate-100 mb-2">
        {live ? "Live AI is on" : "You're in demo mode"}
      </h2>
      <p className="text-sm leading-relaxed text-slate-300 mb-4">
        {live
          ? "New cards are written by Claude and billed to your key. Refreshing the page forgets the key."
          : "The AI buttons add prepared samples, not replies to your idea. For real replies, use your own Claude API key. You pay Anthropic for what you use."}
      </p>
      {live ? (
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Close</Button>
          <Button variant="primary" onClick={onDemo}>Forget key</Button>
        </div>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const k = key.trim();
            if (/^[\x21-\x7e]+$/.test(k)) onUse(k);
            else setProblem("That key has a space or special character in it. Copy it again.");
          }}
        >
          <label htmlFor="claude-key" className="block text-sm font-medium mb-1">Claude API key</label>
          <input
            id="claude-key"
            // Not a password field, so browsers don't offer to save the key.
            type="text"
            autoComplete="off"
            spellCheck={false}
            style={{ WebkitTextSecurity: "disc" } as React.CSSProperties}
            aria-describedby="key-problem"
            value={key}
            onChange={(e) => {
              setKey(e.target.value);
              setProblem("");
            }}
            className="w-full rounded-md border border-slate-600 bg-slate-900 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400"
          />
          <p id="key-problem" role="alert" className="text-sm text-red-300">{problem}</p>
          <p className="mt-2 mb-4 text-xs leading-relaxed text-muted">
            Your key stays in this tab until you refresh. It passes through this site's server to reach Claude and is never saved.
          </p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>Stay in demo</Button>
            <Button type="submit" variant="primary" disabled={!key.trim()}>Use key</Button>
          </div>
        </form>
      )}
    </dialog>
  );
}
