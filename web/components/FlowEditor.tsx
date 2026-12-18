"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { GuardedLink } from "@/components/AppShell";
import { ErrorBox, Notice, useEnvironmentTools, useNodeTypes, useSandboxUnavailable } from "@/components/common";
import { CANVAS_HEIGHT, FlowCanvas, PALETTE_MIME, type FlowCanvasProps } from "@/components/FlowCanvas";
import { RunStartDialog, useQuickRun } from "@/components/RunStartDialog";
import { SchemaForm } from "@/components/SchemaForm";
import { OffBlocks, StageBoard, StageSettings, useInferredStages } from "@/components/StageBoard";
import { ChainSkillsField, SingleSkillField, SkillPickerField, useSkills } from "@/components/SkillPicker";
import { StringListField } from "@/components/StringListField";
import { useApi } from "@/components/SessionProvider";
import { ApiError, errorText } from "@/lib/api";
import {
  addNode,
  aiNodesFed,
  attachSkill,
  convertToNewNodes,
  detachSkill,
  edgeKey,
  groupByCategory,
  indexIssues,
  LABEL_TRIGGER,
  LOOP_MAX,
  LOOP_MIN,
  portTypeTitle,
  removeEdge,
  removeNode,
  runnerChainOf,
  issueText,
  placesLikeRunner,
  upgradeOf,
  setLoopMax,
  setParams,
  specOf,
  typeKey,
  type ChainEditResult,
  type NodeTypeIndex,
} from "@/lib/graph";
import { statusLabel, toneOf } from "@/lib/format";
import { useLeaveGuard, useLoad } from "@/lib/hooks";
import { setLeaveGuard } from "@/lib/leaveGuard";
import { RUNNER_STATE_TEXT, runnerState, runnerSummary } from "@/lib/runners";
import { skillIdsFrom } from "@/lib/skills";
import { defaultsOf, parseFormSchema, stringListFrom, validateValues, valuesFrom } from "@/lib/schema";
import { blockRunStates, issuesByBlock, nodesOfBlock, type BlockId, type Stages } from "@/lib/stages";
import type { Flow, Graph, Issue, NodeTypeSpec, PortTypeInfo, RunDetail, ToolInfo, Validation } from "@/lib/types";

const PERMISSION_TITLES: Record<string, string> = {
  READ_REPO: "레포 읽기",
  WRITE_REPO: "레포 쓰기",
  GITHUB_WRITE: "GitHub 쓰기",
  MODEL: "AI 모델",
  MERGE: "병합",
};

/** 내보내기 주소(GET, 같은 출처 쿠키로 받는다). 저장한 버전을 내보낸다. */
export function exportHref(flowId: string): string {
  return `/api/flows/${encodeURIComponent(flowId)}/export`;
}

/** 새 흐름으로 저장할 때의 이름(100자 안). */
export function copyName(name: string): string {
  const suffix = " (이슈에서 고침)";
  return [...name].slice(0, 100 - suffix.length).join("") + suffix;
}

export function nameProblem(name: string): string | null {
  const trimmed = name.trim();
  if (trimmed.length === 0) return "이름을 넣으세요";
  if ([...trimmed].length > 100) return "이름은 100자까지입니다";
  return null;
}


type Banner = { tone: "bad" | "warn" | "ok" | "info"; text: string } | null;

/** 이슈 화면 안에 연 편집: 고친 그래프는 이번 실행에만 쓰고 흐름 원본은 저장하지 않는다.
 * 위는 캔버스와 오른쪽 노드 추가 메뉴뿐, 도구줄·승인·고른 노드·실행 정보는 캔버스 아래에 차례로 놓는다. */
export interface IssueRunTarget {
  repo: string;
  issue: number;
  /** 흐름 고르기(도구줄 맨 앞) */
  picker?: ReactNode;
  /** 흐름 대신 이 그래프로 연다(지난 실행의 그래프). "원래대로"도 이 그래프로 돌린다 */
  initialGraph?: Graph;
  /** 고치지 않은 동안 캔버스에 보일 지난 실행의 상태(노드 색·회차·되돌림 횟수) */
  overlay?: Pick<FlowCanvasProps, "statusByNode" | "iterationByNode" | "loops">;
  /** 지금 실행을 시작할 수 없는 이유(실행이 도는 중·승인 대기). 있으면 실행 단추를 막는다 */
  runBlocked?: string | null;
  /** 고른 노드(주면 부모가 들고 있다: 단계 표에서 고르기) */
  selectedNodeId?: string | null;
  onSelectNode?: (nodeId: string | null) => void;
  /** 도구줄 바로 아래(승인 상자) */
  afterToolbar?: ReactNode;
  /** 고른 노드 칸 오른쪽: 그 노드의 이번 실행 결과 */
  nodeResult?: (nodeId: string) => ReactNode;
  /** 맨 아래(이번 실행 요약·단계 표·로그) */
  footer?: ReactNode;
  /** 실행을 시작했다(이슈 화면이 그 실행을 보인다) */
  onStarted: (run: RunDetail) => void;
}

/** 두 그래프가 같은지(이슈 화면에서 흐름 원본과 달라 이번 실행에 그래프를 보낼지). */
export function sameGraph(a: Graph, b: Graph): boolean {
  return a === b || JSON.stringify(a) === JSON.stringify(b);
}

