import type { RawNode } from "./types";

export const CARD_WIDTH = 280;
const GAP_X = 40;
const GAP_Y = 60;

/** Measured card heights by id. Cards not drawn yet are estimated instead. */
export type Heights = ReadonlyMap<string, number>;

const lines = (text: string, perLine: number) =>
  text.split("\n").reduce((sum, l) => sum + Math.max(1, Math.ceil(l.length / perLine)), 0);

/** A slightly generous guess, so cards end up too far apart rather than overlapping. */
export function estimateHeight(n: RawNode): number {
  const buttons = n.kind === "user" ? 48 : 84;
  const summary = n.summary ? 50 + lines(n.summary, 32) * 17 : 0;
  return 75 + lines(n.text, 28) * 23 + buttons + summary + (n.edited ? 36 : 0);
}

const heightOf = (n: RawNode, heights: Heights) =>
  Math.max(heights.get(n.id) ?? 0, estimateHeight(n));

export function childrenByParent(nodes: RawNode[]): Map<string, RawNode[]> {
  const map = new Map<string, RawNode[]>();
  for (const n of nodes) {
    if (!n.parentId) continue;
    const list = map.get(n.parentId);
    if (list) list.push(n);
    else map.set(n.parentId, [n]);
  }
  return map;
}

/** Cards from the root down to the parent of `id`. */
export function ancestorsOf(nodes: RawNode[], id: string): RawNode[] {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const chain: RawNode[] = [];
  let cur = byId.get(byId.get(id)?.parentId ?? "");
  while (cur && !chain.includes(cur)) {
    chain.unshift(cur);
    cur = byId.get(cur.parentId ?? "");
  }
  return chain;
}

/** Every card below `id`, parents before children. */
export function descendantsOf(nodes: RawNode[], id: string): RawNode[] {
  const kids = childrenByParent(nodes);
  const found: RawNode[] = [];
  const queue = [...(kids.get(id) ?? [])];
  while (queue.length) {
    const n = queue.shift()!;
    found.push(n);
    queue.push(...(kids.get(n.id) ?? []));
  }
  return found;
}

/** Which cards sit inside a collapsed branch, and how many cards are below each one. */
export function branchInfo(nodes: RawNode[]): { hidden: Set<string>; counts: Map<string, number> } {
  const kids = childrenByParent(nodes);
  const hidden = new Set<string>();
  const counts = new Map<string, number>();
  const visit = (n: RawNode, isHidden: boolean): number => {
    if (isHidden) hidden.add(n.id);
    let count = 0;
    for (const k of kids.get(n.id) ?? []) count += 1 + visit(k, isHidden || !!n.collapsed);
    counts.set(n.id, count);
    return count;
  };
  nodes.filter((n) => !n.parentId).forEach((root) => visit(root, false));
  return { hidden, counts };
}

/** After a card gets taller, move everything beneath it down so nothing is covered. */
export function makeRoom(nodes: RawNode[], id: string, heights: Heights = new Map()): RawNode[] {
  const card = nodes.find((n) => n.id === id);
  if (!card) return nodes;
  const beneath = nodes.filter(
    (n) => n.y > card.y && n.x < card.x + CARD_WIDTH && card.x < n.x + CARD_WIDTH
  );
  const kids = nodes.filter((n) => n.parentId === id && n.y > card.y);
  const top = Math.min(...[...beneath, ...kids].map((n) => n.y));
  const shift = card.y + heightOf(card, heights) + GAP_X - top;
  if (!Number.isFinite(shift) || shift <= 0) return nodes;
  return nodes.map((n) => (n.id !== id && n.y >= top ? { ...n, y: n.y + shift } : n));
}

export function removeBranch(nodes: RawNode[], id: string): RawNode[] {
  const gone = new Set([id, ...descendantsOf(nodes, id).map((n) => n.id)]);
  return nodes.filter((n) => !gone.has(n.id));
}

/** Put new cards in a row under their parent, in the nearest space with no cards in it. */
export function placeChildren(
  nodes: RawNode[],
  parentId: string,
  fresh: Omit<RawNode, "x" | "y" | "parentId">[],
  heights: Heights = new Map()
): RawNode[] {
  const parent = nodes.find((n) => n.id === parentId);
  if (!parent || fresh.length === 0) return [];
  const y = parent.y + heightOf(parent, heights) + GAP_Y;
  const cards = fresh.map((f) => ({ ...f, parentId, x: 0, y }));
  const width = cards.length * (CARD_WIDTH + GAP_X) - GAP_X;
  const height = Math.max(...cards.map((c) => heightOf(c, heights)));
  const inRow = nodes.filter((n) => n.y < y + height + GAP_X && n.y + heightOf(n, heights) + GAP_X > y);
  const free = (x: number) =>
    inRow.every((n) => x + width + GAP_X <= n.x || n.x + CARD_WIDTH + GAP_X <= x);

  const centre = parent.x + CARD_WIDTH / 2 - width / 2;
  // The nearest free space is either straight below, or touching some card's side.
  const options = [
    centre,
    ...inRow.flatMap((n) => [n.x + CARD_WIDTH + GAP_X, n.x - width - GAP_X]),
  ].sort((a, b) => Math.abs(a - centre) - Math.abs(b - centre));
  const left = options.find(free) ?? centre;
  return cards.map((c, i) => ({ ...c, x: left + i * (CARD_WIDTH + GAP_X) }));
}

/** Re-arrange every card into neat trees, side by side. */
export function tidy(nodes: RawNode[], heights: Heights = new Map()): RawNode[] {
  const kids = childrenByParent(nodes);
  const ids = new Set(nodes.map((n) => n.id));
  const pos = new Map<string, { x: number; y: number }>();

  // Returns the right edge of the branch it placed.
  const place = (n: RawNode, left: number, y: number): number => {
    const below = kids.get(n.id) ?? [];
    let right = left;
    below.forEach((k, i) => {
      right = place(k, i ? right + GAP_X : left, y + heightOf(n, heights) + GAP_Y);
    });
    const width = Math.max(right - left, CARD_WIDTH);
    if (below.length === 0) {
      pos.set(n.id, { x: left, y });
    } else {
      const first = pos.get(below[0].id)!.x;
      const last = pos.get(below[below.length - 1].id)!.x;
      pos.set(n.id, { x: (first + last) / 2, y });
    }
    return left + width;
  };

  let left = 0;
  for (const root of nodes.filter((n) => !n.parentId || !ids.has(n.parentId))) {
    left = place(root, left, 0) + GAP_X * 2;
  }
  return nodes.map((n) => ({ ...n, ...pos.get(n.id) }));
}
