import type { ActionKind, NodeKind } from "./types";

export interface Ancestor { kind: NodeKind; text: string }

export interface GeneratedChild { kind: NodeKind; text: string }

export async function generateChildren(payload: {
  action: ActionKind;
  node_kind: NodeKind;
  node_text: string;
  ancestors: Ancestor[];
  root_topic?: string;
}): Promise<GeneratedChild[]> {
  const res = await fetch("/api/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`AI request failed (${res.status}): ${detail || res.statusText}`);
  }
  const json = await res.json();
  return json.children as GeneratedChild[];
}

export async function saveGraph(nodes: unknown, name = "default"): Promise<void> {
  const res = await fetch("/api/save", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ graph: { nodes }, name }),
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`Save failed (${res.status}): ${detail || res.statusText}`);
  }
}

export async function openGraph(name = "default"): Promise<unknown> {
  const res = await fetch(`/api/open?name=${encodeURIComponent(name)}`);
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`Open failed (${res.status}): ${detail || res.statusText}`);
  }
  const json = await res.json();
  return json.graph?.nodes ?? [];
}
