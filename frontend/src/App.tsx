import * as React from "react";
import ReactFlow, {
  Background,
  Controls,
  MiniMap,
  ReactFlowProvider,
  type Edge,
  type Node,
  type NodeChange,
  MarkerType,
  useReactFlow,
} from "reactflow";

import { IdeaNode } from "@/components/IdeaNode";
import { KeyDialog } from "@/components/KeyDialog";
import { PlanDialog } from "@/components/PlanDialog";
import { Sidebar } from "@/components/Sidebar";
import { Toolbar } from "@/components/Toolbar";
import { EmptyState } from "@/components/EmptyState";
import { ToastProvider, useToast } from "@/components/Toast";
import { generateChildren, generatePlan, wakeServer } from "@/lib/api";
import { demoChildren } from "@/lib/demo";
import { CARD_WIDTH, ancestorsOf, branchInfo, descendantsOf, makeRoom, placeChildren, removeBranch, tidy } from "@/lib/graph";
import { outline, samplePlan, tickStep } from "@/lib/plan";
import { KEY, downloadGraph, downloadPlan, loadSaved, parseGraph, saveLocal } from "@/lib/storage";
import type { ActionKind, Graph, IdeaNodeData, NodeAction, RawNode } from "@/lib/types";
import { useHistory } from "@/lib/useHistory";
import { uid } from "@/lib/utils";

const nodeTypes = { idea: IdeaNode };

function makeSeed(): Graph {
  return {
    topic: "Designing tools that make people smarter",
    nodes: [
      {
        id: uid("root"),
        parentId: null,
        kind: "user",
        text: "What if AI didn't just answer — it helped me think in branches?",
        x: 480,
        y: 80,
      },
    ],
  };
}

const updateNode = (g: Graph, id: string, change: Partial<RawNode>): Graph => ({
  ...g,
  nodes: g.nodes.map((n) => (n.id === id ? { ...n, ...change } : n)),
});

const context = (nodes: RawNode[]) => nodes.map(({ kind, text }) => ({ kind, text }));