/** 이슈 화면의 흐름 실행 편집: 고른 흐름을 그 화면 안의 캔버스로 열어 노드를 더하고 고친 뒤 이번 실행에만 반영해 실행한다. */
export function IssueFlowEditor({ flowId, target }: { flowId: string; target: IssueRunTarget }) {
  const api = useApi();
  const nodeTypes = useNodeTypes();
  const flow = useLoad<Flow>(`flow:${flowId}`, () => api.get<Flow>(`/api/flows/${encodeURIComponent(flowId)}`));
  if (flow.error || nodeTypes.error) {
    return (
      <ErrorBox error={flow.error ?? nodeTypes.error} onRetry={flow.reload} />
    );
  }
  if (!flow.data || !nodeTypes.data) return <p className="muted">불러오는 중…</p>;
  return (
    <EditorBody
      key={flow.data.id}
      initial={flow.data}
      nodeTypes={nodeTypes.data.response.nodeTypes}
      portTypes={nodeTypes.data.response.portTypes}
      index={nodeTypes.data.index}
      onReloaded={(f) => flow.setData(() => f)}
      target={target}
    />
  );
}

export function FlowEditor({ flowId }: { flowId: string }) {
  const api = useApi();
  const nodeTypes = useNodeTypes();
  const flow = useLoad<Flow>(`flow:${flowId}`, () => api.get<Flow>(`/api/flows/${encodeURIComponent(flowId)}`));

  if (flow.error || nodeTypes.error) {
    const notFound = flow.error instanceof ApiError && flow.error.code === "FLOW_NOT_FOUND";
    return (
      <main>
        {notFound ? <Notice tone="warn">흐름이 없습니다(지워졌을 수 있습니다).</Notice> : <ErrorBox error={flow.error ?? nodeTypes.error} onRetry={flow.reload} />}
        <GuardedLink href="/flows/">흐름 목록으로</GuardedLink>
      </main>
    );
  }
  if (!flow.data || !nodeTypes.data) return <p className="muted">불러오는 중…</p>;
  return (
    <EditorBody
      key={`${flow.data.id}:${flow.data.version}:${flow.data.updatedAt ?? ""}`}
      initial={flow.data}
      nodeTypes={nodeTypes.data.response.nodeTypes}
      portTypes={nodeTypes.data.response.portTypes}
      index={nodeTypes.data.index}
      onReloaded={(f) => flow.setData(() => f)}
    />
  );
}

