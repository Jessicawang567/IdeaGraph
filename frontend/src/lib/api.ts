import type { PlanCard } from "./plan";
import type { ActionKind, NodeKind, PlanStep } from "./types";

export interface ContextCard { kind: NodeKind; text: string }

export interface GeneratedChild { kind: NodeKind; text: string }

const BASE = (import.meta.env.VITE_API_BASE ?? "").replace(/\/+$/, "");

/** The free server sleeps when unused. Waking it early makes the first live reply faster. */
export const wakeServer = () => void fetch(`${BASE}/api/health`).catch(() => {});

/** Send one request to our server. The key goes with this request only and is not kept. */
async function post(path: string, payload: unknown, apiKey: string, tooLong: string) {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Claude-Key": apiKey },
      body: JSON.stringify(payload),
    });
  } catch {
    throw new Error("Couldn't reach the server. Check your connection and try again.");
  }
  const json = await res.json().catch(() => null);
  if (!res.ok) {
    if (typeof json?.detail === "string") throw new Error(json.detail);
    if (res.status === 422) throw new Error(tooLong);
    throw new Error("The server isn't responding. Try again in a minute.");
  }
  return json;
}

/** Ask Claude for new cards. */
export async function generateChildren(
  payload: {
    action: ActionKind;
    node_kind: NodeKind;
    node_text: string;
    ancestors: ContextCard[];
    descendants: ContextCard[];
    root_topic?: string;
  },
  apiKey: string
): Promise<GeneratedChild[]> {
  const json = await post("/api/generate", payload, apiKey, "That's too long to send. Shorten the card or its branch.");
  if (!Array.isArray(json?.children)) throw new Error("The server sent an unexpected reply.");
  return json.children as GeneratedChild[];
}

/** Ask Claude to turn the whole map into steps. */
export async function generatePlan(topic: string, cards: PlanCard[], apiKey: string): Promise<PlanStep[]> {
  const json = await post("/api/plan", { topic, cards }, apiKey, "This map is too big to turn into one plan. Remove some cards first.");
  if (!Array.isArray(json?.steps)) throw new Error("The server sent an unexpected reply.");
  return json.steps as PlanStep[];
}
