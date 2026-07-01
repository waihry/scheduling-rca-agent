const els = {
  form: document.getElementById("query-form"),
  taskId: document.getElementById("task-id"),
  question: document.getElementById("question"),
  buildGraph: document.getElementById("build-graph"),
  analyzeQuestion: document.getElementById("analyze-question"),
  serviceStatus: document.getElementById("service-status"),
  sessionId: document.getElementById("session-id"),
  graphId: document.getElementById("graph-id"),
  stepCount: document.getElementById("step-count"),
  delayCost: document.getElementById("delay-cost"),
  analysisState: document.getElementById("analysis-state"),
  rootCauseText: document.getElementById("root-cause-text"),
  graphCount: document.getElementById("graph-count"),
  graphView: document.getElementById("graph-view"),
  traceCount: document.getElementById("trace-count"),
  stepsView: document.getElementById("steps-view"),
};

function readTaskId() {
  const taskId = els.taskId.value.trim();
  if (!/^\d+$/.test(taskId)) {
    throw new Error("Task ID 必须是数字。");
  }
  return taskId;
}

function graphPayload() {
  return { task_id: readTaskId() };
}

function analyzePayload() {
  const taskId = readTaskId();
  return {
    task_id: taskId,
    question: els.question.value.trim() || `为什么任务 ${taskId} 有延期成本？`,
  };
}

function formatNumber(value) {
  if (value === null || value === undefined || value === "") return "-";
  const number = Number(value);
  if (!Number.isFinite(number)) return String(value);
  return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(number);
}

async function postJson(path, payload) {
  const response = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.detail || data.error || `HTTP ${response.status}`);
  }
  return data;
}

async function checkHealth() {
  try {
    const response = await fetch("/api/health");
    const data = await response.json();
    els.serviceStatus.textContent = data.status === "ok" ? "后端可用" : "后端异常";
    els.serviceStatus.dataset.state = data.status === "ok" ? "ok" : "error";
  } catch (error) {
    els.serviceStatus.textContent = "后端不可用";
    els.serviceStatus.dataset.state = "error";
  }
}

async function buildGraph() {
  setBuildBusy(true);
  clearResult("正在构建知识图谱...");
  try {
    const result = await postJson("/agent/rca/graph/build", graphPayload());
    els.graphId.textContent = result.graph_id || "-";
    els.stepCount.textContent = "-";
    els.delayCost.textContent = "-";
    els.traceCount.textContent = "0 steps";
    els.graphCount.textContent = "0 nodes";
    renderReport(
      `## 知识图谱构建完成\n\n节点数：${formatNumber(result.summary?.node_count)}\n\n边数：${formatNumber(result.summary?.edge_count)}\n\n图谱不变时，后续直接点击“开始分析”即可。`,
    );
    els.graphView.textContent = "这里展示的是单次 RCA 分析产生的证据图谱；构建全量知识图谱不会生成本次证据链。";
    els.stepsView.textContent = "构建知识图谱不会生成 Agent 分析链路。";
    els.analysisState.textContent = "图谱已构建";
  } catch (error) {
    renderError(error);
    els.analysisState.textContent = "构建失败";
  } finally {
    setBuildBusy(false);
  }
}

async function analyzeQuestion(event) {
  event.preventDefault();
  setAnalyzeBusy(true);
  clearResult("正在交给 NekoClaw Agent 决策并执行 RCA 分析...");
  try {
    const result = await postJson("/agent/neko/rca/analyze", analyzePayload());
    renderResult(result);
    els.analysisState.textContent = result.summary?.fallback_used ? "分析完成（后端兜底）" : "分析完成";
  } catch (error) {
    renderError(error);
    els.analysisState.textContent = "执行失败";
  } finally {
    setAnalyzeBusy(false);
  }
}

function setBuildBusy(isBusy) {
  els.buildGraph.disabled = isBusy;
  els.analyzeQuestion.disabled = isBusy;
  els.buildGraph.textContent = isBusy ? "构建中..." : "构建 / 更新知识图谱";
}

