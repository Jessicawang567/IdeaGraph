import * as React from "react";
import { AlertCircle, Info, X } from "lucide-react";
import { cn } from "@/lib/utils";

interface Message {
  text: string;
  kind: "error" | "info";
  action?: { label: string; run: () => void };
}
interface ToastCtx {
  error: (text: string) => void;
  info: (text: string, action?: Message["action"]) => void;
  /** Take away a message whose button no longer applies. */
  dropAction: () => void;
}
const Ctx = React.createContext<ToastCtx>({ error: () => {}, info: () => {}, dropAction: () => {} });
export const useToast = () => React.useContext(Ctx);

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [msg, setMsg] = React.useState<Message | null>(null);
  React.useEffect(() => {
    if (!msg) return;
    const t = setTimeout(() => setMsg(null), 6000);
    return () => clearTimeout(t);
  }, [msg]);
  const value = React.useMemo<ToastCtx>(
    () => ({
      error: (text) => setMsg({ text, kind: "error" }),
      info: (text, action) => setMsg({ text, kind: "info", action }),
      dropAction: () => setMsg((cur) => (cur?.action ? null : cur)),
    }),
    []
  );
  const Icon = msg?.kind === "error" ? AlertCircle : Info;
  return (
    <Ctx.Provider value={value}>
      {children}
      {msg && (
        <div className="fixed bottom-6 left-4 right-4 sm:left-auto sm:right-6 z-50 sm:max-w-sm" role={msg.kind === "error" ? "alert" : "status"}>
          <div
            className={cn(
              "flex items-start gap-3 rounded-lg border px-4 py-3 shadow-lg text-sm",
              msg.kind === "error" ? "border-red-500/40 bg-red-950 text-red-100" : "border-slate-600 bg-slate-800 text-slate-100"
            )}
          >
            <Icon className="h-4 w-4 mt-0.5 shrink-0" />
            <p className="flex-1">{msg.text}</p>
            {msg.action && (
              <button
                className="font-semibold text-indigo-300 hover:text-indigo-200"
                onClick={() => {
                  msg.action!.run();
                  setMsg(null);
                }}
              >
                {msg.action.label}
              </button>
            )}
            <button onClick={() => setMsg(null)} className="opacity-70 hover:opacity-100" aria-label="Dismiss">
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}
    </Ctx.Provider>
  );
}