function EditorBody({
  initial,
  nodeTypes,
  portTypes,
  index,
  onReloaded,
  target = null,
}: {
  initial: Flow;
  nodeTypes: NodeTypeSpec[];
  portTypes: PortTypeInfo[];
  index: NodeTypeIndex;
  onReloaded: (flow: Flow) => void;
  target?: IssueRunTarget | null;
}) {
  const api = useApi();
  const router = useRouter();
  const [saved, setSaved] = useState<Flow>(initial);
  const [name, setName] = useState(initial.name);
  const [graph, setGraph] = useState<Graph>(target?.initialGraph ?? initial.graph);
  const [dirty, setDirty] = useState(false);
  const [validation, setValidation] = useState<Validation>(initial.validation);
  const [localSelected, setLocalSelected] = useState<string | null>(null);
  const selected = target?.onSelectNode ? (target.selectedNodeId ?? null) : localSelected;
  const setSelectedNode = target?.onSelectNode ?? setLocalSelected;
  const [selectedEdge, setSelectedEdgeKey] = useState<string | null>(null);
  const [banner, setBanner] = useState<Banner>(null);
  const [toggling, setToggling] = useState(false);
  const [conflict, setConflict] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [showRun, setShowRun] = useState(false);
  const [fitKey, setFitKey] = useState(0);
  const [copying, setCopying] = useState(false);
  const [copied, setCopied] = useState<Flow | null>(null);
  const validateSeq = useRef(0);
  // 단계 블록: 단계 설정이 있으면 간단히 보기로 연다. 자세히 보기에서 그래프를 고치면 단계 설정을 버린다
  // 이슈 화면에서 실행 그래프로 열었으면 서버에 그 그래프를 블록으로 나타낼 수 있는지 묻는다(노드 역할로 상태를 블록에 모은다)
  const fromRunGraph = target?.initialGraph ?? null;
  const inferred = useInferredStages(fromRunGraph);
  const [stages, setStages] = useState<Stages | null>(fromRunGraph ? null : (initial.stages ?? null));
  const [view, setView] = useState<"simple" | "detail">(initial.stages || fromRunGraph ? "simple" : "detail");
  const [selectedBlock, setSelectedBlock] = useState<BlockId | null>(null);
  // 서버 답이 오면 한 번만 단계 설정을 채운다(렌더 중 상태 맞추기)
  const [appliedInfer, setAppliedInfer] = useState(false);
  if (fromRunGraph && inferred !== undefined && !appliedInfer) {
    setAppliedInfer(true);
    if (inferred) setStages(inferred.stages);
  }
  const roles = inferred?.roles ?? {};
  // 실행 그래프를 아직 묻는 중이면 블록을 그리지 않는다(잠깐 노드 그래프가 보이지 않게)
  const inferring = fromRunGraph !== null && inferred === undefined;
  const simple = view === "simple" && stages !== null;

  useLeaveGuard(dirty);
  const sandboxUnavailable = useSandboxUnavailable(graph.nodes.some((n) => specOf(index, n)?.sandboxed === true));
  const tools = useEnvironmentTools(graph.nodes.some((n) => specOf(index, n)?.source === true));
  const skillList = useSkills(null, graph.nodes.some((n) => specOf(index, n)?.skillRelay === true));
  const upgradable = graph.nodes.filter((n) => upgradeOf(index, n) !== undefined).length;
  const labelTrigger = saved.trigger === LABEL_TRIGGER;

  // 노드와 연결 중 하나만 골라 오른쪽에 속성을 보인다
  const setSelected = (nodeId: string | null) => {
    setSelectedNode(nodeId);
    if (nodeId !== null) setSelectedEdgeKey(null);
  };
  const setSelectedEdge = (key: string | null) => {
    setSelectedEdgeKey(key);
    if (key !== null) setSelectedNode(null);
  };

  const changeGraph = (update: (g: Graph) => Graph) => {
    setGraph((g) => update(g));
    setDirty(true);
    if (stages !== null) {
      setStages(null);
      setBanner({
        tone: "info",
        text: "노드 그래프를 고쳤습니다. 이 흐름은 간단히 보기로 돌아갈 수 없게 될 수 있습니다(저장한 뒤 다시 열면 블록으로 나타낼 수 있는지 봅니다).",
      });
    }
  };

  // 단계 설정을 고치면 잠시 뒤 서버가 그래프를 만들고 검증한다(POST /api/flows/compile)
  const compileSeq = useRef(0);
  const changeStages = (next: Stages) => {
    setStages(next);
    setDirty(true);
    const seq = ++compileSeq.current;
    window.setTimeout(() => {
      if (seq !== compileSeq.current) return;
      api.post<{ graph: Graph; validation: Validation }>("/api/flows/compile", { stages: next }).then(
        (result) => {
          if (seq !== compileSeq.current) return;
          validateSeq.current += 1;
          setGraph(result.graph);
          setValidation(result.validation);
        },
        (err) => {
          if (seq === compileSeq.current) setBanner({ tone: "bad", text: errorText(err) });
        },
      );
    }, 300);
  };

  // 편집하면 잠시 뒤 서버 검증(POST /api/flows/validate)으로 문제 목록을 새로 고친다
  // 지난 실행의 그래프로 열었으면 고치기 전에도 한 번 검증한다
  const unchecked = !dirty && graph !== saved.graph && target?.initialGraph === graph;
  useEffect(() => {
    if ((!dirty && !unchecked) || simple) return;
    const seq = ++validateSeq.current;
    const timer = window.setTimeout(() => {
      api.post<Validation>("/api/flows/validate", { graph }).then(
        (result) => {
          if (seq === validateSeq.current) setValidation(result);
        },
        () => {
          // 모양 오류는 저장 때 보인다
        },
      );
    }, 600);
    return () => window.clearTimeout(timer);
  }, [api, graph, dirty, unchecked, simple]);

  const issues = useMemo(() => indexIssues(validation.issues), [validation]);
  const nameError = nameProblem(name);

  const save = async (version: number = saved.version) => {
    if (nameError) {
      setBanner({ tone: "bad", text: nameError });
      return;
    }
    setSaving(true);
    setBanner(null);
    try {
      const body = stages !== null ? { name: name.trim(), stages, version } : { name: name.trim(), graph, version };
      compileSeq.current += 1;
      const result = await api.put<Flow>(`/api/flows/${encodeURIComponent(saved.id)}`, body);
      setSaved(result);
      if (!target) setStages(result.stages ?? null);
      setName(result.name);
      setGraph(result.graph);
      setValidation(result.validation);
      setDirty(false);
      setConflict(null);
      validateSeq.current += 1;
      setBanner(
        result.validation.valid
          ? { tone: "ok", text: `저장했습니다(버전 ${result.version}).` }
          : { tone: "warn", text: `저장했습니다(버전 ${result.version}). 검증 문제가 있어 실행할 수 없습니다.` },
      );
    } catch (err) {
      if (err instanceof ApiError && err.code === "VERSION_CONFLICT") {
        setConflict(err.currentVersion ?? saved.version + 1);
      } else if (err instanceof ApiError && err.code === "INVALID_REQUEST") {
        setBanner({ tone: "bad", text: `${err.message}${err.fields.length ? `: ${err.fields.join(", ")}` : ""}` });
      } else {
        setBanner({ tone: "bad", text: errorText(err) });
      }
    } finally {
      setSaving(false);
    }
  };

  const reload = async () => {
    try {
      const fresh = await api.get<Flow>(`/api/flows/${encodeURIComponent(saved.id)}`);
      setDirty(false);
      setLeaveGuard(null);
      onReloaded(fresh);
    } catch (err) {
      setBanner({ tone: "bad", text: errorText(err) });
    }
  };

  const toggleActive = async () => {
    const turnOn = saved.active !== true;
    if (turnOn && !window.confirm("켜면 몇 분마다 레포의 라벨을 읽고, 쓰기 권한자가 라벨을 단 이슈마다 이 흐름을 실행합니다. 켤까요?")) return;
    setToggling(true);
    setBanner(null);
    try {
      const result = await api.post<Flow>(`/api/flows/${encodeURIComponent(saved.id)}/${turnOn ? "activate" : "deactivate"}`);
      setSaved(result);
      setBanner(
        turnOn
          ? { tone: "ok", text: "켰습니다. 라벨이 붙은 이슈를 주기적으로 확인합니다(환경 점검에서 상태를 봅니다)." }
          : { tone: "info", text: "껐습니다. 라벨을 더 확인하지 않습니다." },
      );
    } catch (err) {
      setBanner({ tone: "bad", text: errorText(err) });
    } finally {
      setToggling(false);
    }
  };

  const remove = async () => {
    if (!window.confirm("이 흐름을 지울까요? 이미 만든 실행 기록은 남습니다.")) return;
    try {
      await api.delete(`/api/flows/${encodeURIComponent(saved.id)}`);
      setDirty(false);
      setLeaveGuard(null);
      router.push("/flows/");
    } catch (err) {
      setBanner({ tone: "bad", text: errorText(err) });
    }
  };

  const dropType = (key: string, position: { x: number; y: number }) => {
    const spec = index.get(key);
    if (!spec) return;
    const result = addNode(graph, index, spec, position);
    if (!result.ok) {
      setBanner({ tone: "warn", text: result.reason });
      return;
    }
    setGraph(result.graph);
    setDirty(true);
    setSelected(result.nodeId);
  };

  const addByClick = (spec: NodeTypeSpec) => {
    if (placesLikeRunner(spec)) {
      // 실행기·스킬 노드는 AI 작업 노드 앞(위)에 놓이도록 흐름 아래 왼쪽에
      const minX = graph.nodes.reduce((m, n) => Math.min(m, n.position.x), Infinity);
      const maxY = graph.nodes.reduce((m, n) => Math.max(m, n.position.y), -200);
      dropType(typeKey(spec.type, spec.typeVersion), { x: Number.isFinite(minX) ? minX : 0, y: maxY + 200 });
      return;
    }
    const maxX = graph.nodes.reduce((m, n) => Math.max(m, n.position.x), -260);
    dropType(typeKey(spec.type, spec.typeVersion), { x: maxX + 260, y: 0 });
  };

  const convertRunners = () => {
    const result = convertToNewNodes(graph, index);
    if (!result.ok) {
      setBanner({ tone: "warn", text: result.reason });
      return;
    }
    changeGraph(() => result.graph);
    setSelected(null);
    setFitKey((k) => k + 1);
    setBanner({
      tone: "ok",
      text:
        `AI 작업 노드 ${result.converted}개를 새 버전으로 바꾸고 실행기 노드 ${result.added}개` +
        (result.skillNodes > 0 ? `·스킬 노드 ${result.skillNodes}개` : "") +
        "를 이었습니다. 확인하고 저장하세요.",
    });
  };

  const selectedNode = graph.nodes.find((n) => n.id === selected) ?? null;

  // 이슈 화면 편집: 고친 그래프를 새 흐름으로 남긴다(원본은 그대로)
  const saveAsNew = async () => {
    setCopying(true);
    setBanner(null);
    try {
      const created = await api.post<Flow>("/api/flows", stages !== null ? { name: copyName(saved.name), stages } : { name: copyName(saved.name), graph });
      setCopied(created);
    } catch (err) {
      setBanner({ tone: "bad", text: errorText(err) });
    } finally {
      setCopying(false);
    }
  };

  const startRun = (run: RunDetail) => {
    setDirty(false);
    setLeaveGuard(null);
    if (target) target.onStarted(run);
    else router.push(`/runs/detail/?id=${encodeURIComponent(run.id)}`);
  };
  const quick = useQuickRun(startRun);

  // 고친 것을 버리고 흐름 원본으로 돌린다
  const resetCopy = () => {
    setGraph(target?.initialGraph ?? saved.graph);
    if (!target?.initialGraph) setValidation(saved.validation);
    compileSeq.current += 1;
    setStages(fromRunGraph ? (inferred?.stages ?? null) : (saved.stages ?? null));
    setDirty(false);
    setSelected(null);
    setSelectedEdge(null);
    setFitKey((k) => k + 1);
  };

  // 이슈 화면: 고치지 않은 동안 지난 실행의 상태를 노드 색으로
  const overlay = target && !dirty ? target.overlay : undefined;
  const canvas = (
        <FlowCanvas
          graph={graph}
          index={index}
          portTypes={portTypes}
          editable
          height={CANVAS_HEIGHT}
          selectedNodeId={selected}
          onSelectNode={setSelected}
          selectedEdge={selectedEdge}
          onSelectEdge={setSelectedEdge}
          sandboxUnavailable={sandboxUnavailable}
          tools={tools}
          skills={skillList.data?.skills}
          fitKey={fitKey}
          issues={issues}
          onGraphChange={changeGraph}
          onReject={(reason) => setBanner({ tone: "warn", text: reason })}
          onDropType={dropType}
          statusByNode={overlay?.statusByNode}
          iterationByNode={overlay?.iterationByNode}
          loops={overlay?.loops}
        />
  );
  const propsView = selectedNode ? (
            <NodeProperties
              key={selectedNode.id}
              nodeId={selectedNode.id}
              graph={graph}
              index={index}
              portTypes={portTypes}
              tools={tools}
              issues={issues.byNode.get(selectedNode.id) ?? []}
              onChange={changeGraph}
              onRemove={() => {
                changeGraph((g) => removeNode(g, selectedNode.id));
                setSelected(null);
              }}
            />
          ) : selectedEdge && graph.edges.some((e) => edgeKey(e) === selectedEdge) ? (
            <EdgeProperties
              key={selectedEdge}
              edgeId={selectedEdge}
              graph={graph}
              index={index}
              issues={graph.edges.flatMap((e, i) => (edgeKey(e) === selectedEdge ? (issues.byEdge.get(i) ?? []) : []))}
              onChange={changeGraph}
              onRemove={() => {
                changeGraph((g) => removeEdge(g, selectedEdge));
                setSelectedEdge(null);
              }}
            />) : null;

  const viewSwitch = (
  <div className="segmented" role="group" aria-label="보기">
    <button
      type="button"
      className={`btn btn-small${simple ? " active" : ""}`}
      aria-pressed={simple}
      data-testid="view-simple"
      disabled={stages === null || inferring}
      title={stages === null ? "이 흐름은 단계 블록으로 나타낼 수 없습니다(노드 그래프를 직접 고친 흐름)" : "설계·구현·테스트·PR·병합 블록으로 봅니다"}
      onClick={() => {
        setView("simple");
        setSelected(null);
        setSelectedEdge(null);
      }}
    >
      간단히
    </button>
    <button
      type="button"
      className={`btn btn-small${simple ? "" : " active"}`}
      aria-pressed={!simple}
      data-testid="view-detail"
      title="노드 그래프로 봅니다"
      onClick={() => {
        setView("detail");
        setSelectedBlock(null);
        setFitKey((k) => k + 1);
      }}
    >
      자세히
    </button>
  </div>
  );

  const toolbar = target ? (
    <div className="editor-toolbar" data-testid="issue-run-toolbar">
      {target.picker ?? <strong className="flow-name-text">{saved.name}</strong>}
      {dirty && (
        <span className="badge tone-warn" data-testid="run-copy-edited">
          고친 곳 있음
        </span>
      )}
      <span className="spacer" />
      {viewSwitch}
      <button type="button" className="btn" onClick={resetCopy} disabled={!dirty} title="고친 것을 버리고 흐름 원본으로 돌립니다">
        원래대로
      </button>
      <button type="button" className="btn" onClick={() => void saveAsNew()} disabled={copying || !dirty} title="고친 흐름을 새 흐름으로 저장합니다(원본은 그대로)">
        {copying ? "저장하는 중…" : "새 흐름으로 저장"}
      </button>
      <button
        type="button"
        className="btn btn-primary"
        data-testid="issue-run-start"
        onClick={() =>
          void quick.start({
            flowId: saved.id,
            flowName: saved.name,
            graph,
            index,
            initialValues: { repo: target.repo, issue: target.issue },
            sendGraph: !sameGraph(graph, saved.graph),
          })
        }
        disabled={!validation.valid || quick.busy || Boolean(target.runBlocked)}
        title={target.runBlocked ?? (!validation.valid ? "검증 문제를 고치세요" : `${target.repo} #${target.issue}로 바로 실행합니다`)}
      >
        {quick.busy ? "시작하는 중…" : "▶ 이대로 실행"}
      </button>
    </div>
  ) : null;

  const Wrapper = target ? "section" : "main";
  return (
    <Wrapper className={target ? "editor issue-run-editor" : "editor"} data-testid={target ? "issue-run-editor" : undefined}>
      {target && simple && stages && (
        <div className="editor-grid issue-editor-grid">
          <StageBoard
            stages={stages}
            index={index}
            selected={selectedBlock}
            onSelect={setSelectedBlock}
            issues={issuesByBlock(validation.issues)}
            runState={overlay ? blockRunStates(overlay.statusByNode ?? {}, overlay.iterationByNode ?? {}, roles) : undefined}
          />
          <aside className="side-panel" data-testid="issue-side-panel">
            <OffBlocks stages={stages} onChange={changeStages} onSelect={setSelectedBlock} />
          </aside>
        </div>
      )}
      {target && !simple && inferring && <p className="muted">불러오는 중…</p>}
      {target && !simple && !inferring && (
        <div className="editor-grid issue-editor-grid">
          {canvas}
          <aside className="side-panel" data-testid="issue-side-panel">
            <Palette nodeTypes={nodeTypes} onAdd={addByClick} menu />
          </aside>
        </div>
      )}
      {toolbar ?? (
      <div className="editor-toolbar">
        <GuardedLink href="/flows/" className="btn btn-small">
          ← 목록
        </GuardedLink>
        <label className="sr-only" htmlFor="flow-name">
          흐름 이름
        </label>
        <input
          id="flow-name"
          className="flow-name-input"
          value={name}
          maxLength={200}
          aria-invalid={nameError ? true : undefined}
          onChange={(e) => {
            setName(e.target.value);
            setDirty(true);
          }}
        />
        <span className="muted small">버전 {saved.version}</span>
        {dirty && <span className="badge tone-warn">저장 안 됨</span>}
        <span className="spacer" />
        {viewSwitch}
        <button type="button" className="btn btn-primary" onClick={() => void save()} disabled={saving || !dirty}>
          {saving ? "저장하는 중…" : "저장"}
        </button>
        {labelTrigger ? (
          <>
            {saved.active ? <span className="badge tone-ok">켜짐</span> : <span className="badge tone-muted">꺼짐</span>}
            <button
              type="button"
              className="btn"
              data-testid="toggle-active"
              onClick={() => void toggleActive()}
              disabled={toggling || dirty || (saved.active !== true && !saved.validation.valid)}
              title={dirty ? "먼저 저장하세요" : saved.active !== true && !saved.validation.valid ? "검증 문제를 고치고 저장하세요" : undefined}
            >
              {saved.active ? "끄기" : "켜기"}
            </button>
          </>
        ) : (
          <button
            type="button"
            className="btn"
            onClick={() => setShowRun(true)}
            disabled={dirty || !saved.validation.valid}
            title={dirty ? "먼저 저장하세요" : !saved.validation.valid ? "검증 문제를 고치고 저장하세요" : undefined}
          >
            실행
          </button>
        )}
        <a className="btn" href={exportHref(saved.id)} download title={dirty ? "저장한 버전을 내보냅니다(저장 안 된 변경은 빠집니다)" : "JSON 파일로 내보냅니다"}>
          내보내기
        </a>
        <button
          type="button"
          className="btn btn-danger"
          onClick={() => void remove()}
          disabled={saved.active === true}
          title={saved.active === true ? "켜져 있는 흐름은 지울 수 없습니다. 먼저 끄세요" : undefined}
        >
          지우기
        </button>
      </div>
      )}
      {target && (
        <p className="muted small">
          노드를 더하고 고친 내용은 <strong>이번 실행에만</strong> 쓰고, 흐름 원본은 바뀌지 않습니다. 남기려면 <strong>새 흐름으로 저장</strong>하세요.
        </p>
      )}
      {target && quick.view}
      {copied && (
        <Notice tone="ok">
          <span data-testid="run-copy-saved">
            새 흐름 <GuardedLink href={`/flows/edit/?id=${encodeURIComponent(copied.id)}`}>{copied.name}</GuardedLink>으로 저장했습니다.
          </span>
        </Notice>
      )}
      {!target && saved.imported && (
        <Notice tone="warn">
          가져온 흐름입니다. 추가 지시·스킬은 모델 지시문이 되니 노드마다 읽어 보고 저장하세요. 저장하면 이 표시가 사라집니다.
        </Notice>
      )}
      {upgradable > 0 && (
        <div className="alert alert-info" data-testid="runner-upgrade">
          <span>
            옛 AI 작업 노드 {upgradable}개가 속성에서 실행기·모델이나 스킬을 고릅니다. 그대로도 돌지만, 새 노드 모양으로 바꾸면 실행기와 스킬을
            노드로 이어 바꿀 수 있습니다.
          </span>
          <button type="button" className="btn btn-small" onClick={convertRunners}>
            새 노드 모양으로 바꾸기
          </button>
        </div>
      )}
      {labelTrigger && !saved.active && (
        <p className="muted small">라벨 트리거 흐름은 사람이 실행하지 않습니다. 저장한 뒤 켜 두면 라벨이 붙을 때 실행됩니다.</p>
      )}

      {conflict !== null && (
        <div className="alert alert-warn" role="alert">
          <span>다른 곳에서 먼저 고쳤습니다(지금 버전 {conflict}). 다시 불러오면 내 변경은 사라집니다.</span>
          <button type="button" className="btn btn-small" onClick={() => void reload()}>
            다시 불러오기
          </button>
          <button type="button" className="btn btn-small btn-danger" onClick={() => void save(conflict)}>
            내 변경으로 덮어쓰기
          </button>
        </div>
      )}
      {banner && <Notice tone={banner.tone}>{banner.text}</Notice>}

      {!target && simple && stages && (
        <>
          <div className="editor-grid stage-grid">
            <StageBoard stages={stages} index={index} selected={selectedBlock} onSelect={setSelectedBlock} issues={issuesByBlock(validation.issues)} />
            <aside className="side-panel">
              <OffBlocks stages={stages} onChange={changeStages} onSelect={setSelectedBlock} />
              {validation.valid ? (
                <p className="ok-text small" data-testid="stage-valid">
                  검증 통과
                </p>
              ) : (
                <p className="warn-text small">검증 문제 {validation.issues.length}개(빨간 블록)</p>
              )}
            </aside>
          </div>
          {selectedBlock && (
            <StageSettings
              key={selectedBlock}
              block={selectedBlock}
              stages={stages}
              index={index}
              issues={issuesByBlock(validation.issues).get(selectedBlock) ?? []}
              onChange={changeStages}
              onClose={() => setSelectedBlock(null)}
            />
          )}
        </>
      )}
      {!target && !simple && (
        <div className="editor-grid">
          <Palette nodeTypes={nodeTypes} onAdd={addByClick} />
          {canvas}
          <aside className="side-panel">
            {propsView ?? (
              <p className="muted">
                노드를 누르면 속성이 보입니다. 왼쪽에서 노드를 끌어 놓고, 출력 포트(오른쪽 점)에서 입력 포트(왼쪽 점)로 이으세요. 리뷰·검사의 지적을 앞 노드의
                되돌림(↺) 입력으로 이으면 되돌림 연결(점선)이 됩니다.
              </p>
            )}
            <ValidationList validation={validation} onSelect={setSelected} runCopy={false} />
          </aside>
        </div>
      )}
      {target && (
        <>
          {!validation.valid && <ValidationList validation={validation} onSelect={setSelected} runCopy />}
          {target.afterToolbar}
          {simple && stages && selectedBlock && (
            <section className="issue-node-panel" data-testid="issue-block-panel">
              <div className="issue-node-props">
                <StageSettings
                  key={selectedBlock}
                  block={selectedBlock}
                  stages={stages}
                  index={index}
                  issues={issuesByBlock(validation.issues).get(selectedBlock) ?? []}
                  onChange={changeStages}
                  onClose={() => setSelectedBlock(null)}
                />
              </div>
              {target.nodeResult && overlay?.statusByNode && (
                <div className="issue-node-result" data-testid="issue-block-result">
                  <h3>이번 실행 결과</h3>
                  {nodesOfBlock(
                    graph.nodes.map((n) => n.id),
                    roles,
                    selectedBlock,
                  )
                    .filter((id) => overlay.statusByNode?.[id] !== undefined)
                    .map((id) => {
                      const node = graph.nodes.find((n) => n.id === id);
                      const status = overlay.statusByNode?.[id];
                      return (
                        <details key={id} className="block-step" open={status === "FAILED" || status === "WAITING_HUMAN"}>
                          <summary>
                            {(node && specOf(index, node)?.title) ?? id}{" "}
                            {status && <span className={`badge tone-${toneOf(status)}`}>{statusLabel(status)}</span>}
                          </summary>
                          {target.nodeResult?.(id)}
                        </details>
                      );
                    })}
                  {nodesOfBlock(graph.nodes.map((n) => n.id), roles, selectedBlock).every((id) => overlay.statusByNode?.[id] === undefined) && (
                    <p className="muted small">이 블록은 아직 돌지 않았습니다.</p>
                  )}
                </div>
              )}
            </section>
          )}
          {!simple && propsView && (
            <section className="issue-node-panel" data-testid="issue-node-panel">
              <div className="issue-node-props">
                {propsView}
                <button
                  type="button"
                  className="link-button small"
                  data-testid="issue-node-close"
                  onClick={() => {
                    setSelected(null);
                    setSelectedEdge(null);
                  }}
                >
                  닫기
                </button>
              </div>
              {selectedNode && target.nodeResult && (
                <div className="issue-node-result" data-testid="issue-node-result">
                  <h3>이번 실행 결과</h3>
                  {target.nodeResult(selectedNode.id)}
                </div>
              )}
            </section>
          )}
          {target.footer}
        </>
      )}

      {showRun && (
        <RunStartDialog flowId={saved.id} flowName={saved.name} graph={saved.graph} index={index} onClose={() => setShowRun(false)} onStarted={startRun} />
      )}
    </Wrapper>
  );
}