function setAnalyzeBusy(isBusy) {
  els.analyzeQuestion.disabled = isBusy;
  els.buildGraph.disabled = isBusy;
  els.analyzeQuestion.textContent = isBusy ? "分析中..." : "开始分析";
  els.analysisState.textContent = isBusy ? "分析中" : els.analysisState.textContent;
}

function clearResult(message) {
  els.sessionId.textContent = "-";
  els.graphId.textContent = "-";
  els.stepCount.textContent = "-";
  els.delayCost.textContent = "-";
  renderReport(message);
  els.graphCount.textContent = "0 nodes";
  els.graphView.textContent = "等待返回图谱。";
  els.stepsView.textContent = "等待返回结果。";
  els.traceCount.textContent = "0 steps";
}

function renderError(error) {
  renderReport(`## 分析失败\n\n${error.message || String(error)}`);
  els.graphCount.textContent = "0 nodes";
  els.graphView.textContent = "本次请求没有生成证据图谱。";
  els.stepsView.textContent = "本次请求没有生成分析链路。";
}

function renderResult(result) {
  const steps = result.steps || [];
  const summary = result.summary || {};
  const context = result.context || {};

  els.sessionId.textContent = context.rca_session_id || result.session_id || "-";
  els.graphId.textContent = result.graph_id || "-";
  els.stepCount.textContent = formatNumber(summary.agent_step_count ?? steps.length);
  els.delayCost.textContent = formatNumber(summary.delay_cost);
  renderReport(result.answer || "未生成 RCA 报告。");
  renderGraph(result.reasoning_graph || {});
  els.traceCount.textContent = `${steps.length} steps`;
  renderSteps(steps, result);
}

function renderReport(markdown) {
  els.rootCauseText.innerHTML = markdownToHtml(markdown || "");
}

function markdownToHtml(markdown) {
  const lines = String(markdown).split(/\r?\n/);
  const html = [];
  let listOpen = false;

  function closeList() {
    if (listOpen) {
      html.push("</ol>");
      listOpen = false;
    }
  }

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      closeList();
      continue;
    }
    if (line.startsWith("### ")) {
      closeList();
      html.push(`<h3>${inlineMarkdown(line.slice(4))}</h3>`);
      continue;
    }
    if (line.startsWith("## ")) {
      closeList();
      html.push(`<h2>${inlineMarkdown(line.slice(3))}</h2>`);
      continue;
    }
    const ordered = line.match(/^(\d+)\.\s+(.*)$/);
    if (ordered) {
      if (!listOpen) {
        html.push("<ol>");
        listOpen = true;
      }
      html.push(`<li>${inlineMarkdown(ordered[2])}</li>`);
      continue;
    }
    if (line.startsWith("- ") || line.startsWith("* ")) {
      if (!listOpen) {
        html.push("<ol>");
        listOpen = true;
      }
      html.push(`<li>${inlineMarkdown(line.slice(2))}</li>`);
      continue;
    }
    closeList();
    html.push(`<p>${inlineMarkdown(line)}</p>`);
  }
  closeList();
  return html.join("");
}

function inlineMarkdown(value) {
  return escapeHtml(value).replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>");
}

