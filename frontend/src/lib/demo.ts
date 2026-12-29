import type { GeneratedChild } from "./api";
import type { ActionKind } from "./types";

/**
 * Sample replies for visitors without an API key. They are written to fit any
 * idea, and the app labels every one of them as a sample.
 */
const QUESTIONS = [
  "Who needs this most, and what do they do today instead?",
  "What would have to be true for this to work?",
  "What is the smallest version you could try this week?",
  "How would you know, a month from now, that it's working?",
];
const IDEAS = [
  "Start with one small group of people you can talk to directly, and shape the first version around them.",
  "Run a quick trial by hand before building anything. It shows which parts people really use.",
  "Pick one thing this should do better than anything else, and leave the rest for later.",
  "Pair up with someone who already reaches the people you want to help.",
];
const COMMENTS = [
  "This covers a lot of ground. Narrowing it to one situation would make the next step clearer.",
  "The biggest risk may be getting people to change a habit, not building the thing itself.",
  "There's a hidden assumption here that people will find this on their own.",
  "The time this takes to run each week matters as much as the cost to start.",
];
const ANSWERS = [
  "Probably the people who already work around this problem themselves. Ask three of them how they cope today.",
  "Try it at a small scale and measure one number. If that number moves, the answer is likely yes.",
  "It depends on who goes first. Choose one group, answer it for them, then see if it holds for others.",
];
const REPHRASED = [
  "Which one person would miss this most if it disappeared tomorrow?",
  "What is the one result that would make this worth doing?",
  "What would you need to see in the next two weeks to keep going?",
];

const SAMPLES: Record<Exclude<ActionKind, "summarize">, [GeneratedChild["kind"], string[]][]> = {
  "ai-expand": [["ai-question", QUESTIONS], ["ai-content", IDEAS], ["ai-comment", COMMENTS]],
  "ai-answer": [["ai-content", ANSWERS]],
  "rephrase-question": [["ai-question", REPHRASED]],
  "ai-elaborate": [["ai-content", IDEAS]],
  "ai-counter": [["ai-comment", COMMENTS]],
  expand: [["ai-content", IDEAS], ["ai-content", IDEAS]],
  critique: [["ai-comment", COMMENTS]],
  "branch-alternative": [["ai-content", IDEAS]],
};

/** Pick samples, choosing ones that aren't on the canvas yet while there are any. */
export function demoChildren(
  action: ActionKind,
  used: string[],
  branch: { text: string }[] = []
): GeneratedChild[] {
  if (action === "summarize") {
    const first = branch[0]?.text.trim() ?? "";
    const start = first.length > 80 ? `${first.slice(0, 80).trimEnd()}…` : first;
    const count = `${branch.length} ${branch.length === 1 ? "card" : "cards"}`;
    return [{ kind: "ai-content", text: `This branch has ${count}, starting with “${start}”` }];
  }
  const seen = new Set(used);
  return SAMPLES[action].map(([kind, pool]) => {
    const text = pool.find((t) => !seen.has(t)) ?? pool[used.length % pool.length];
    seen.add(text);
    return { kind, text };
  });
}
