import * as React from "react";

const LIMIT = 100;

export interface History<T> {
  past: T[];
  present: T;
  future: T[];
  /** Set while typing, so a run of keystrokes is one undo step. */
  group?: string;
}

/** Change the present as one undoable step. Steps sharing a `group` merge. */
export function commit<T>(h: History<T>, next: T, group?: string): History<T> {
  if (next === h.present) return h;
  if (group && group === h.group) return { ...h, present: next, future: [] };
  return { past: [...h.past, h.present].slice(-LIMIT), present: next, future: [], group };
}

export function undo<T>(h: History<T>): History<T> {
  if (h.past.length === 0) return h;
  return {
    past: h.past.slice(0, -1),
    present: h.past[h.past.length - 1],
    future: [h.present, ...h.future],
  };
}

export function redo<T>(h: History<T>): History<T> {
  if (h.future.length === 0) return h;
  return { past: [...h.past, h.present], present: h.future[0], future: h.future.slice(1) };
}

export function useHistory<T>(initial: () => T) {
  const [h, setH] = React.useState<History<T>>(() => ({ past: [], present: initial(), future: [] }));
  const change = React.useCallback(
    (update: (cur: T) => T, group?: string) => setH((cur) => commit(cur, update(cur.present), group)),
    []
  );
  return {
    value: h.present,
    change,
    undo: React.useCallback(() => setH(undo), []),
    redo: React.useCallback(() => setH(redo), []),
    canUndo: h.past.length > 0,
    canRedo: h.future.length > 0,
  };
}