function renderGraph(graph) {
  const rawNodes = uniqueById(graph.nodes || []);
  const rawNodeIds = new Set(rawNodes.map((node) => node.id));
  const rawEdges = uniqueById(graph.edges || []).filter((edge) => rawNodeIds.has(edge.source) && rawNodeIds.has(edge.target));
  const displayGraph = buildDisplayGraph(rawNodes, rawEdges);
  const nodes = displayGraph.nodes;
  const edges = displayGraph.edges;

  els.graphCount.textContent = `${nodes.length} nodes / ${edges.length} edges`;
  els.graphView.innerHTML = "";
  if (!nodes.length) {
    els.graphView.textContent = graph.error ? `图谱生成失败：${graph.error}` : "没有返回证据图谱节点。";
      return;
    }

  const width = 2200;
  const height = 1350;
  const positions = layoutGraph(nodes, width, height, edges);
  const svg = createSvg("svg", {
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    preserveAspectRatio: "xMidYMid meet",
  });
  svg.classList.add("graph-svg");

  const defs = createSvg("defs");
  const marker = createSvg("marker", {
    id: "arrow-head",
    markerWidth: "8",
    markerHeight: "8",
    refX: "7",
    refY: "4",
    orient: "auto",
  });
  marker.appendChild(createSvg("path", { d: "M0,0 L8,4 L0,8 Z", class: "graph-arrow" }));
  defs.appendChild(marker);
  svg.appendChild(defs);

  const world = createSvg("g", { class: "graph-world" });
  const edgeRefs = [];
  const nodeRefs = new Map();
  let suppressedNodeClickId = null;

  const edgeLayer = createSvg("g", { class: "graph-edges" });
  edges.forEach((edge, index) => {
    const source = positions.get(edge.source);
    const target = positions.get(edge.target);
    if (!source || !target) return;
    const group = createSvg("g", { class: "graph-edge-group", tabindex: "0" });
    group.addEventListener("click", () => showEdgeDetail(edge));
    group.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") showEdgeDetail(edge);
    });
    const path = createSvg("path", {
      d: bubblePath(source.x, source.y, target.x, target.y, index),
      class: "graph-edge",
      "marker-end": "url(#arrow-head)",
    });
    group.appendChild(path);
    const label = createSvg("text", {
      x: String((source.x + target.x) / 2),
      y: String((source.y + target.y) / 2 - 6),
      class: "graph-edge-label",
    });
    label.textContent = edgeLabel(edge);
    group.appendChild(label);
    edgeLayer.appendChild(group);
    edgeRefs.push({ edge, index, path, label });
  });
  world.appendChild(edgeLayer);

  const nodeLayer = createSvg("g", { class: "graph-nodes" });
  nodes.forEach((node) => {
    const pos = positions.get(node.id);
    if (!pos) return;
    const nodeType = String(node.type || "unknown").toLowerCase();
    const group = createSvg("g", {
      class: `graph-node type-${nodeType}`,
      tabindex: "0",
      transform: `translate(${pos.x} ${pos.y})`,
    });
    group.addEventListener("click", () => {
      if (suppressedNodeClickId === node.id) {
        suppressedNodeClickId = null;
        return;
      }
      showNodeDetail(node);
    });
    group.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") showNodeDetail(node);
    });
    if (node.type === "Evidence") {
      group.appendChild(createSvg("rect", {
        x: "-116",
        y: "-52",
        width: "232",
        height: "104",
        rx: "28",
      }));
    } else {
      group.appendChild(createSvg("circle", { cx: "0", cy: "0", r: nodeRadius(node) }));
    }
    const title = createSvg("text", { x: "0", y: "-20", class: "graph-node-title" });
    title.textContent = shortLabel(node);
    const sub = createSvg("text", { x: "0", y: "8", class: "graph-node-type" });
    sub.textContent = nodeSubLabel(node);
    const type = createSvg("text", { x: "0", y: "34", class: "graph-node-kind" });
    type.textContent = node.type || "Node";
    group.append(title, sub, type);
    group.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.stopPropagation();
      const start = worldPointFromEvent(event);
      const startPos = positions.get(node.id);
      if (!start || !startPos) return;
      group.setPointerCapture(event.pointerId);
      group.classList.add("is-node-dragging");
      const drag = {
        nodeId: node.id,
        pointerId: event.pointerId,
        startX: start.x,
        startY: start.y,
        originX: startPos.x,
        originY: startPos.y,
        moved: false,
      };
      const onMove = (moveEvent) => {
        moveEvent.stopPropagation();
        const current = worldPointFromEvent(moveEvent);
        if (!current) return;
        const nextX = drag.originX + current.x - drag.startX;
        const nextY = drag.originY + current.y - drag.startY;
        if (Math.abs(current.x - drag.startX) > 2 || Math.abs(current.y - drag.startY) > 2) {
          drag.moved = true;
        }
        positions.set(node.id, {
          x: Math.min(width - 90, Math.max(90, nextX)),
          y: Math.min(height - 90, Math.max(90, nextY)),
        });
        updateNodePosition(node.id);
        updateConnectedEdges(node.id);
      };
      const onEnd = (endEvent) => {
        endEvent.stopPropagation();
        group.classList.remove("is-node-dragging");
        group.removeEventListener("pointermove", onMove);
        group.removeEventListener("pointerup", onEnd);
        group.removeEventListener("pointercancel", onEnd);
        if (drag.moved) suppressedNodeClickId = node.id;
        try {
          group.releasePointerCapture(drag.pointerId);
        } catch {
          // Pointer capture may already be released.
        }
      };
      group.addEventListener("pointermove", onMove);
      group.addEventListener("pointerup", onEnd);
      group.addEventListener("pointercancel", onEnd);
    });
    nodeLayer.appendChild(group);
    nodeRefs.set(node.id, group);
  });
  world.appendChild(nodeLayer);
  svg.appendChild(world);

  const toolbar = document.createElement("div");
  toolbar.className = "graph-toolbar";
  const zoomLabel = document.createElement("span");
  zoomLabel.className = "graph-zoom-label";
  const camera = { x: 0, y: 0, w: width, h: height };
  const viewport = document.createElement("div");
  viewport.className = "graph-viewport";
  const worldPointFromEvent = (event) => {
    const rect = viewport.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    return {
      x: camera.x + ((event.clientX - rect.left) / rect.width) * camera.w,
      y: camera.y + ((event.clientY - rect.top) / rect.height) * camera.h,
    };
  };
  const updateNodePosition = (nodeId) => {
    const nodeGroup = nodeRefs.get(nodeId);
    const pos = positions.get(nodeId);
    if (!nodeGroup || !pos) return;
    nodeGroup.setAttribute("transform", `translate(${pos.x} ${pos.y})`);
  };
  const updateConnectedEdges = (nodeId) => {
    edgeRefs.forEach((ref) => {
      if (ref.edge.source !== nodeId && ref.edge.target !== nodeId) return;
      const source = positions.get(ref.edge.source);
      const target = positions.get(ref.edge.target);
      if (!source || !target) return;
      ref.path.setAttribute("d", bubblePath(source.x, source.y, target.x, target.y, ref.index));
      ref.label.setAttribute("x", String((source.x + target.x) / 2));
      ref.label.setAttribute("y", String((source.y + target.y) / 2 - 6));
    });
  };
  const applyCamera = () => {
    svg.setAttribute("viewBox", `${camera.x} ${camera.y} ${camera.w} ${camera.h}`);
    zoomLabel.textContent = `${Math.round((width / camera.w) * 100)}%`;
  };
  const zoomAt = (factor, centerX = camera.x + camera.w / 2, centerY = camera.y + camera.h / 2) => {
    const nextW = Math.min(width * 1.6, Math.max(width * 0.28, camera.w * factor));
    const nextH = nextW * (height / width);
    camera.x = centerX - ((centerX - camera.x) / camera.w) * nextW;
    camera.y = centerY - ((centerY - camera.y) / camera.h) * nextH;
    camera.w = nextW;
    camera.h = nextH;
    clampCamera(camera, width, height);
    applyCamera();
  };
  [
    ["缩小", () => zoomAt(1.18)],
    ["重置", () => {
      camera.x = 0;
      camera.y = 0;
      camera.w = width;
      camera.h = height;
      applyCamera();
    }],
    ["放大", () => zoomAt(0.82)],
    ["适应宽度", () => {
      camera.x = 0;
      camera.y = 0;
      camera.w = width;
      camera.h = height;
      applyCamera();
    }],
  ].forEach(([label, handler]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "graph-tool-button";
    button.textContent = label;
    button.addEventListener("click", handler);
    toolbar.appendChild(button);
  });
  toolbar.appendChild(zoomLabel);
  viewport.appendChild(svg);
  let dragging = false;
  let lastPoint = null;
  viewport.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    dragging = true;
    lastPoint = { x: event.clientX, y: event.clientY };
    viewport.setPointerCapture(event.pointerId);
    viewport.classList.add("is-dragging");
  });
  viewport.addEventListener("pointermove", (event) => {
    if (!dragging || !lastPoint) return;
    const rect = viewport.getBoundingClientRect();
    const dx = event.clientX - lastPoint.x;
    const dy = event.clientY - lastPoint.y;
    camera.x -= dx * (camera.w / Math.max(1, rect.width));
    camera.y -= dy * (camera.h / Math.max(1, rect.height));
    lastPoint = { x: event.clientX, y: event.clientY };
    clampCamera(camera, width, height);
    applyCamera();
  });
  const stopDrag = (event) => {
    if (!dragging) return;
    dragging = false;
    lastPoint = null;
    viewport.classList.remove("is-dragging");
    try {
      viewport.releasePointerCapture(event.pointerId);
    } catch {
      // Pointer capture may already be released by the browser.
    }
  };
  viewport.addEventListener("pointerup", stopDrag);
  viewport.addEventListener("pointercancel", stopDrag);
  viewport.addEventListener("pointerleave", stopDrag);
  viewport.addEventListener("wheel", (event) => {
    event.preventDefault();
    const rect = viewport.getBoundingClientRect();
    const localX = event.clientX - rect.left;
    const localY = event.clientY - rect.top;
    const worldX = camera.x + (localX / Math.max(1, rect.width)) * camera.w;
    const worldY = camera.y + (localY / Math.max(1, rect.height)) * camera.h;
    zoomAt(event.deltaY < 0 ? 0.88 : 1.14, worldX, worldY);
  }, { passive: false });
  applyCamera();

  const detail = document.createElement("div");
  detail.id = "graph-node-detail";
  detail.className = "graph-node-detail";
  detail.textContent = "点击图谱节点或关系查看属性摘要。鼠标拖动画布可移动图谱，滚轮可缩放。";

  els.graphView.append(toolbar, viewport, detail);
}

