import type { ActionKind, NodeKind } from "./types";

export interface ContextCard { kind: NodeKind; text: string }

export interface GeneratedChild { kind: NodeKind; text: string }

const BASE = (import.meta.env.VITE_API_BASE ?? "").replace(/\/+$/, "");

/** Ask Claude for new cards. The key is sent with this one request and not kept. */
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
  let res: Response;
  try {
    res = await fetch(`${BASE}/api/generate`, {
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
    if (res.status === 422) throw new Error("That's too long to send. Shorten the card or its branch.");
    throw new Error("The server isn't responding. Try again in a minute.");
  }
  if (!Array.isArray(json?.children)) throw new Error("The server sent an unexpected reply.");
  return json.children as GeneratedChild[];
}
