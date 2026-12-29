import { planText } from "./plan";
import type { Graph, NodeKind, Plan, RawNode } from "./types";

export const KEY = "ideagraph:v1";
const KINDS: NodeKind[] = ["user", "ai-question", "ai-comment", "ai-content"];

/** A saved plan, or nothing if it can't be read: the cards matter more. */
function parsePlan(data: unknown): Plan | undefined {
  const { steps, sample } = (data ?? {}) as { steps?: unknown; sample?: unknown };
  if (!Array.isArray(steps) || steps.length === 0) return undefined;
  if (!steps.every((s) => s && typeof s.text === "string" && s.text.trim())) return undefined;
  return {
    steps: steps.map((s) => ({
      text: s.text,
      ...(typeof s.time === "string" && s.time && { time: s.time }),
      ...(s.done === true && { done: true }),
    })),
    ...(sample === true && { sample: true }),
  };
}

/** Check data from a file or the browser. Returns null if it isn't a graph. */
export function parseGraph(data: unknown): Graph | null {
  if (!data || typeof data !== "object") return null;
  // The first version of the app kept its graph under "default".
  const source = "nodes" in data ? data : (data as { default?: unknown }).default;
  if (!source || typeof source !== "object") return null;
  const { nodes, topic, plan: savedPlan } = source as { nodes?: unknown; topic?: unknown; plan?: unknown };
  if (!Array.isArray(nodes)) return null;

  const ids = new Set<string>();
  const clean: RawNode[] = [];
  for (const n of nodes) {
    if (!n || typeof n !== "object") return null;
    if (typeof n.id !== "string" || typeof n.text !== "string" || ids.has(n.id)) return null;
    if (!KINDS.includes(n.kind) || !Number.isFinite(n.x) || !Number.isFinite(n.y)) return null;
    ids.add(n.id);
    clean.push({
      id: n.id,
      parentId: typeof n.parentId === "string" ? n.parentId : null,
      kind: n.kind,
      text: n.text,
      x: n.x,
      y: n.y,
      ...(n.collapsed === true && { collapsed: true }),
      ...(typeof n.summary === "string" && n.summary && { summary: n.summary }),
      ...(n.summarySample === true && { summarySample: true }),
      ...(n.edited === true && { edited: true }),
      ...(n.sample === true && { sample: true }),
    });
  }

  // Every card must lead up to a root: cut links to missing cards, refuse loops.
  const parent = new Map(clean.map((n) => [n.id, n.parentId]));
  for (const n of clean) {
    if (n.parentId && !ids.has(n.parentId)) {
      n.parentId = null;
      parent.set(n.id, null);
    }
  }
  const safe = new Set<string>();
  for (const n of clean) {
    const path = new Set<string>();
    let cur: string | null | undefined = n.id;
    while (cur && !safe.has(cur)) {
      if (path.has(cur)) return null;
      path.add(cur);
      cur = parent.get(cur);
    }
    path.forEach((id) => safe.add(id));
  }
  const plan = parsePlan(savedPlan);
  return { topic: typeof topic === "string" ? topic : "", nodes: clean, ...(plan && { plan }) };
}

export function loadSaved(): Graph | null {
  try {
    return parseGraph(JSON.parse(localStorage.getItem(KEY) ?? "null"));
  } catch {
    return null;
  }
}

/** Returns false if the browser refused (storage full or blocked). */
export function saveLocal(graph: Graph): boolean {
  try {
    localStorage.setItem(KEY, JSON.stringify(graph));
    return true;
  } catch {
    return false;
  }
}

function download(topic: string, ending: string, content: string, type: string): void {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const name = topic.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 50).replace(/^-|-$/g, "");
  const a = document.createElement("a");
  a.href = url;
  a.download = `${name || "ideagraph"}${ending}`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const downloadGraph = (graph: Graph) =>
  download(graph.topic, ".json", JSON.stringify(graph, null, 2), "application/json");

export const downloadPlan = (topic: string, plan: Plan) =>
  download(topic, "-plan.md", planText(topic, plan), "text/markdown");