/** 노드 팔레트. `menu`면 이슈 화면 캔버스 오른쪽 칸의 노드 추가 메뉴(분류마다 접는다). */
function Palette({ nodeTypes, onAdd, menu = false }: { nodeTypes: NodeTypeSpec[]; onAdd: (spec: NodeTypeSpec) => void; menu?: boolean }) {
  // 옛 버전 노드는 지난 흐름·실행을 그리려고 남긴 것: 새로 더하지 않게 팔레트에서 뺀다
  const groups = groupByCategory(nodeTypes.filter((spec) => spec.deprecated !== true));
  const Wrapper = menu ? "div" : "aside";
  const Group = menu ? "details" : "section";
  return (
    <Wrapper className={menu ? "palette palette-menu" : "palette"} aria-label={menu ? "노드 추가" : "노드 팔레트"} data-testid="palette">
      {menu && <h3>노드 추가</h3>}
      {groups.map((group) => (
        <Group key={group.category} {...(menu ? { open: true } : {})}>
          {menu ? <summary>{group.title}</summary> : <h3>{group.title}</h3>}
          {group.types.map((spec) => (
            <button
              key={typeKey(spec.type, spec.typeVersion)}
              type="button"
              className={`palette-item cat-${spec.category.replace(/[^a-z0-9-]/g, "")}`}
              draggable
              title={spec.description}
              data-type={spec.type}
              onDragStart={(e) => {
                e.dataTransfer.setData(PALETTE_MIME, typeKey(spec.type, spec.typeVersion));
                e.dataTransfer.effectAllowed = "copy";
              }}
              onClick={() => onAdd(spec)}
            >
              <span className="palette-title">{spec.title}</span>
              <span className="palette-desc">{spec.description}</span>
            </button>
          ))}
        </Group>
      ))}
      <p className="muted small">
        {menu ? "캔버스로 끌어 놓거나 눌러서 더합니다. 노드를 누르면 속성이 보입니다." : "끌어 놓거나 눌러서 더합니다."}
      </p>
    </Wrapper>
  );
}