function buildDisplayGraph(nodes, edges) {
  const importantRelations = new Set([
    "HAS_COST_EVIDENCE",
    "HAS_DELIVERY_EVIDENCE",
    "EXPLAINS_DELAY_COST",
    "DEMANDS_ITEM",
    "REQUIRES_MATERIAL",
    "CAN_BE_SUBSTITUTED_BY",
    "SHORTAGE_EVIDENCE",
    "STILL_INSUFFICIENT_FOR",
    "PRODUCED_BATCH",
    "PRODUCED_ITEM",
    "PRODUCES_ITEM",
    "HAS_DELAY_COST_FOR",
    "DELIVERS_ORDER",
  ]);
  const keepNodeTypes = new Set(["Task", "Order", "Item", "Machine", "Evidence"]);
  const keptNodes = nodes.filter((node) => {
    if (keepNodeTypes.has(node.type)) return true;
    return edges.some((edge) => importantRelations.has(edge.relation) && (edge.source === node.id || edge.target === node.id));
  });
  const keptIds = new Set(keptNodes.map((node) => node.id));
  const keptEdges = edges.filter((edge) => {
    if (!keptIds.has(edge.source) || !keptIds.has(edge.target)) return false;
    if (importantRelations.has(edge.relation)) return true;
    const source = keptNodes.find((node) => node.id === edge.source);
    const target = keptNodes.find((node) => node.id === edge.target);
    return source?.type === "Evidence" || target?.type === "Evidence";
  });
  return {
    nodes: prioritizeGraphNodes(keptNodes),
    edges: prioritizeGraphEdges(keptEdges),
  };
}