function InnerApp() {
  const toast = useToast();
  const flow = useReactFlow();
  const { value: graph, change, undo, redo, canUndo, canRedo } = useHistory<Graph>(
    () => loadSaved() ?? makeSeed()
  );
  const { nodes: raw, topic } = graph;
  const [loading, setLoading] = React.useState<ReadonlySet<string>>(new Set());
  const [selected, setSelected] = React.useState<ReadonlySet<string>>(new Set());
  const [saved, setSaved] = React.useState(true);
  const drafts = React.useRef(new Map<string, string>());
  // The visitor's key lives only here, in memory. Never save it.
  const [apiKey, setApiKey] = React.useState("");
  const [keyOpen, setKeyOpen] = React.useState(false);
  const [planOpen, setPlanOpen] = React.useState(false);
  const [planBusy, setPlanBusy] = React.useState(false);
  const [planProblem, setPlanProblem] = React.useState("");
  // The plan that "Make a new plan" just replaced, so it can be brought back.
  const [oldPlan, setOldPlan] = React.useState<Graph["plan"]>();
  // Goes up when a different map is opened, so a late plan can't land on it.
  const mapNumber = React.useRef(0);
  const planOpenNow = React.useRef(false);
  planOpenNow.current = planOpen;

  // The latest values, for work that finishes after a wait.
  const latest = React.useRef({ graph, loading });
  latest.current = { graph, loading };

  // Card heights as drawn on screen.
  const heights = React.useRef(new Map<string, number>());

  // Autosave shortly after each change, and when the page closes.
  // Only changes made in this tab are written, so an idle tab can't undo another's work.
  const stored = React.useRef(graph);
  React.useEffect(() => {
    if (graph === stored.current) return;
    const t = setTimeout(() => {
      const ok = saveLocal(graph);
      if (ok) stored.current = graph;
      setSaved(ok);
    }, 300);
    return () => clearTimeout(t);
  }, [graph]);
  React.useEffect(() => {
    if (!saved) toast.error("Your changes aren't being saved: this browser's storage is full or blocked. Download a copy.");
  }, [saved, toast]);
  React.useEffect(() => {
    const save = () => {
      const g = latest.current.graph;
      if (g !== stored.current && saveLocal(g)) stored.current = g;
    };
    // Another tab saved: show its version here. Undo brings this tab's back.
    const sync = (e: StorageEvent) => {
      if (e.key !== KEY || !e.newValue) return;
      const other = loadSaved();
      if (!other) return;
      stored.current = other;
      change(() => other, "other-tab");
    };
    window.addEventListener("pagehide", save);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener("pagehide", save);
      window.removeEventListener("storage", sync);
    };
  }, [change]);

  // A message's Undo button only fits until the next change, then it goes away.
  const newUndoMessage = React.useRef(false);
  React.useEffect(() => {
    if (newUndoMessage.current) newUndoMessage.current = false;
    else toast.dropAction();
  }, [graph, toast]);
  const offerUndo = React.useCallback(
    (text: string) => {
      newUndoMessage.current = true;
      toast.info(text, { label: "Undo", run: undo });
    },
    [toast, undo]
  );

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      if ((e.target as HTMLElement).closest?.("input, textarea, dialog")) return;
      const k = e.key.toLowerCase();
      if (k !== "z" && k !== "y") return;
      e.preventDefault();
      if (k === "y" || e.shiftKey) redo();
      else undo();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [undo, redo]);

  /** Bring cards into view, once the new ones have been drawn and measured. */
  const showCards = React.useCallback(
    (ids?: string[]) => {
      let tries = 0;
      const show = () => {
        const all = latest.current.graph.nodes;
        const { hidden } = branchInfo(all);
        const wanted = (ids ?? all.map((n) => n.id)).filter((id) => !hidden.has(id));
        const drawn = wanted.filter((id) => flow.getNode(id)?.width);
        if (drawn.length < wanted.length && tries++ < 60) {
          setTimeout(show, 50);
          return;
        }
        flow.fitView({ nodes: drawn.map((id) => ({ id })), padding: 0.2, maxZoom: 1, duration: 300 });
      };
      setTimeout(show, 50);
    },
    [flow]
  );

  const handleAction = React.useCallback(
    async (action: NodeAction, nodeId: string) => {
      const { graph: g, loading: busy } = latest.current;
      const node = g.nodes.find((n) => n.id === nodeId);
      if (!node || busy.has(nodeId)) return;

      const addCards = (cards: Omit<RawNode, "x" | "y" | "parentId">[]) => {
        change((cur) => {
          const added = placeChildren(cur.nodes, nodeId, cards, heights.current);
          if (added.length === 0) return cur;
          // Open a collapsed branch so the new cards can be seen.
          const opened = updateNode(cur, nodeId, {
            collapsed: undefined,
            ...(action === "critique" && { edited: undefined }),
          });
          return { ...opened, nodes: [...opened.nodes, ...added] };
        });
        showCards([nodeId, ...cards.map((c) => c.id)]);
      };

      if (action === "user-expand") {
        addCards([{ id: uid("user"), kind: "user", text: "" }]);
        return;
      }
      if (!node.text.trim()) {
        toast.error("Write something on the card first.");
        return;
      }

      const summarizing = action === "summarize-subtree";
      const aiAction: ActionKind = summarizing ? "summarize" : action;
      const branch = summarizing ? descendantsOf(g.nodes, nodeId).filter((n) => n.text.trim()) : [];
      if (summarizing && branch.length === 0) {
        toast.error("There's nothing written in this branch to summarize yet.");
        return;
      }

      const sample = !apiKey;
      setLoading((cur) => new Set(cur).add(nodeId));
      try {
        const children = sample
          ? demoChildren(aiAction, g.nodes.map((n) => n.text), branch)
          : await generateChildren(
              {
                action: aiAction,
                node_kind: node.kind,
                node_text: node.text,
                ancestors: context(ancestorsOf(g.nodes, nodeId).filter((n) => n.text.trim())),
                descendants: context(branch),
                root_topic: topic || undefined,
              },
              apiKey
            );
        if (!latest.current.graph.nodes.some((n) => n.id === nodeId)) {
          toast.info("The card was removed, so its new cards weren't added.");
        } else if (summarizing) {
          change((cur) => {
            const next = updateNode(cur, nodeId, {
              summary: children[0].text,
              summarySample: sample || undefined,
              collapsed: true,
            });
            return { ...next, nodes: makeRoom(next.nodes, nodeId, heights.current) };
          });
        } else {
          addCards(children.map((c) => ({ id: uid(c.kind), ...c, ...(sample && { sample: true }) })));
        }
      } catch (e) {
        toast.error(e instanceof Error ? e.message : "Something went wrong. Try again.");
      } finally {
        setLoading((cur) => {
          const next = new Set(cur);
          next.delete(nodeId);
          return next;
        });
      }
    },
    [topic, apiKey, change, toast, showCards]
  );

  const makePlan = async () => {
    const g = latest.current.graph;
    const cards = outline(g.nodes);
    setPlanProblem("");
    const unsaved = g.nodes.some((n) => {
      const draft = drafts.current.get(n.id)?.trim();
      return draft && draft !== n.text;
    });
    if (unsaved) {
      setPlanProblem("You're still editing a card. Close this and save the card first.");
      return;
    }
    if (cards.length === 0) {
      setPlanProblem("Write something on a card first.");
      return;
    }
    const map = mapNumber.current;
    setPlanBusy(true);
    // The message window sits behind the plan, so problems show inside it while it's open.
    const tell = (text: string) => (planOpenNow.current ? setPlanProblem(text) : toast.error(text));
    try {
      const steps = apiKey ? await generatePlan(g.topic, cards, apiKey) : samplePlan(g.nodes);
      const used = new Set(g.nodes.map((n) => n.id));
      if (map !== mapNumber.current || !latest.current.graph.nodes.some((n) => used.has(n.id))) {
        tell("You switched to a different map, so the plan wasn't added.");
        return;
      }
      setOldPlan(planOpenNow.current ? latest.current.graph.plan : undefined);
      change((cur) => ({ ...cur, plan: { steps, ...(!apiKey && { sample: true }) } }));
      if (!planOpenNow.current) toast.info("Your action plan is ready.");
    } catch (e) {
      tell(e instanceof Error ? e.message : "Something went wrong. Try again.");
    } finally {
      setPlanBusy(false);
    }
  };

  const handleToggleCollapse = React.useCallback(
    (id: string) =>
      change((cur) => ({
        ...cur,
        nodes: cur.nodes.map((n) => (n.id === id ? { ...n, collapsed: n.collapsed ? undefined : true } : n)),
      })),
    [change]
  );

  const handleEdit = React.useCallback(
    (id: string, text: string) =>
      change((cur) => {
        const n = cur.nodes.find((x) => x.id === id);
        if (!n || n.text === text) return cur;
        const next = updateNode(cur, id, { text, edited: n.kind !== "user" || undefined });
        return { ...next, nodes: makeRoom(next.nodes, id, heights.current) };
      }),
    [change]
  );

  const handleDelete = React.useCallback(
    (id: string) => {
      const count = descendantsOf(latest.current.graph.nodes, id).length + 1;
      change((cur) => ({ ...cur, nodes: removeBranch(cur.nodes, id) }));
      offerUndo(count === 1 ? "Card deleted." : `${count} cards deleted.`);
    },
    [change, offerUndo]
  );

  // Which cards are inside a collapsed branch, and how many are below each card
  const { hidden, counts } = React.useMemo(() => branchInfo(raw), [raw]);

  const nodes = React.useMemo<Node<IdeaNodeData>[]>(
    () =>
      raw
        .filter((n) => !hidden.has(n.id))
        .map((n) => ({
          id: n.id,
          type: "idea",
          position: { x: n.x, y: n.y },
          // Without a known size, React Flow hides the card until it measures it again.
          ...(heights.current.has(n.id) && { width: CARD_WIDTH, height: heights.current.get(n.id) }),
          selected: selected.has(n.id),
          data: {
            kind: n.kind,
            text: n.text,
            loading: loading.has(n.id),
            collapsed: n.collapsed,
            descendantCount: counts.get(n.id) ?? 0,
            summary: n.summary,
            summarySample: n.summarySample,
            edited: n.edited,
            sample: n.sample,
            drafts: drafts.current,
            onAction: handleAction,
            onEdit: handleEdit,
            onDelete: handleDelete,
            onToggleCollapse: handleToggleCollapse,
          },
        })),
    [raw, hidden, counts, loading, selected, handleAction, handleEdit, handleDelete, handleToggleCollapse]
  );

  const edges = React.useMemo<Edge[]>(
    () =>
      raw
        .filter((n) => n.parentId && !hidden.has(n.id))
        .map((n) => ({
          id: `${n.parentId}->${n.id}`,
          source: n.parentId!,
          target: n.id,
          type: "smoothstep",
          markerEnd: { type: MarkerType.ArrowClosed, color: "#475569" },
        })),
    [raw, hidden]
  );

  // One drag is one undo step, however many moves it takes.
  const drag = React.useRef("");
  const onNodesChange = React.useCallback(
    (changes: NodeChange[]) => {
      const moved = new Map<string, { x: number; y: number }>();
      const picked: [string, boolean][] = [];
      for (const c of changes) {
        if (c.type === "position" && c.position) moved.set(c.id, c.position);
        if (c.type === "dimensions" && c.dimensions) heights.current.set(c.id, c.dimensions.height);
        if (c.type === "select") picked.push([c.id, c.selected]);
      }
      if (moved.size > 0) {
        change(
          (cur) => ({ ...cur, nodes: cur.nodes.map((n) => ({ ...n, ...moved.get(n.id) })) }),
          // Arrow keys move cards too: a run of presses is one step.
          drag.current || `keys:${[...moved.keys()].join()}`
        );
      }
      if (picked.length > 0) {
        setSelected((cur) => {
          const next = new Set(cur);
          picked.forEach(([id, on]) => (on ? next.add(id) : next.delete(id)));
          return next;
        });
      }
    },
    [change]
  );

  const addRoot = React.useCallback(() => {
    const id = uid("root");
    change((cur) => {
      const right = cur.nodes.length ? Math.max(...cur.nodes.map((n) => n.x)) + CARD_WIDTH + 80 : 480;
      const roots = cur.nodes.filter((n) => !n.parentId);
      const y = roots.length ? Math.min(...roots.map((n) => n.y)) : 80;
      return { ...cur, nodes: [...cur.nodes, { id, parentId: null, kind: "user", text: "", x: right, y }] };
    });
    showCards([id]);
  }, [change, showCards]);

  const reset = React.useCallback(() => {
    mapNumber.current++;
    change(makeSeed);
    offerUndo("Started over.");
    showCards();
  }, [change, offerUndo, showCards]);

  const openFile = React.useCallback(
    async (file: File) => {
      const opened = await file.text().then(JSON.parse).then(parseGraph).catch(() => null);
      if (!opened) {
        toast.error("That file isn't an IdeaGraph file.");
        return;
      }
      mapNumber.current++;
      change(() => opened);
      offerUndo(`Opened ${file.name}.`);
      showCards();
    },
    [change, toast, offerUndo, showCards]
  );

  return (
    <div className="flex h-dvh w-full overflow-hidden">
      <Sidebar nodeCount={raw.length} saved={saved} />
      <div className="flex-1 flex flex-col min-w-0">
        <Toolbar
          topic={topic}
          live={!!apiKey}
          canUndo={canUndo}
          canRedo={canRedo}
          onTopicChange={(t) => change((cur) => ({ ...cur, topic: t }), "topic")}
          onAddRoot={addRoot}
          onReset={reset}
          onUndo={undo}
          onRedo={redo}
          onTidy={() => {
            change((cur) => ({ ...cur, nodes: tidy(cur.nodes, heights.current) }));
            showCards();
          }}
          onDownload={() => downloadGraph(graph)}
          onOpenFile={openFile}
          onPlan={() => {
            setPlanProblem("");
            setOldPlan(undefined);
            setPlanOpen(true);
          }}
          onKey={() => {
            wakeServer();
            setKeyOpen(true);
          }}
        />
        <div className="relative flex-1 min-h-0">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onNodeDragStart={() => (drag.current = uid("drag"))}
            onNodeDragStop={() => (drag.current = "")}
            onSelectionDragStart={() => (drag.current = uid("drag"))}
            onSelectionDragStop={() => (drag.current = "")}
            nodeTypes={nodeTypes}
            nodesConnectable={false}
            deleteKeyCode={null}
            fitView
            fitViewOptions={{ padding: 0.3, maxZoom: 1 }}
            minZoom={0.1}
            maxZoom={2}
            panOnScroll
            zoomOnPinch
          >
            <Background gap={24} size={1} color="#1f2632" />
            <Controls showInteractive={false} />
            <MiniMap
              className="hidden sm:block"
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
      {planOpen && (
        <PlanDialog
          topic={topic}
          plan={graph.plan}
          live={!!apiKey}
          busy={planBusy}
          problem={planProblem}
          onMake={makePlan}
          onBringBack={
            oldPlan &&
            (() => {
              change((cur) => ({ ...cur, plan: oldPlan }));
              setOldPlan(undefined);
            })
          }
          onTick={(i) => change((cur) => tickStep(cur, i))}
          onDownload={() => graph.plan && downloadPlan(topic, graph.plan)}
          onClose={() => setPlanOpen(false)}
        />
      )}
      {keyOpen && (
        <KeyDialog
          live={!!apiKey}
          onUse={(key) => {
            setApiKey(key);
            setKeyOpen(false);
          }}
          onDemo={() => {
            setApiKey("");
            setKeyOpen(false);
          }}
          onClose={() => setKeyOpen(false)}
        />
      )}
    </div>
  );
}

export default function App() {
  return (
    <ToastProvider>
      <ReactFlowProvider>
        <InnerApp />
      </ReactFlowProvider>
    </ToastProvider>
  );
}