function NodeProperties({
  nodeId,
  graph,
  index,
  portTypes,
  tools,
  issues,
  onChange,
  onRemove,
}: {
  nodeId: string;
  graph: Graph;
  index: NodeTypeIndex;
  portTypes: PortTypeInfo[];
  tools: ToolInfo[] | undefined;
  issues: Issue[];
  onChange: (update: (g: Graph) => Graph) => void;
  onRemove: () => void;
}) {
  const node = graph.nodes.find((n) => n.id === nodeId);
  if (!node) return null;
  const spec = specOf(index, node);
  const parsed = spec ? parseFormSchema(spec.paramsSchema) : null;
  const values = parsed ? { ...defaultsOf(parsed.schema), ...valuesFrom(parsed.schema, node.params) } : {};
  const errors: Record<string, string> = parsed ? validateValues(parsed.schema, values) : {};
  for (const issue of issues) {
    if (issue.code === "INVALID_PARAMS" && issue.field && !errors[issue.field]) errors[issue.field] = issue.message;
  }
  // 스킬 칸(목록 값)은 SchemaForm이 다루지 않으니 따로 들고 있다가 함께 저장한다
  // 글 목록 칸도 마찬가지(SchemaForm 밖에서 그린다)
  const skillValues: Record<string, string[]> = {};
  for (const field of parsed?.skillFields ?? []) skillValues[field.name] = skillIdsFrom(node.params[field.name]);
  for (const field of parsed?.listFields ?? []) skillValues[field.name] = stringListFrom(node.params[field.name]);
  // 실행기 노드: 고른 실행기가 이 컴퓨터에 준비됐는지(고를 수는 있되 경고, 설계 P3 3.1)
  // 스킬을 줄에서 받는 AI 작업 노드: 줄의 스킬을 보이고 여기서 붙이고 뺀다
  const chain = runnerChainOf(graph, index, node.id);
  const applyChain = (preview: ChainEditResult, edit: (g: Graph) => ChainEditResult): string | null => {
    if (!preview.ok) return preview.reason;
    onChange((g) => {
      const result = edit(g);
      return result.ok ? result.graph : g;
    });
    return null;
  };
  const runner = spec ? runnerSummary(spec, { ...node, params: { ...node.params, ...values } }) : null;
  const state = runner ? runnerState(tools, runner.runner) : null;

  return (
    <section className="node-props" data-testid="node-properties">
      <h2>{spec?.title ?? node.type}</h2>
      <p className="muted small">
        id <code>{node.id}</code> · {node.type} v{node.typeVersion}
      </p>
      {spec && <p className="small">{spec.description}</p>}
      {spec && spec.permissions.length > 0 && (
        <p className="small">
          권한:{" "}
          {spec.permissions.map((p) => (
            <span key={p} className="badge tone-neutral">
              {PERMISSION_TITLES[p] ?? p}
            </span>
          ))}
          {spec.executesCommands && <span className="badge tone-warn">명령 실행(샌드박스)</span>}
        </p>
      )}
      {spec && (
        <dl className="ports small">
          <dt>입력</dt>
          <dd>{spec.inputs.length ? spec.inputs.map((p) => `${p.title}(${portTypeTitle(portTypes, p.type)})`).join(", ") : "없음"}</dd>
          <dt>출력</dt>
          <dd>{spec.outputs.length ? spec.outputs.map((p) => `${p.title}(${portTypeTitle(portTypes, p.type)})`).join(", ") : "없음"}</dd>
        </dl>
      )}
      {issues.filter((i) => i.code !== "INVALID_PARAMS" || !i.field).length > 0 && (
        <ul className="issue-list">
          {issues
            .filter((i) => i.code !== "INVALID_PARAMS" || !i.field)
            .map((issue, i) => (
              <li key={i}>
                {issueText(issue)}
                {issue.port && <span className="muted"> ({issue.port})</span>}
              </li>
            ))}
        </ul>
      )}
      <h3>속성</h3>
      {parsed ? (
        <SchemaForm
          parsed={parsed}
          values={values}
          errors={errors}
          idPrefix={`param-${node.id}`}
          onChange={(next) => onChange((g) => setParams(g, node.id, { ...skillValues, ...next }))}
        />
      ) : (
        <p className="muted">이 노드의 속성 스키마를 읽지 못했습니다.</p>
      )}
      {runner && state && (
        <p className={state === "ok" ? "ok-text small" : "warn-text small"} data-testid="runner-state">
          {runner.title}: {RUNNER_STATE_TEXT[state]}
          {state !== "ok" && (
            <>
              {" "}
              — 이대로 실행하면 이 노드에서 멈춥니다. <GuardedLink href="/environment/">환경 점검</GuardedLink>에서 고치는 방법을 보세요.
            </>
          )}
        </p>
      )}
      {parsed?.skillFields.map((field) =>
        field.single || field.stage === null ? (
          <SingleSkillField
            key={field.name}
            title={field.title}
            description={field.description}
            value={skillValues[field.name] ?? []}
            idPrefix={`param-${node.id}-${field.name}`}
            stages={[...new Set(aiNodesFed(graph, index, node.id).flatMap((n) => specOf(index, n)?.skillStage ?? []))]}
            onChange={(next) => onChange((g) => setParams(g, node.id, { ...values, ...skillValues, [field.name]: next }))}
          />
        ) : (
        <SkillPickerField
          key={field.name}
          title={field.title}
          description={field.description}
          stage={field.stage}
          maxItems={field.maxItems}
          value={skillValues[field.name] ?? []}
          idPrefix={`param-${node.id}-${field.name}`}
          onChange={(next) => onChange((g) => setParams(g, node.id, { ...values, ...skillValues, [field.name]: next }))}
        />
        ),
      )}
      {spec?.skillsFromRunner === true && spec.skillStage && (
        <ChainSkillsField
          stage={spec.skillStage}
          attached={chain.skills.filter((s, i) => chain.skills.findIndex((o) => o.skillId === s.skillId) === i)}
          hasRunner={graph.edges.some((e) => !e.loop && e.to.node === node.id && spec.inputs.some((p) => p.type === "runner" && p.name === e.to.port))}
          idPrefix={`param-${node.id}-chain`}
          onAttach={(skillId) => applyChain(attachSkill(graph, index, node.id, skillId), (g) => attachSkill(g, index, node.id, skillId))}
          onDetach={(skillNodeId) => applyChain(detachSkill(graph, index, node.id, skillNodeId), (g) => detachSkill(g, index, node.id, skillNodeId))}
        />
      )}
      {parsed?.listFields.map((field) => (
        <StringListField
          key={field.name}
          field={field}
          value={skillValues[field.name] ?? []}
          idPrefix={`param-${node.id}-${field.name}`}
          onChange={(next) => onChange((g) => setParams(g, node.id, { ...values, ...skillValues, [field.name]: next }))}
        />
      ))}
      <button type="button" className="btn btn-danger btn-small" onClick={onRemove}>
        노드 지우기
      </button>
    </section>
  );
}

