import * as React from "react";
import ReactFlow, {
  Background,
  Controls,
  MiniMap,
  type Edge,
  type Node,
  type NodeChange,
  type EdgeChange,
  applyNodeChanges,
  applyEdgeChanges,
  MarkerType,
} from "reactflow";

import { IdeaNode } from "@/components/IdeaNode";
import { Sidebar } from "@/components/Sidebar";
import { Toolbar } from "@/components/Toolbar";
import { EmptyState } from "@/components/EmptyState";
import { ToastProvider, useToast } from "@/components/Toast";
import { generateChildren, saveGraph, openGraph } from "@/lib/api";
import type { ActionKind, IdeaNodeData, NodeKind } from "@/lib/types";
import { uid } from "@/lib/utils";

const nodeTypes = { idea: IdeaNode };

interface RawNode {
  id: string;
  parentId: string | null;
  kind: NodeKind;
  text: string;
  x: number;
  y: number;
  loading?: boolean;
  collapsed?: boolean;
  summary?: string;
  edited?: boolean;
}

const SEED_TOPIC = "Designing tools that make people smarter";
const SEED_TEXT = "What if AI didn't just answer — it helped me think in branches?";

function makeSeed(): RawNode[] {
  return [
    {
      id: uid("root"),
      parentId: null,
      kind: "user",
      text: SEED_TEXT,
      x: 480,
      y: 80,
    },
  ];
}

function childPosition(parent: RawNode, index: number, siblingCount: number): { x: number; y: number } {
  const spread = 320;
  const offset = (index - (siblingCount - 1) / 2) * spread;
  return { x: parent.x + offset, y: parent.y + 240 };
}