function prioritizeGraphNodes(nodes) {
  const best = new Map();
  nodes.forEach((node) => {
    const key = node.id;
    const existing = best.get(key);
    if (!existing) {
      best.set(key, node);
      return;
    }
    const existingSummarySize = Object.keys(existing.summary || {}).length;
    const nodeSummarySize = Object.keys(node.summary || {}).length;
    if (nodeSummarySize > existingSummarySize) best.set(key, node);
  });
  return [...best.values()];
}

function prioritizeGraphEdges(edges) {
  const relationPriority = {
    HAS_COST_EVIDENCE: 1,
    HAS_DELIVERY_EVIDENCE: 1,
    EXPLAINS_DELAY_COST: 1,
    REQUIRES_MATERIAL: 1,
    SHORTAGE_EVIDENCE: 1,
    CAN_BE_SUBSTITUTED_BY: 1,
    STILL_INSUFFICIENT_FOR: 1,
    PRODUCED_BATCH: 1,
    PRODUCED_ITEM: 1,
    DEMANDS_ITEM: 2,
    PRODUCES_ITEM: 2,
  };
  return [...edges].sort((a, b) => (relationPriority[a.relation] || 9) - (relationPriority[b.relation] || 9));
}

function uniqueById(values) {
  const seen = new Set();
  const result = [];
  values.forEach((value, index) => {
    if (!value) return;
    const id = value.id || `${value.source || "edge"}|${value.relation || ""}|${value.target || index}`;
    if (seen.has(id)) return;
    seen.add(id);
    result.push({ ...value, id });
  });
  return result;
}

