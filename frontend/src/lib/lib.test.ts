import { describe, expect, it } from "vitest";
import { demoChildren } from "./demo";
import { CARD_WIDTH, ancestorsOf, branchInfo, descendantsOf, estimateHeight, makeRoom, placeChildren, removeBranch, tidy } from "./graph";
import { outline, planText, samplePlan, tickStep } from "./plan";
import { parseGraph } from "./storage";
import type { RawNode } from "./types";
import { commit, redo, undo, type History } from "./useHistory";

const card = (id: string, parentId: string | null = null, extra: Partial<RawNode> = {}): RawNode => ({
  id, parentId, kind: "ai-content", text: `Card ${id}`, x: 0, y: 0, ...extra,
});

function overlaps(nodes: RawNode[]): string[] {
  const hits: string[] = [];
  nodes.forEach((a, i) =>
    nodes.slice(i + 1).forEach((b) => {
      const x = a.x < b.x + CARD_WIDTH && b.x < a.x + CARD_WIDTH;
      const y = a.y < b.y + estimateHeight(b) && b.y < a.y + estimateHeight(a);
      if (x && y) hits.push(`${a.id}/${b.id}`);
    })
  );
  return hits;
}

const add = (nodes: RawNode[], parent: string, count: number, text = "An idea") => [
  ...nodes,
  ...placeChildren(nodes, parent, Array.from({ length: count }, (_, i) => ({
    id: `${parent}.${nodes.length + i}`, kind: "ai-content" as const, text,
  }))),
];

describe("placing cards", () => {
  it("centres the first children under their parent", () => {
    expect(placeChildren([card("a")], "a", [card("1"), card("2"), card("3")]).map((c) => c.x)).toEqual([-320, 0, 320]);
  });

  it("never overlaps when the same card is expanded again and again", () => {
    let nodes = [card("a")];
    for (let i = 0; i < 6; i++) nodes = add(nodes, "a", i % 2 ? 1 : 3);
    expect(overlaps(nodes)).toEqual([]);
  });

  it("never overlaps when neighbours are expanded, even with long text", () => {
    let nodes = add([card("a")], "a", 3, "long text ".repeat(40));
    for (const n of nodes.slice(1)) nodes = add(nodes, n.id, 3, "more text ".repeat(25));
    for (const n of nodes.slice(4)) nodes = add(nodes, n.id, 2);
    expect(nodes).toHaveLength(31);
    expect(overlaps(nodes)).toEqual([]);
  });

  it("uses the measured height of a tall parent", () => {
    const [c] = placeChildren([card("a")], "a", [card("1")], new Map([["a", 900]]));
    expect(c.y).toBeGreaterThan(900);
  });

  it("adds nothing if the parent is gone", () => {
    expect(placeChildren([], "a", [card("1")])).toEqual([]);
  });

  it("moves cards down when one above them grows", () => {
    let nodes = add([card("a")], "a", 3);
    for (const n of nodes.slice(1)) nodes = add(nodes, n.id, 2);
    for (const id of ["a", nodes[2].id]) {
      const grown = nodes.map((n) => (n.id === id ? { ...n, text: "longer ".repeat(60), summary: "sum ".repeat(60) } : n));
      expect(overlaps(grown).length).toBeGreaterThan(0);
      expect(overlaps(makeRoom(grown, id))).toEqual([]);
    }
  });

  it("leaves cards alone when there is already room", () => {
    const nodes = add([card("a")], "a", 3);
    expect(makeRoom(nodes, "a")).toBe(nodes);
  });

  it("tidies a messy graph without overlaps", () => {
    let nodes = add(add([card("a"), card("b")], "a", 3), "b", 2);
    nodes = add(nodes, nodes[2].id, 4).map((n) => ({ ...n, x: 5, y: 5 }));
    const neat = tidy(nodes);
    expect(overlaps(neat)).toEqual([]);
    expect(neat.map((n) => n.id)).toEqual(nodes.map((n) => n.id));
  });
});

describe("tree helpers", () => {
  const nodes = [card("a"), card("b", "a"), card("c", "b"), card("d", "a")];
  it("finds what is above and below a card", () => {
    expect(ancestorsOf(nodes, "c").map((n) => n.id)).toEqual(["a", "b"]);
    expect(descendantsOf(nodes, "a").map((n) => n.id)).toEqual(["b", "d", "c"]);
  });
  it("counts branches and hides what is inside a collapsed one", () => {
    const { hidden, counts } = branchInfo(nodes.map((n) => (n.id === "b" ? { ...n, collapsed: true } : n)));
    expect([...hidden]).toEqual(["c"]);
    expect(counts.get("a")).toBe(3);
  });
  it("removes a whole branch", () => {
    expect(removeBranch(nodes, "b").map((n) => n.id)).toEqual(["a", "d"]);
  });
});

describe("undo", () => {
  const start: History<number> = { past: [], present: 0, future: [] };
  it("goes back and forward", () => {
    const h = commit(commit(start, 1), 2);
    expect(undo(h).present).toBe(1);
    expect(redo(undo(h)).present).toBe(2);
    expect(undo(undo(undo(h))).present).toBe(0);
  });
  it("treats a run of typing as one step", () => {
    const h = commit(commit(commit(start, 1, "topic"), 2, "topic"), 3, "topic");
    expect(undo(h).present).toBe(0);
  });
  it("forgets redo after a new change", () => {
    expect(redo(commit(undo(commit(start, 1)), 5)).present).toBe(5);
  });
});

