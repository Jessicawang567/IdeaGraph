import { childrenByParent } from "./graph";
import type { Graph, Plan, PlanStep, RawNode } from "./types";

export interface PlanCard { kind: RawNode["kind"]; text: string; depth: number }

/** The written cards as an outline: each card is followed by the cards beneath it. */
export function outline(nodes: RawNode[]): PlanCard[] {
  const kids = childrenByParent(nodes);
  const cards: PlanCard[] = [];
  const visit = (n: RawNode, depth: number) => {
    if (n.text.trim()) cards.push({ kind: n.kind, text: n.text, depth });
    (kids.get(n.id) ?? []).forEach((k) => visit(k, depth + 1));
  };
  nodes.filter((n) => !n.parentId).forEach((root) => visit(root, 0));
  return cards;
}

const oneLine = (text: string) => text.trim().replace(/\s+/g, " ");

const quote = (text: string, limit = 140) => {
  const letters = Array.from(oneLine(text)); // keeps emoji whole
  return `“${letters.length > limit ? `${letters.slice(0, limit).join("").trimEnd()}…` : letters.join("")}”`;
};

/** A plan for visitors without an API key. It sorts their own cards into steps, without AI. */
export function samplePlan(nodes: RawNode[]): PlanStep[] {
  const kids = childrenByParent(nodes);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const written = nodes.filter((n) => n.text.trim());
  const roots = written.filter((n) => !n.parentId);
  const main = roots.length ? roots : written.slice(0, 1);
  const rest = written.filter((n) => !main.includes(n));

  const above = (n: RawNode) => (n.parentId ? byId.get(n.parentId)?.kind : undefined);
  const below = (n: RawNode) => (kids.get(n.id) ?? []).filter((k) => k.text.trim());
  const isAnswer = (n: RawNode) => above(n) === "ai-question" && n.kind !== "ai-question";
  const isReply = (n: RawNode) => above(n) === "ai-comment" && n.kind === "user";
  const pick = (count: number, words: string, time: string, test: (n: RawNode) => boolean) =>
    rest.filter(test).slice(0, count).map((n) => ({ text: `${words} ${quote(n.text)}`, time }));

  const more = main.length > 3 ? `, or one of ${main.length - 3} more` : "";
  return [
    ...(main.length > 1
      ? [
          { text: `Choose which idea to start with: ${main.slice(0, 3).map((n) => quote(n.text, 60)).join(", ")}${more}`, time: "10 min" },
          { text: "Write one sentence on what success looks like for it", time: "10 min" },
        ]
      : [{ text: `Write one sentence on what success looks like for ${quote(main[0].text)}`, time: "10 min" }]),
    // Questions and comments that already have a reply are dealt with.
    ...pick(2, "Answer", "20 min", (n) => n.kind === "ai-question" && below(n).length === 0),
    ...pick(1, "Decide what to do about", "15 min", (n) => n.kind === "ai-comment" && !below(n).some(isReply)),
    ...pick(1, "Check this answer with someone it affects:", "30 min", isAnswer),
    ...pick(1, "Act on your reply", "1 hour", isReply),
    ...pick(2, "Try out", "1 hour", (n) => n.kind === "user" && !isAnswer(n) && !isReply(n)),
    ...pick(1, "Try out", "1 hour", (n) => n.kind === "ai-content" && !isAnswer(n)),
    { text: "Look at what you learned and choose what to do next", time: "15 min" },
  ];
}

/** The plan as text to paste or save. The checklist also works in Markdown apps. */
export function planText(topic: string, plan: Plan): string {
  const title = oneLine(topic);
  const steps = plan.steps.map(
    (s) => `- [${s.done ? "x" : " "}] ${oneLine(s.text)}${s.time ? ` (${oneLine(s.time)})` : ""}`
  );
  return [
    `# Action plan${title ? `: ${title}` : ""}`,
    "",
    ...(plan.sample ? ["Sample plan, made from your cards without AI.", ""] : []),
    ...steps,
    "",
  ].join("\n");
}

export const tickStep = (g: Graph, index: number): Graph =>
  g.plan
    ? {
        ...g,
        plan: {
          ...g.plan,
          steps: g.plan.steps.map((s, i) => (i === index ? { ...s, done: s.done ? undefined : true } : s)),
        },
      }
    : g;