function layoutGraph(nodes, width, height, edges = []) {
  const positions = new Map();
  const anchors = {
    hub: { x: 970, y: 650 },
    task: { x: 520, y: 650 },
    cost: { x: 560, y: 360 },
    delivery: { x: 940, y: 320 },
    calc: { x: 1120, y: 950 },
    finished: { x: 1350, y: 650 },
    material: { x: 1620, y: 910 },
    substitute: { x: 1910, y: 970 },
    machine: { x: 1620, y: 360 },
    production: { x: 1910, y: 360 },
    shortage: { x: 1910, y: 720 },
    evidence: { x: 1280, y: 1040 },
    other: { x: 1120, y: 170 },
  };
  const buckets = new Map();
  nodes.forEach((node) => {
    const role = graphRole(node, edges);
    if (!buckets.has(role)) buckets.set(role, []);
    buckets.get(role).push(node);
  });
  Object.entries(anchors).forEach(([role, anchor]) => {
    const bucket = (buckets.get(role) || []).sort((a, b) => graphSortKey(a).localeCompare(graphSortKey(b)));
    bucket.forEach((node, index) => {
      const count = bucket.length;
      const angle = count <= 1 ? 0 : ((index / count) * Math.PI * 2);
      const spread = role === "hub" ? 0 : Math.min(180, 62 + count * 18);
      const x = anchor.x + Math.cos(angle) * spread * (count > 1 ? 1 : 0);
      const y = anchor.y + Math.sin(angle) * spread * (count > 1 ? 1 : 0);
      positions.set(node.id, { x, y });
    });
  });
  return positions;
}

function graphRole(node, edges) {
  const type = node.type || "Other";
  const stage = node.summary?.stage;
  if (type === "Order") return "hub";
  if (type === "Task") return "task";
  if (stage === "cost") return "cost";
  if (stage === "delivery") return "delivery";
  if (stage === "delay_cost_calculation") return "calc";
  if (stage === "production_batch") return "production";
  if (stage === "bom_shortage") return "shortage";
  if (type === "Item") {
    const code = node.key?.item_code || node.summary?.item_code || node.label || node.id;
    const incomingMaterial = edges.some((edge) => edge.target === node.id && edge.relation === "REQUIRES_MATERIAL");
    const outgoingSubstitution = edges.some((edge) => edge.source === node.id && edge.relation === "CAN_BE_SUBSTITUTED_BY");
    const incomingSubstitution = edges.some((edge) => edge.target === node.id && edge.relation === "CAN_BE_SUBSTITUTED_BY");
    if (incomingSubstitution || String(code).includes("483")) return "substitute";
    if (incomingMaterial || outgoingSubstitution || String(code).includes("478")) return "material";
    return "finished";
  }
  if (type === "Machine") return "machine";
  if (type === "Evidence") return "evidence";
  return "other";
}

function graphSortKey(node) {
  return `${node.type || ""}:${shortLabel(node)}:${node.id || ""}`;
}

