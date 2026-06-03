import * as React from "react";
import ReactFlow, {
  Background,
  Controls,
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
import { generateChildren } from "@/lib/api";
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
    async (action: ActionKind | "user-expand", nodeId: string) => {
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
            .map((n) => (n.id === nodeId ? { ...n, loading: false } : n))
            .concat(additions);
        });
      } catch (e: any) {
        toast.error(e?.message ?? "Something went wrong");
        setRaw((prev) => prev.map((n) => (n.id === nodeId ? { ...n, loading: false } : n)));
      }
    },
    [raw, topic, ancestorsOf, toast]
  );

  const handleEdit = React.useCallback((id: string, text: string) => {
    setRaw((prev) => prev.map((n) => (n.id === id ? { ...n, text } : n)));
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

  // Build RF nodes/edges
  const nodes = React.useMemo<Node<IdeaNodeData>[]>(
    () =>
      raw.map((n) => ({
        id: n.id,
        type: "idea",
        position: { x: n.x, y: n.y },
        data: {
          kind: n.kind,
          text: n.text,
          loading: n.loading,
          onAction: handleAction,
          onEdit: handleEdit,
          onDelete: handleDelete,
        },
      })),
    [raw, handleAction, handleEdit, handleDelete]
  );

  const edges = React.useMemo<Edge[]>(
    () =>
      raw
        .filter((n) => n.parentId)
        .map((n) => ({
          id: `${n.parentId}->${n.id}`,
          source: n.parentId!,
          target: n.id,
          type: "smoothstep",
          animated: !!n.loading,
          markerEnd: { type: MarkerType.ArrowClosed, color: "#475569" },
        })),
    [raw]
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

  return (
    <div className="flex h-screen w-screen overflow-hidden">
      <Sidebar nodeCount={raw.length} />
      <div className="flex-1 flex flex-col min-w-0">
        <Toolbar onAddRoot={addRoot} onReset={reset} topic={topic} onTopicChange={setTopic} />
        <div className="relative flex-1 min-h-0">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            nodeTypes={nodeTypes}
            fitView
            fitViewOptions={{ padding: 0.3, maxZoom: 1 }}
            minZoom={0.3}
            maxZoom={1.5}
            proOptions={{ hideAttribution: false }}
          >
            <Background gap={24} size={1} color="#1f2632" />
            <Controls showInteractive={false} />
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