describe("opening saved graphs", () => {
  it("opens a file from the old version", () => {
    const old = { nodes: [{ id: "r", parentId: null, kind: "user", text: "Hi", x: 1, y: 2, loading: true }] };
    expect(parseGraph({ default: old })).toEqual(parseGraph(old));
    expect(parseGraph(old)).toEqual({ topic: "", nodes: [{ id: "r", parentId: null, kind: "user", text: "Hi", x: 1, y: 2 }] });
  });
  it("round-trips", () => {
    const g = { topic: "T", nodes: [card("a", null, { collapsed: true, summary: "S", sample: true })] };
    expect(parseGraph(JSON.parse(JSON.stringify(g)))).toEqual(g);
  });
  it("keeps cards whose parent is missing", () => {
    expect(parseGraph({ nodes: [card("a", "gone")] })?.nodes[0].parentId).toBeNull();
  });
  it.each([
    [null], ["text"], [{}], [{ nodes: [1] }],
    [{ nodes: [card("a"), card("a")] }],
    [{ nodes: [{ ...card("a"), x: null }] }],
    [{ nodes: [{ ...card("a"), kind: "poem" }] }],
    [{ nodes: [card("a", "b"), card("b", "a")] }],
  ])("refuses broken data %#", (data) => expect(parseGraph(data)).toBeNull());
});

describe("action plan", () => {
  const nodes = [
    card("a", null, { kind: "user", text: "A bike\nlibrary" }),
    card("q", "a", { kind: "ai-question", text: "Who is it for?" }),
    card("blank", "a", { kind: "user", text: "  " }),
    card("i", "q", { text: "Lend by the week" }),
  ];
  const plan = { steps: samplePlan(nodes), sample: true };

  it("lists cards under the card they came from and skips blank ones", () => {
    expect(outline(nodes).map((c) => [c.text, c.depth])).toEqual([["A bike\nlibrary", 0], ["Who is it for?", 1], ["Lend by the week", 2]]);
  });
  it("builds the sample from the visitor's cards", () => {
    const open = nodes.filter((n) => n.id !== "i");
    expect(samplePlan(open).map((s) => s.text)).toEqual([
      "Write one sentence on what success looks like for “A bike library”",
      "Answer “Who is it for?”",
      "Look at what you learned and choose what to do next",
    ]);
  });
  it("doesn't ask again about questions and comments that have a reply", () => {
    const text = samplePlan([
      ...nodes,
      card("c", "a", { kind: "ai-comment", text: "Theft is a risk" }),
      card("r", "c", { kind: "user", text: "Take deposits" }),
    ]).map((s) => s.text).join("\n");
    expect(text).not.toMatch(/Answer “|Decide what|Try out/);
    expect(text).toContain("someone it affects: “Lend by the week”");
    expect(text).toContain("Act on your reply “Take deposits”");
  });
  it("includes every main idea", () => {
    const first = samplePlan(["x", "y", "z", "w"].map((id) => card(id, null, { kind: "user" })))[0].text;
    expect(first).toBe("Choose which idea to start with: “Card x”, “Card y”, “Card z”, or one of 1 more");
  });
  it("shortens long cards without breaking emoji", () => {
    expect(samplePlan([card("a", null, { text: "🚲".repeat(200) })])[0].text).toContain(`${"🚲".repeat(140)}…”`);
  });
  it("still works when the main card is blank", () => {
    const steps = samplePlan([card("a", null, { text: "" }), card("b", "a")]);
    expect(steps.filter((s) => s.text.includes("Card b"))).toHaveLength(1);
  });
  it("writes a checklist that says it's a sample", () => {
    const text = planText("Bikes", tickStep({ topic: "", nodes, plan }, 0).plan!);
    expect(text).toContain("# Action plan: Bikes\n\nSample plan");
    expect(text).toContain("- [x] Write one sentence on what success looks like for “A bike library” (10 min)");
    expect(text).toContain("- [ ] Check this answer");
  });
  it("is saved with the graph", () => {
    const g = tickStep({ topic: "T", nodes, plan }, 1);
    expect(parseGraph(JSON.parse(JSON.stringify(g)))).toEqual(JSON.parse(JSON.stringify(g)));
  });
  it.each([[null], ["x"], [{}], [{ steps: [] }], [{ steps: [null] }], [{ steps: [{ text: 5 }] }]])(
    "drops a broken plan but keeps the cards %#",
    (bad) => {
      const g = parseGraph({ topic: "T", nodes, plan: bad });
      expect(g?.nodes).toHaveLength(4);
      expect(g).not.toHaveProperty("plan");
    }
  );
});

describe("demo replies", () => {
  it("gives a question, an idea and a comment for AI expand", () => {
    expect(demoChildren("ai-expand", []).map((c) => c.kind)).toEqual(["ai-question", "ai-content", "ai-comment"]);
  });
  it("doesn't repeat itself while unused samples remain", () => {
    const first = demoChildren("expand", []);
    const second = demoChildren("expand", first.map((c) => c.text));
    expect(new Set([...first, ...second].map((c) => c.text)).size).toBe(4);
  });
});