function edgeLabel(edge) {
  const relation = edge.relation || edge.type || "";
  const labels = {
    HAS_COST_EVIDENCE: "成本",
    HAS_DELIVERY_EVIDENCE: "交付",
    EXPLAINS_DELAY_COST: "计算",
    REQUIRES_MATERIAL: "BOM",
    SHORTAGE_EVIDENCE: "短缺",
    CAN_BE_SUBSTITUTED_BY: "替代",
    STILL_INSUFFICIENT_FOR: "仍不足",
    PRODUCED_BATCH: "生产批次",
    PRODUCED_ITEM: "产出",
    DEMANDS_ITEM: "需求",
    PRODUCES_ITEM: "生产",
    MENTIONS_ITEM: "提及",
  };
  return labels[relation] || (relation.length > 14 ? `${relation.slice(0, 12)}…` : relation);
}

function bubblePath(x1, y1, x2, y2, index = 0) {
  const offset = ((index % 7) - 3) * 12;
  const midX = (x1 + x2) / 2 + offset;
  const midY = (y1 + y2) / 2 - offset;
  return `M ${x1} ${y1} Q ${midX} ${midY}, ${x2} ${y2}`;
}

function nodeRadius(node) {
  if (node.type === "Order") return 88;
  if (node.type === "Task") return 74;
  if (node.type === "Item") return 72;
  if (node.type === "Machine") return 70;
  return 66;
}

function clampCamera(camera, width, height) {
  if (camera.w >= width) {
    camera.x = 0;
  } else {
    camera.x = Math.min(width - camera.w, Math.max(0, camera.x));
  }
  if (camera.h >= height) {
    camera.y = 0;
  } else {
    camera.y = Math.min(height - camera.h, Math.max(0, camera.y));
  }
}

function createSvg(name, attrs = {}) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", name);
  Object.entries(attrs).forEach(([key, value]) => el.setAttribute(key, value));
  return el;
}

function shortLabel(node) {
  const key = node.key || {};
  const summary = node.summary || {};
  const value =
    key.task_id ||
    key.order_code ||
    key.item_code ||
    key.machine_code ||
    summary.order_code ||
    node.label ||
    node.id;
  const text = String(value).replace(/^task:/, "").replace(/^item:/, "").replace(/^machine:/, "");
  return text.length > 18 ? `${text.slice(0, 15)}...` : text;
}

function nodeSubLabel(node) {
  const summary = node.summary || {};
  if (node.type === "Evidence") {
    if (summary.stage === "bom_shortage") {
      return `缺口 ${formatNumber(summary.shortage_quantity)}`;
    }
    if (summary.stage === "delivery") {
      return `晚交 ${formatNumber(summary.late_quantity)} / 延期 ${formatNumber(summary.delay_days)}天`;
    }
    if (summary.stage === "delay_cost_calculation") {
      return `成本 ${formatNumber(summary.computed_delay_cost)}`;
    }
    if (summary.stage === "cost") {
      return `delay ${formatNumber(summary.delay_cost)}`;
    }
    if (summary.stage === "production_batch") {
      return `数量 ${formatNumber(summary.produced_quantity)}`;
    }
  }
  if (node.type === "Item") {
    const inventory = summary.inventory_quantity;
    const required = summary.required_quantity;
    if (inventory !== undefined || required !== undefined) {
      return `需 ${formatNumber(required)} / 库 ${formatNumber(inventory)}`;
    }
  }
  if (node.type === "Order") {
    return `交 ${formatNumber(summary.delivered_quantity)} / 晚 ${formatNumber(summary.late_quantity)}`;
  }
  if (node.type === "Machine") {
    return `产出 ${formatNumber(summary.produced_quantity)}`;
  }
  return node.type || "Node";
}