function InnerApp() {
  const toast = useToast();
  const [raw, setRaw] = React.useState<RawNode[]>(() => makeSeed());
  const [topic, setTopic] = React.useState(SEED_TOPIC);

  // ancestors helper
  const ancestorsOf = React.useCallback(
    (id: string): RawNode[] => {
      const map = new Map(raw.map((n) => [n.id, n]));
      const chain: RawNode[] = [];
      let cur = map.get(id);
      while (cur && cur.parentId) {
        const p = map.get(cur.parentId);
        if (!p) break;
        chain.unshift(p);
        cur = p;
      }
      return chain;
    },
    [raw]
  );

  const handleAction = React.useCallback(
    async (action: ActionKind | "user-expand" | "summarize-subtree", nodeId: string) => {
      const node = raw.find((n) => n.id === nodeId);
      if (!node) return;
      const siblings = raw.filter((n) => n.parentId === nodeId);

      if (action === "user-expand") {
        const newNode: RawNode = {
          id: uid("user"),
          parentId: nodeId,
          kind: "user",
          text: "",
          ...childPosition(node, siblings.length, siblings.length + 1),
        };
        setRaw((prev) => [...prev, newNode]);
        return;
      }

      if (action === "summarize-subtree") {
        // Gather descendants' text as "ancestors" context for the summarize prompt.
        const childrenOf = new Map<string, RawNode[]>();
        raw.forEach((n) => {
          if (n.parentId) {
            const arr = childrenOf.get(n.parentId) ?? [];
            arr.push(n);
            childrenOf.set(n.parentId, arr);
          }
        });
        const descendants: RawNode[] = [];
        const stack = [...(childrenOf.get(nodeId) ?? [])];
        while (stack.length) {
          const cur = stack.pop()!;
          descendants.push(cur);
          (childrenOf.get(cur.id) ?? []).forEach((c) => stack.push(c));
        }
        if (descendants.length === 0) {
          toast.error("Nothing to summarize — this node has no children.");
          return;
        }
        setRaw((prev) => prev.map((n) => (n.id === nodeId ? { ...n, loading: true } : n)));
        try {
          const ancestorsCtx = descendants.map((d) => ({ kind: d.kind, text: d.text }));
          const children = await generateChildren({
            action: "summarize",
            node_kind: node.kind,
            node_text: node.text,
            ancestors: ancestorsCtx,
            root_topic: topic || undefined,
          });
          const summaryText = children[0]?.text ?? "";
          setRaw((prev) =>
            prev.map((n) =>
              n.id === nodeId
                ? { ...n, loading: false, summary: summaryText, collapsed: true }
                : n
            )
          );
        } catch (e: any) {
          toast.error(e?.message ?? "Summarize failed");
          setRaw((prev) => prev.map((n) => (n.id === nodeId ? { ...n, loading: false } : n)));
        }
        return;
      }

      // AI action
      setRaw((prev) => prev.map((n) => (n.id === nodeId ? { ...n, loading: true } : n)));
      try {
        const ancestors = ancestorsOf(nodeId).map((a) => ({ kind: a.kind, text: a.text }));
        const children = await generateChildren({
          action,
          node_kind: node.kind,
          node_text: node.text,
          ancestors,
          root_topic: topic || undefined,
        });
        setRaw((prev) => {
          const existingChildCount = prev.filter((n) => n.parentId === nodeId).length;
          const additions: RawNode[] = children.map((c, i) => ({
            id: uid(c.kind),
            parentId: nodeId,
            kind: c.kind,
            text: c.text,
            ...childPosition(node, existingChildCount + i, existingChildCount + children.length),
          }));
          return prev
            .map((n) => (n.id === nodeId ? { ...n, loading: false, edited: false } : n))
            .concat(additions);
        });
      } catch (e: any) {
        toast.error(e?.message ?? "Something went wrong");
        setRaw((prev) => prev.map((n) => (n.id === nodeId ? { ...n, loading: false } : n)));
      }
    },
    [raw, topic, ancestorsOf, toast]
  );

  const handleToggleCollapse = React.useCallback((id: string) => {
    setRaw((prev) => prev.map((n) => (n.id === id ? { ...n, collapsed: !n.collapsed } : n)));
  }, []);

  const handleEdit = React.useCallback((id: string, text: string) => {
    setRaw((prev) =>
      prev.map((n) =>
        n.id === id ? { ...n, text, edited: n.kind !== "user" ? true : n.edited } : n
      )
    );
  }, []);

  const handleDelete = React.useCallback((id: string) => {
    setRaw((prev) => {
      // remove node + descendants
      const childrenOf = new Map<string, string[]>();
      prev.forEach((n) => {
        if (n.parentId) {
          const arr = childrenOf.get(n.parentId) ?? [];
          arr.push(n.id);
          childrenOf.set(n.parentId, arr);
        }
      });
      const toRemove = new Set<string>();
      const stack = [id];
      while (stack.length) {
        const cur = stack.pop()!;
        toRemove.add(cur);
        (childrenOf.get(cur) ?? []).forEach((c) => stack.push(c));
      }
      return prev.filter((n) => !toRemove.has(n.id));
    });
  }, []);

  // Build child index + collapsed-hidden set
  const { hidden, descendantCounts } = React.useMemo(() => {
    const childrenOf = new Map<string, string[]>();
    raw.forEach((n) => {
      if (n.parentId) {
        const arr = childrenOf.get(n.parentId) ?? [];
        arr.push(n.id);
        childrenOf.set(n.parentId, arr);
      }
    });
    const counts = new Map<string, number>();
    // descendant count (post-order)
    const countOf = (id: string): number => {
      if (counts.has(id)) return counts.get(id)!;
      const kids = childrenOf.get(id) ?? [];
      let total = kids.length;
      for (const k of kids) total += countOf(k);
      counts.set(id, total);
      return total;
    };
    raw.forEach((n) => countOf(n.id));

    const hiddenSet = new Set<string>();
    raw.forEach((n) => {
      if (!n.collapsed) return;
      const stack = [...(childrenOf.get(n.id) ?? [])];
      while (stack.length) {
        const cur = stack.pop()!;
        hiddenSet.add(cur);
        (childrenOf.get(cur) ?? []).forEach((c) => stack.push(c));
      }
    });
    return { hidden: hiddenSet, descendantCounts: counts };
  }, [raw]);

  // Build RF nodes/edges
  const nodes = React.useMemo<Node<IdeaNodeData>[]>(
    () =>
      raw
        .filter((n) => !hidden.has(n.id))
        .map((n) => ({
          id: n.id,
          type: "idea",
          position: { x: n.x, y: n.y },
          data: {
            kind: n.kind,
            text: n.text,
            loading: n.loading,
            collapsed: n.collapsed,
            descendantCount: descendantCounts.get(n.id) ?? 0,
            summary: n.summary,
            edited: n.edited,
            onAction: handleAction,
            onEdit: handleEdit,
            onDelete: handleDelete,
            onToggleCollapse: handleToggleCollapse,
          },
        })),
    [raw, hidden, descendantCounts, handleAction, handleEdit, handleDelete, handleToggleCollapse]
  );

  const edges = React.useMemo<Edge[]>(
    () =>
      raw
        .filter((n) => n.parentId && !hidden.has(n.id) && !hidden.has(n.parentId!))
        .map((n) => ({
          id: `${n.parentId}->${n.id}`,
          source: n.parentId!,
          target: n.id,
          type: "smoothstep",
          animated: !!n.loading,
          markerEnd: { type: MarkerType.ArrowClosed, color: "#475569" },
        })),
    [raw, hidden]
  );

  const onNodesChange = React.useCallback((changes: NodeChange[]) => {
    setRaw((prev) => {
      const next = applyNodeChanges(
        changes,
        prev.map((n) => ({ id: n.id, position: { x: n.x, y: n.y }, data: {}, type: "idea" })) as Node[]
      );
      const posById = new Map(next.map((n) => [n.id, n.position]));
      return prev.map((n) => {
        const p = posById.get(n.id);
        return p ? { ...n, x: p.x, y: p.y } : n;
      });
    });
  }, []);

  const onEdgesChange = React.useCallback((_: EdgeChange[]) => {
    // edges are derived; no-op
  }, []);

  const addRoot = React.useCallback(() => {
    const roots = raw.filter((n) => !n.parentId);
    const x = roots.length ? Math.max(...roots.map((r) => r.x)) + 360 : 480;
    setRaw((prev) => [
      ...prev,
      { id: uid("root"), parentId: null, kind: "user", text: "", x, y: 80 },
    ]);
  }, [raw]);

  const reset = React.useCallback(() => {
    setRaw(makeSeed());
    setTopic(SEED_TOPIC);
  }, []);

  const handleSave = React.useCallback(async () => {
    try {
      await saveGraph(raw);
    } catch (e: any) {
      toast.error(e?.message ?? "Save failed");
    }
  }, [raw, toast]);

  const handleOpen = React.useCallback(async () => {
    try {
      const nodes = (await openGraph()) as RawNode[];
      if (!Array.isArray(nodes) || nodes.length === 0) {
        toast.error("No saved graph found");
        return;
      }
      setRaw(nodes.map((n) => ({ ...n, loading: false })));
    } catch (e: any) {
      toast.error(e?.message ?? "Open failed");
    }
  }, [toast]);

  return (
    <div className="flex h-screen w-screen overflow-hidden">
      <Sidebar nodeCount={raw.length} />
      <div className="flex-1 flex flex-col min-w-0">
        <Toolbar onAddRoot={addRoot} onReset={reset} topic={topic} onTopicChange={setTopic} onSave={handleSave} onOpen={handleOpen} />
        <div className="relative flex-1 min-h-0">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            nodeTypes={nodeTypes}
            fitView
            fitViewOptions={{ padding: 0.3, maxZoom: 1 }}
            minZoom={0.1}
            maxZoom={2}
            panOnScroll
            zoomOnScroll
            zoomOnPinch
            proOptions={{ hideAttribution: false }}
          >
            <Background gap={24} size={1} color="#1f2632" />
            <Controls showInteractive={false} />
            <MiniMap
              pannable
              zoomable
              maskColor="rgba(15,23,42,0.6)"
              nodeColor={(n) => {
                const kind = (n.data as IdeaNodeData | undefined)?.kind;
                switch (kind) {
                  case "user": return "#6366f1";
                  case "ai-question": return "#f59e0b";
                  case "ai-comment": return "#f43f5e";
                  case "ai-content": return "#10b981";
                  default: return "#64748b";
                }
              }}
              style={{ background: "rgba(15,23,42,0.85)", border: "1px solid #1f2632" }}
            />
          </ReactFlow>
          {raw.length === 0 && <EmptyState onSeed={addRoot} />}
        </div>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <ToastProvider>
      <InnerApp />
    </ToastProvider>
  );
}
