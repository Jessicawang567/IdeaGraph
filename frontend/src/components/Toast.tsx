import * as React from "react";
import { AlertCircle, X } from "lucide-react";

interface ToastCtx {
  error: (msg: string) => void;
}
const Ctx = React.createContext<ToastCtx>({ error: () => {} });
export const useToast = () => React.useContext(Ctx);

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [msg, setMsg] = React.useState<string | null>(null);
  React.useEffect(() => {
    if (!msg) return;
    const t = setTimeout(() => setMsg(null), 5000);
    return () => clearTimeout(t);
  }, [msg]);
  return (
    <Ctx.Provider value={{ error: setMsg }}>
      {children}
      {msg && (
        <div className="fixed bottom-6 right-6 z-50 max-w-sm">
          <div className="flex items-start gap-3 rounded-lg border border-red-500/40 bg-red-950/80 backdrop-blur px-4 py-3 shadow-lg">
            <AlertCircle className="h-4 w-4 text-red-300 mt-0.5 shrink-0" />
            <p className="text-sm text-red-100 flex-1">{msg}</p>
            <button
              onClick={() => setMsg(null)}
              className="text-red-300 hover:text-red-100"
              aria-label="Dismiss"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}
    </Ctx.Provider>
  );
}