function showNodeDetail(node) {
  const detail = document.getElementById("graph-node-detail");
  if (!detail) return;
  const key = node.key || {};
  const summary = node.summary || {};
  const rows = [...Object.entries(key), ...Object.entries(summary)]
    .slice(0, 16)
    .map(([key, value]) => `<li><strong>${escapeHtml(key)}</strong>: ${escapeHtml(formatDetailValue(value))}</li>`)
    .join("");
  detail.innerHTML = `
    <h3>${escapeHtml(node.type || "Node")} · ${escapeHtml(shortLabel(node))}</h3>
    <p>${escapeHtml(node.id || "")}</p>
    ${rows ? `<ul>${rows}</ul>` : "<p>该节点暂无摘要属性。</p>"}
  `;
}

function showEdgeDetail(edge) {
  const detail = document.getElementById("graph-node-detail");
  if (!detail) return;
  const props = {
    relation: edge.relation,
    source: edge.source,
    target: edge.target,
    source_table: edge.source_table,
    source_row_id: edge.source_row_id,
    ...(edge.properties || {}),
  };
  const rows = Object.entries(props)
    .filter(([, value]) => value !== undefined && value !== null && value !== "")
    .slice(0, 12)
    .map(([key, value]) => `<li><strong>${escapeHtml(key)}</strong>: ${escapeHtml(formatDetailValue(value))}</li>`)
    .join("");
  detail.innerHTML = `
    <h3>关系 · ${escapeHtml(edge.relation || "Edge")}</h3>
    <p>${escapeHtml(edge.id || `${edge.source} -> ${edge.target}`)}</p>
    ${rows ? `<ul>${rows}</ul>` : "<p>该关系暂无属性。</p>"}
  `;
}

function formatDetailValue(value) {
  if (Array.isArray(value)) return value.join(", ");
  if (value && typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function renderSteps(steps, result) {
  els.stepsView.innerHTML = "";
  if (!steps.length) {
    els.stepsView.textContent = "没有返回分析步骤。";
    return;
  }

  const details = document.createElement("details");
  details.className = "debug-details";
  const summary = document.createElement("summary");
  summary.textContent = `展开原始 action trace（${steps.length} steps）`;
  const body = document.createElement("div");
  body.className = "debug-steps";

  const meta = document.createElement("div");
  meta.className = "debug-meta";
  meta.textContent = `decision_maker=${result.summary?.decision_maker || "-"}; fallback_used=${Boolean(result.summary?.fallback_used)}`;
  body.appendChild(meta);

  steps.forEach((step, index) => {
    const card = document.createElement("article");
    card.className = `step-card status-${step.status || "ok"}`;

    const head = document.createElement("div");
    head.className = "step-head";
    head.innerHTML = `<strong>${index + 1}. ${escapeHtml(step.action_name || step.action || "unknown_action")}</strong><span>${escapeHtml(step.status || "ok")}</span>`;
    card.appendChild(head);

    appendLine(card, "实体", entityText(step));
    appendLine(card, "阶段", step.business_stage);
    appendLine(card, "关键发现", step.finding || step.observation);
    appendLine(card, "含义", step.implication);
    appendLine(card, "证据", listText(step.evidence_ids));
    appendDetails(card, "原始步骤数据", step);

    body.appendChild(card);
  });

  details.append(summary, body);
  els.stepsView.appendChild(details);
}

function entityText(step) {
  const before = step.entity_before?.id || step.entity_before || "-";
  const after = step.entity_after?.id || step.entity_after || "-";
  return before === after ? before : `${before} -> ${after}`;
}

function listText(values) {
  const list = (values || []).filter(Boolean);
  return list.length ? list.join(", ") : "";
}

function appendLine(parent, label, text) {
  if (!text) return;
  const row = document.createElement("p");
  row.className = "step-line";
  row.innerHTML = `<span>${escapeHtml(label)}</span>${escapeHtml(String(text))}`;
  parent.appendChild(row);
}

function appendDetails(parent, label, value) {
  const details = document.createElement("details");
  details.className = "step-details";
  const summary = document.createElement("summary");
  summary.textContent = label;
  const pre = document.createElement("pre");
  pre.textContent = JSON.stringify(value, null, 2);
  details.append(summary, pre);
  parent.appendChild(details);
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

els.buildGraph.addEventListener("click", buildGraph);
els.form.addEventListener("submit", analyzeQuestion);
checkHealth();