/** 고른 연결: 어디서 어디로, 되돌림이면 상한(1~5). */
function EdgeProperties({
  edgeId,
  graph,
  index,
  issues,
  onChange,
  onRemove,
}: {
  edgeId: string;
  graph: Graph;
  index: NodeTypeIndex;
  issues: Issue[];
  onChange: (update: (g: Graph) => Graph) => void;
  onRemove: () => void;
}) {
  const edge = graph.edges.find((e) => edgeKey(e) === edgeId);
  if (!edge) return null;
  const portTitle = (nodeId: string, port: string, side: "inputs" | "outputs") => {
    const node = graph.nodes.find((n) => n.id === nodeId);
    const spec = node ? specOf(index, node) : undefined;
    return spec?.[side].find((p) => p.name === port)?.title ?? port;
  };
  const max = edge.loop?.maxIterations;
  return (
    <section className="node-props" data-testid="edge-properties">
      <h2>{edge.loop ? "되돌림 연결" : "연결"}</h2>
      <p className="small">
        <code>{edge.from.node}</code> {portTitle(edge.from.node, edge.from.port, "outputs")} → <code>{edge.to.node}</code>{" "}
        {portTitle(edge.to.node, edge.to.port, "inputs")}
      </p>
      {edge.loop && (
        <div className="field">
          <label htmlFor="loop-max">최대 되돌림 횟수</label>
          <input
            id="loop-max"
            type="number"
            inputMode="numeric"
            min={LOOP_MIN}
            max={LOOP_MAX}
            step={1}
            value={max ?? ""}
            onChange={(e) => {
              const n = Number(e.target.value);
              if (e.target.value !== "" && Number.isFinite(n)) onChange((g) => setLoopMax(g, edgeId, n));
            }}
          />
          <p className="help">
            지적이 나오면 앞 노드부터 다시 합니다. 이 횟수({LOOP_MIN}~{LOOP_MAX})를 넘으면 단계가 실패합니다.
          </p>
        </div>
      )}
      {issues.length > 0 && (
        <ul className="issue-list">
          {issues.map((issue, i) => (
            <li key={i}>{issueText(issue)}</li>
          ))}
        </ul>
      )}
      <button type="button" className="btn btn-danger btn-small" onClick={onRemove}>
        연결 지우기
      </button>
    </section>
  );
}

function ValidationList({ validation, onSelect, runCopy }: { validation: Validation; onSelect: (nodeId: string) => void; runCopy: boolean }) {
  return (
    <section className="validation" data-testid="validation" data-valid={validation.valid ? "true" : "false"}>
      <h3>검증</h3>
      {validation.valid ? (
        <p className="ok-text">{runCopy ? "문제 없음. 실행할 수 있습니다." : "문제 없음. 저장하면 실행할 수 있습니다."}</p>
      ) : (
        <ul className="issue-list">
          {validation.issues.map((issue, i) => (
            <li key={i}>
              {issue.nodeId !== null ? (
                <button type="button" className="link-button" onClick={() => onSelect(issue.nodeId as string)}>
                  {issue.nodeId}
                </button>
              ) : issue.edgeIndex !== null ? (
                <span className="muted">연결 {issue.edgeIndex + 1}</span>
              ) : null}{" "}
              {issueText(issue)}
              {issue.port && <span className="muted"> ({issue.port})</span>}
              {issue.field && <span className="muted"> ({issue.field})</span>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
