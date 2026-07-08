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

const ACTION_LABELS = {
  inspect_existing_graph: "检查知识图谱",
  read_graph_schema_summary: "读取图谱结构",
  get_task_cost_profile: "检查任务成本",
  compare_task_cost_components: "比较成本构成",
  find_orders_in_task: "查找任务订单",
  find_delay_cost_orders: "查找延期成本订单",
  find_late_delivery_orders: "查找晚交订单",
  find_uncovered_orders: "查找未覆盖订单",
  inspect_order_deliveries: "检查订单交付",
  trace_order_items: "追踪订单物料",
  inspect_item_supply: "检查物料供应",
  inspect_item_bom_materials: "检查 BOM",
  calculate_bom_material_requirements: "计算 BOM 需求",
  inspect_material_shortage: "检查物料缺口",
  inspect_item_inventory: "检查库存",
  inspect_item_production: "检查生产结果",
  inspect_item_resources: "检查资源约束",
  inspect_item_substitutions: "检查替代料",
  inspect_task_substitution_results: "检查任务替代结果",
  inspect_related_logs: "检查相关日志",
  answer_sufficiency_check: "判断证据是否足够",
};

const ACTION_DESCRIPTIONS = {
  inspect_existing_graph: "确认当前任务知识图谱是否存在，并读取节点数和关系数。",
  read_graph_schema_summary: "读取当前图谱中的实体类型和关系类型分布。",
  get_task_cost_profile: "读取任务成本结构，确认是否存在延期成本。",
  compare_task_cost_components: "比较任务各类成本占比。",
  find_orders_in_task: "查找当前任务关联的订单。",
  find_delay_cost_orders: "查找产生延期成本的订单。",
  find_late_delivery_orders: "查找存在晚交证据的订单。",
  find_uncovered_orders: "查找需求未被完全覆盖的订单。",
  inspect_order_deliveries: "检查订单交付数量、晚交数量和延期天数。",
  trace_order_items: "从订单追踪到需求物料。",
  inspect_item_supply: "检查物料库存、任务产出和相关需求。",
  inspect_item_bom_materials: "检查物料 BOM 输入项。",
  calculate_bom_material_requirements: "根据订单数量和 BOM 单耗计算物料需求。",
  inspect_material_shortage: "对比需求、库存、替代和产出，判断是否短缺。",
  inspect_item_inventory: "读取物料库存数量。",
  inspect_item_production: "检查物料生产记录和设备。",
  inspect_item_resources: "检查物料可用设备和工装。",
  inspect_item_substitutions: "检查可替代物料。",
  inspect_task_substitution_results: "检查任务实际替代结果。",
  inspect_related_logs: "检查相关业务日志。",
};

const FACT_LABELS = {
  "graph.ready": "图谱是否就绪",
  "graph.node_count": "图谱节点数",
  "graph.edge_count": "图谱关系数",
  "graph.node_types": "实体类型分布",
  "graph.relation_types": "关系类型分布",
  "task.delay_cost": "任务延期成本",
  "task.setup_cost": "任务换型成本",
  "task.holding_cost": "任务库存持有成本",
  "task.substitution_cost": "任务替代成本",
  "task.production_cost": "任务生产成本",
  "task.total_cost": "任务总成本",
  "task.dominant_cost_type": "任务主成本类型",
  "task.related_order": "任务关联订单",
  "order.delay_cost": "订单延期成本",
  "order.backlog_cost": "订单积压成本系数",
  "order.late_quantity": "订单晚交数量",
  "order.max_delay_days": "订单最大延期天数",
  "order.shortage_quantity": "订单缺口数量",
  "order.required_quantity": "订单需求数量",
  "order.delivered_quantity": "订单交付数量",
  "order.demands_item": "订单需求物料",
  "item.inventory_quantity": "物料库存数量",
  "item.task_produced_quantity": "任务内物料产出数量",
  "item.task_order_quantity": "任务相关订单需求数量",
  "item.requires_material": "物料所需 BOM 子项",
  "bom.usage_quantity": "BOM 单耗",
  "bom.material_required_quantity": "BOM 物料需求量",
  "material.required_quantity": "物料需求数量",
  "material.inventory_quantity": "物料库存数量",
  "material.substitute_available_quantity": "替代料可用数量",
  "material.task_produced_quantity": "任务内物料产出数量",
  "material.shortage_quantity": "物料缺口数量",
  "item.produced_on_machine": "物料生产设备",
  "item.can_run_on": "物料可用设备",
  "item.requires_tool": "物料所需工装",
  "item.can_be_substituted_by": "可替代物料",
  "task_substitution.substitute_quantity": "任务替代数量",
  "task_substitution.shortage_quantity": "替代后缺口数量",
  "task_substitution.reason": "替代原因",
  "log.text": "业务日志内容",
};

const UNIT_LABELS = {
  cost: "成本",
  cost_per_piece_day: "元/件/天",
  pieces: "件",
  days: "天",
};

const EVIDENCE_TYPE_LABELS = {
  graph: "图谱证据",
  graph_schema: "图谱结构",
  cost: "成本证据",
  cost_rank: "成本排序",
  task_order: "任务订单关系",
  delay_cost: "延期成本证据",
  delivery: "交付证据",
  order_coverage: "订单覆盖证据",
  order_demand: "订单需求证据",
  item_supply: "物料供应证据",
  bom: "BOM 证据",
  bom_requirement: "BOM 需求证据",
  material_shortage: "物料缺口证据",
  inventory: "库存证据",
  production: "生产证据",
  resource: "资源约束证据",
  substitution: "替代料证据",
  task_substitution: "任务替代证据",
  log: "日志证据",
};

function readTaskId() {
  const taskId = els.taskId.value.trim();
  if (!/^\d+$/.test(taskId)) {
    throw new Error("Task ID must be numeric.");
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

async function postJson(path, payload) {
  const response = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const rawText = await response.text();
  const contentType = response.headers.get("content-type") || "";
  let data = null;
  if (rawText && contentType.includes("application/json")) {
    try {
      data = JSON.parse(rawText);
    } catch (error) {
      throw new Error(`后端返回了无效 JSON：${error.message}`);
    }
  } else if (rawText) {
    const brief = rawText.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim().slice(0, 400);
    throw new Error(`后端没有返回 JSON，HTTP ${response.status}。响应摘要：${brief || rawText.slice(0, 400)}`);
  }
  if (!response.ok) {
    throw new Error(data?.detail || data?.error || `HTTP ${response.status}`);
  }
  return data || {};
}

async function checkHealth() {
  try {
    const response = await fetch("/api/health");
    const data = await response.json();
    els.serviceStatus.textContent = data.status === "ok" ? "后端可用" : "后端异常";
    els.serviceStatus.dataset.state = data.status === "ok" ? "ok" : "error";
  } catch {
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
      [
        "## 知识图谱构建完成",
        "",
        `节点数：${formatNumber(result.summary?.node_count)}`,
        "",
        `关系数：${formatNumber(result.summary?.edge_count)}`,
        "",
        "后续如果数据库数据没有变化，可以直接点击“开始分析”，不需要每次重新构建知识图谱。",
      ].join("\n"),
    );
    els.graphView.textContent = "这里展示的是单次 RCA 推理产生的证据图谱。构建全量知识图谱不会生成本次推理图。";
    els.stepsView.textContent = "构建知识图谱不会生成 Agent 推理日志。";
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
  clearResult("正在由 NekoClaw Agent 查询知识图谱并进行根因分析...");
  try {
    const result = await postJson("/agent/neko/rca/analyze", analyzePayload());
    renderResult(result);
    els.analysisState.textContent = statusText(result.status);
  } catch (error) {
    renderError(error);
    els.analysisState.textContent = "执行失败";
  } finally {
    setAnalyzeBusy(false);
  }
}

function renderResult(result) {
  const state = result.state || {};
  const steps = state.steps || result.steps || [];
  const facts = state.known_facts || [];
  const graph = hasGraph(result.reasoning_graph) ? result.reasoning_graph : buildEvidenceGraph(state);

  els.sessionId.textContent = result.session_id || state.session_id || "-";
  els.graphId.textContent = result.graph_id || state.graph_id || "-";
  els.stepCount.textContent = formatNumber(result.summary?.step_count ?? state.step_count ?? steps.length);
  els.delayCost.textContent = formatNumber(findFactValue(facts, "task.delay_cost") ?? result.summary?.delay_cost);
  renderReport(result.answer || "当前没有生成最终回答。请查看右侧推理日志确认是否 LLM 配置或知识图谱数据不足。");
  renderGraph(graph);
  els.traceCount.textContent = `${steps.length} steps`;
  renderSteps(steps, result.action_catalog || [], state);
}

function hasGraph(graph) {
  return Boolean(graph && Array.isArray(graph.nodes) && graph.nodes.length);
}

function buildEvidenceGraph(state) {
  const facts = state.known_facts || [];
  const evidence = state.evidence_store || [];
  const nodes = new Map();
  const edges = new Map();

  function ensureNode(id, type, label = id) {
    if (!id) return null;
    if (!nodes.has(id)) {
      nodes.set(id, { id, type, label, key: parseEntityKey(id, type), summary: {}, evidence: [] });
    }
    return nodes.get(id);
  }

  ensureNode(`task:${state.task_id}`, "Task", String(state.task_id));

  for (const fact of facts) {
    const subject = String(fact.subject || "");
    const key = String(fact.key || "");
    const value = fact.value;

    if (subject.includes("->")) {
      const [left, right] = subject.split("->");
      const leftNode = ensureNode(left, entityTypeFromId(left), entityLabel(left));
      const rightNode = ensureNode(right, entityTypeFromId(right), entityLabel(right));
      if (leftNode && rightNode) addEdge(edges, leftNode.id, rightNode.id, relationForCompositeFact(key), fact);
      continue;
    }

    const subjectType = entityTypeFromId(subject);
    const subjectNode = ensureNode(subject, subjectType, entityLabel(subject));
    if (!subjectNode) continue;

    if (key === "task.related_order") {
      const target = ensureNode(`order:${value}`, "Order", String(value));
      addEdge(edges, subjectNode.id, target.id, "RELATES_ORDER", fact);
      continue;
    }
    if (key === "order.demands_item") {
      const target = ensureNode(`item:${value}`, "Item", String(value));
      addEdge(edges, subjectNode.id, target.id, "DEMANDS_ITEM", fact);
      continue;
    }
    if (key === "item.requires_material") {
      const target = ensureNode(`item:${value}`, "Item", String(value));
      addEdge(edges, subjectNode.id, target.id, "REQUIRES_MATERIAL", fact);
      continue;
    }
    if (key === "item.can_run_on") {
      const target = ensureNode(`machine:${value}`, "Machine", String(value));
      addEdge(edges, subjectNode.id, target.id, "CAN_RUN_ON", fact);
      continue;
    }
    if (key === "item.requires_tool") {
      const target = ensureNode(`tool:${value}`, "Tool", String(value));
      addEdge(edges, subjectNode.id, target.id, "REQUIRES_TOOL", fact);
      continue;
    }
    if (key === "item.can_be_substituted_by") {
      const target = ensureNode(`item:${value}`, "Item", String(value));
      addEdge(edges, subjectNode.id, target.id, "CAN_BE_SUBSTITUTED_BY", fact);
      continue;
    }
    if (key === "item.produced_on_machine") {
      const target = ensureNode(`machine:${value}`, "Machine", String(value));
      addEdge(edges, subjectNode.id, target.id, "PRODUCED_ON", fact);
      continue;
    }

    subjectNode.summary[key.replace(/^[^.]+\./, "")] = value;
  }

  for (const item of evidence) {
    const sourceFacts = facts.filter((fact) => (item.supports || []).includes(fact.key));
    for (const fact of sourceFacts) {
      const subject = String(fact.subject || "");
      if (!subject || subject.includes("->")) continue;
      const node = nodes.get(subject);
      if (node && node.evidence.length < 4) {
        node.evidence.push(item.summary);
      }
    }
  }

  return {
    nodes: [...nodes.values()].filter((node) => node.id),
    edges: [...edges.values()],
  };
}

function addEdge(edges, source, target, relation, fact) {
  if (!source || !target || source === target) return;
  const id = `${source}|${relation}|${target}`;
  if (!edges.has(id)) {
    edges.set(id, {
      id,
      source,
      target,
      relation,
      properties: {
        fact_key: fact.key,
        value: fact.value,
        unit: fact.unit,
        source_action: fact.source_action,
        source_step: fact.source_step,
      },
    });
  }
}

function renderGraph(graph) {
  const nodes = graph.nodes || [];
  const edges = graph.edges || [];
  els.graphCount.textContent = `${nodes.length} nodes / ${edges.length} edges`;
  els.graphView.innerHTML = "";
  if (!nodes.length) {
    els.graphView.textContent = "本次推理还没有沉淀出可视化证据节点。";
    return;
  }

  const width = 3200;
  const height = 1900;
  const positions = layoutGraph(nodes, edges, width, height);
  const camera = { x: 0, y: 0, w: width, h: height };

  const toolbar = document.createElement("div");
  toolbar.className = "graph-toolbar";
  const zoomLabel = document.createElement("span");
  zoomLabel.className = "graph-zoom-label";

  const viewport = document.createElement("div");
  viewport.className = "graph-viewport";
  const svg = createSvg("svg", {
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    preserveAspectRatio: "xMidYMid meet",
  });
  svg.classList.add("graph-svg");

  const defs = createSvg("defs");
  const marker = createSvg("marker", {
    id: `arrow-head-${Date.now()}`,
    markerWidth: "10",
    markerHeight: "10",
    refX: "9",
    refY: "5",
    orient: "auto",
  });
  marker.appendChild(createSvg("path", { d: "M0,0 L10,5 L0,10 Z", class: "graph-arrow" }));
  defs.appendChild(marker);
  svg.appendChild(defs);

  const edgeLayer = createSvg("g", { class: "graph-edges" });
  const edgeRecords = [];
  for (const [index, edge] of edges.entries()) {
    const source = positions.get(edge.source);
    const target = positions.get(edge.target);
    if (!source || !target) continue;
    const group = createSvg("g", { class: "graph-edge-group", tabindex: "0" });
    group.addEventListener("click", (event) => {
      event.stopPropagation();
      showEdgeDetail(edge);
    });
    const path = createSvg("path", {
      class: "graph-edge",
      "marker-end": `url(#${marker.id})`,
    });
    const label = createSvg("text", {
      class: "graph-edge-label",
    });
    label.textContent = relationLabel(edge.relation);
    group.append(path, label);
    edgeLayer.appendChild(group);
    edgeRecords.push({ edge, index, path, label });
  }
  svg.appendChild(edgeLayer);

  const nodeLayer = createSvg("g", { class: "graph-nodes" });
  const nodeDrag = {
    id: null,
    pointerId: null,
    startClient: null,
    startPos: null,
    moved: false,
  };
  for (const node of nodes) {
    const pos = positions.get(node.id);
    if (!pos) continue;
    const group = createSvg("g", {
      class: `graph-node type-${String(node.type || "node").toLowerCase()}`,
      transform: `translate(${pos.x} ${pos.y})`,
      tabindex: "0",
    });
    const radius = nodeRadius(node);
    group.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();
      nodeDrag.id = node.id;
      nodeDrag.pointerId = event.pointerId;
      nodeDrag.startClient = { x: event.clientX, y: event.clientY };
      nodeDrag.startPos = { ...positions.get(node.id) };
      nodeDrag.moved = false;
      group.classList.add("is-node-dragging");
      group.setPointerCapture(event.pointerId);
    });
    group.addEventListener("pointermove", (event) => {
      if (nodeDrag.id !== node.id || nodeDrag.pointerId !== event.pointerId) return;
      event.preventDefault();
      event.stopPropagation();
      const rect = viewport.getBoundingClientRect();
      const dx = (event.clientX - nodeDrag.startClient.x) * (camera.w / Math.max(1, rect.width));
      const dy = (event.clientY - nodeDrag.startClient.y) * (camera.h / Math.max(1, rect.height));
      if (Math.abs(dx) + Math.abs(dy) > 4) nodeDrag.moved = true;
      const nextPos = clampNodePosition(
        { x: nodeDrag.startPos.x + dx, y: nodeDrag.startPos.y + dy },
        width,
        height,
        radius,
      );
      positions.set(node.id, nextPos);
      group.setAttribute("transform", `translate(${nextPos.x} ${nextPos.y})`);
      updateEdges();
    });
    const finishNodeDrag = (event) => {
      if (nodeDrag.id !== node.id || nodeDrag.pointerId !== event.pointerId) return;
      event.preventDefault();
      event.stopPropagation();
      group.classList.remove("is-node-dragging");
      try {
        group.releasePointerCapture(event.pointerId);
      } catch {
        // Ignore browser pointer-capture edge cases.
      }
      nodeDrag.id = null;
      nodeDrag.pointerId = null;
      nodeDrag.startClient = null;
      nodeDrag.startPos = null;
    };
    group.addEventListener("pointerup", finishNodeDrag);
    group.addEventListener("pointercancel", finishNodeDrag);
    group.addEventListener("click", (event) => {
      event.stopPropagation();
      if (nodeDrag.moved) {
        nodeDrag.moved = false;
        return;
      }
      showNodeDetail(node);
    });
    group.appendChild(createSvg("circle", { cx: "0", cy: "0", r: String(radius) }));
    const title = createSvg("text", { x: "0", y: "-18", class: "graph-node-title" });
    title.textContent = shortLabel(node.label || node.id);
    const type = createSvg("text", { x: "0", y: "12", class: "graph-node-type" });
    type.textContent = entityTypeLabel(node.type);
    const sub = createSvg("text", { x: "0", y: "38", class: "graph-node-kind" });
    sub.textContent = nodeSubLabel(node);
    group.append(title, type, sub);
    nodeLayer.appendChild(group);
  }
  svg.appendChild(nodeLayer);
  viewport.appendChild(svg);

  function updateEdges() {
    for (const record of edgeRecords) {
      const source = positions.get(record.edge.source);
      const target = positions.get(record.edge.target);
      if (!source || !target) continue;
      record.path.setAttribute("d", edgePath(source, target, record.index));
      const labelPos = edgeLabelPosition(source, target, record.index);
      record.label.setAttribute("x", String(labelPos.x));
      record.label.setAttribute("y", String(labelPos.y));
    }
  }
  updateEdges();

  const applyCamera = () => {
    svg.setAttribute("viewBox", `${camera.x} ${camera.y} ${camera.w} ${camera.h}`);
    zoomLabel.textContent = `${Math.round((width / camera.w) * 100)}%`;
  };
  const zoomAt = (factor, centerX = camera.x + camera.w / 2, centerY = camera.y + camera.h / 2) => {
    const nextW = Math.min(width * 1.4, Math.max(width * 0.22, camera.w * factor));
    const nextH = nextW * (height / width);
    camera.x = centerX - ((centerX - camera.x) / camera.w) * nextW;
    camera.y = centerY - ((centerY - camera.y) / camera.h) * nextH;
    camera.w = nextW;
    camera.h = nextH;
    clampCamera(camera, width, height);
    applyCamera();
  };
  addGraphButton(toolbar, "缩小", () => zoomAt(1.18));
  addGraphButton(toolbar, "重置", () => {
    camera.x = 0;
    camera.y = 0;
    camera.w = width;
    camera.h = height;
    applyCamera();
  });
  addGraphButton(toolbar, "放大", () => zoomAt(0.82));
  toolbar.appendChild(zoomLabel);

  let dragging = false;
  let lastPoint = null;
  viewport.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    if (event.target.closest(".graph-node, .graph-edge-group")) return;
    dragging = true;
    lastPoint = { x: event.clientX, y: event.clientY };
    viewport.setPointerCapture(event.pointerId);
    viewport.classList.add("is-dragging");
  });
  viewport.addEventListener("pointermove", (event) => {
    if (!dragging || !lastPoint) return;
    const rect = viewport.getBoundingClientRect();
    camera.x -= (event.clientX - lastPoint.x) * (camera.w / Math.max(1, rect.width));
    camera.y -= (event.clientY - lastPoint.y) * (camera.h / Math.max(1, rect.height));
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
      // Ignore browser pointer-capture edge cases.
    }
  };
  viewport.addEventListener("pointerup", stopDrag);
  viewport.addEventListener("pointercancel", stopDrag);
  viewport.addEventListener("wheel", (event) => {
    event.preventDefault();
    const rect = viewport.getBoundingClientRect();
    const worldX = camera.x + ((event.clientX - rect.left) / Math.max(1, rect.width)) * camera.w;
    const worldY = camera.y + ((event.clientY - rect.top) / Math.max(1, rect.height)) * camera.h;
    zoomAt(event.deltaY < 0 ? 0.88 : 1.14, worldX, worldY);
  }, { passive: false });
  applyCamera();

  const detail = document.createElement("div");
  detail.id = "graph-node-detail";
  detail.className = "graph-node-detail";
  detail.textContent = "点击节点或关系查看属性。拖拽节点会同步移动相连的线；拖动画布可平移，滚轮可缩放。";
  els.graphView.append(toolbar, viewport, detail);
}

function renderSteps(steps, actionCatalog, state) {
  els.stepsView.innerHTML = "";
  if (!steps.length) {
    els.stepsView.textContent = "没有返回分析步骤。";
    return;
  }

  const catalog = new Map((actionCatalog || []).map((action) => [action.name, action]));
  const memory = document.createElement("div");
  memory.className = "memory-summary";
  memory.innerHTML = `
    <strong>Working Memory</strong>
    <span>事实 ${state.known_facts?.length || 0}</span>
    <span>证据 ${state.evidence_store?.length || 0}</span>
    <span>待探索实体 ${state.frontier_entities?.length || 0}</span>
    <span>未解决问题 ${state.open_questions?.length || 0}</span>
  `;
  els.stepsView.appendChild(memory);
  renderCachedDebugTrace(state.debug_trace || []);

  steps.forEach((step, index) => {
    const actionResult = step.action_result || {};
    const decision = step.decision || {};
    const nextDecision = steps[index + 1]?.decision;
    const actionName = actionResult.action_name || decision.next_action?.name || step.action_name || step.tool_name || "answer_sufficiency_check";
    const spec = catalog.get(actionName);
    const status = actionResult.status || step.status || (decision.answer_sufficient ? "ok" : "pending");
    const args = decision.next_action?.arguments || step.arguments || {};

    const card = document.createElement("article");
    card.className = `step-card status-${status}`;

    const head = document.createElement("div");
    head.className = "step-head";
    head.innerHTML = `<strong>${index + 1}. ${escapeHtml(actionLabel(actionName))}</strong><span>${escapeHtml(statusText(status))}</span>`;
    card.appendChild(head);

    appendLine(card, "工具作用", actionDescription(actionName, spec));
    appendLine(card, "调用实体", decision.next_action?.entity_id || step.entity_id || "-");
    appendLine(card, "调用参数", Object.keys(args).length ? JSON.stringify(args) : "");
    appendLine(card, "查到内容", summarizeActionResult(actionResult));
    appendLine(card, "本轮判断", decision.reason || step.observation);
    appendLine(card, "后续观察", nextDecision ? nextDecision.reason : finalDecisionText(state));
    appendFactList(card, "沉淀事实", actionResult.facts || []);
    appendEvidenceList(card, "报告证据", actionResult.evidence || []);
    appendDetails(card, "原始步骤数据", step);

    els.stepsView.appendChild(card);
  });
}

function renderCachedDebugTrace(debugTrace) {
  const cachedEvents = [];
  const seen = new Set();
  for (const event of debugTrace) {
    if (event.event !== "cached_action_reused") continue;
    const key = `${event.action_name}|${event.entity_id}|${event.cached_from_step}`;
    if (seen.has(key)) continue;
    seen.add(key);
    cachedEvents.push(event);
  }
  if (!cachedEvents.length) return;

  const box = document.createElement("div");
  box.className = "cache-summary";
  const title = document.createElement("strong");
  title.textContent = "缓存复用";
  box.appendChild(title);
  cachedEvents.slice(0, 4).forEach((event) => {
    const item = document.createElement("span");
    item.textContent = `已复用第 ${event.cached_from_step} 步：${actionLabel(event.action_name)}`;
    box.appendChild(item);
  });
  els.stepsView.appendChild(box);
}

function appendFactList(parent, label, facts) {
  if (!facts.length) return;
  const box = document.createElement("div");
  box.className = "step-list";
  box.innerHTML = `<span>${escapeHtml(label)}</span>`;
  const ul = document.createElement("ul");
  facts.slice(0, 8).forEach((fact) => {
    const li = document.createElement("li");
    li.textContent = formatFact(fact);
    ul.appendChild(li);
  });
  if (facts.length > 8) {
    const li = document.createElement("li");
    li.textContent = `There are ${facts.length - 8} more facts. Expand raw step data to inspect them.`;
    ul.appendChild(li);
  }
  box.appendChild(ul);
  parent.appendChild(box);
}

function appendEvidenceList(parent, label, evidence) {
  if (!evidence.length) return;
  const box = document.createElement("div");
  box.className = "step-list";
  box.innerHTML = `<span>${escapeHtml(label)}</span>`;
  const ul = document.createElement("ul");
  evidence.slice(0, 6).forEach((item) => {
    const li = document.createElement("li");
    const supports = (item.supports || []).map(factLabel).join(", ");
    li.textContent = `${evidenceTypeLabel(item.type)}: ${supports || item.id}`;
    ul.appendChild(li);
  });
  box.appendChild(ul);
  parent.appendChild(box);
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
  if (isBusy) els.analysisState.textContent = "分析中";
}

function clearResult(message) {
  els.sessionId.textContent = "-";
  els.graphId.textContent = "-";
  els.stepCount.textContent = "-";
  els.delayCost.textContent = "-";
  renderReport(message);
  els.graphCount.textContent = "0 nodes";
  els.graphView.textContent = "等待返回证据图谱。";
  els.stepsView.textContent = "等待返回推理日志。";
  els.traceCount.textContent = "0 steps";
}

function renderError(error) {
  renderReport(`## 分析失败\n\n${error.message || String(error)}`);
  els.graphCount.textContent = "0 nodes";
  els.graphView.textContent = "本次请求没有生成证据图谱。";
  els.stepsView.textContent = "本次请求没有生成推理日志。";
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
      html.push("</ul>");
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
    const listItem = line.match(/^(\d+\.|-|\*)\s+(.*)$/);
    if (listItem) {
      if (!listOpen) {
        html.push("<ul>");
        listOpen = true;
      }
      html.push(`<li>${inlineMarkdown(listItem[2])}</li>`);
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

function layoutGraph(nodes, edges, width, height) {
  const positions = new Map();
  const buckets = {
    Task: [],
    Order: [],
    Item: [],
    Machine: [],
    Tool: [],
    BusinessLog: [],
    Other: [],
  };
  nodes.forEach((node) => {
    const type = buckets[node.type] ? node.type : "Other";
    buckets[type].push(node);
  });

  placeColumn(positions, buckets.Task, 320, height / 2, 250);
  placeColumn(positions, buckets.Order, 850, height / 2, 300);
  placeColumn(positions, buckets.Item, 1500, height / 2, 240);
  placeColumn(positions, buckets.Machine, 2200, height * 0.32, 230);
  placeColumn(positions, buckets.Tool, 2720, height * 0.66, 210);
  placeColumn(positions, buckets.BusinessLog, 2720, height * 0.22, 210);
  placeColumn(positions, buckets.Other, 2200, height * 0.82, 210);

  nudgeConnectedMaterials(positions, nodes, edges);
  return positions;
}

function placeColumn(positions, nodes, x, centerY, gap) {
  const sorted = [...nodes].sort((a, b) => String(a.label || a.id).localeCompare(String(b.label || b.id)));
  const startY = centerY - ((sorted.length - 1) * gap) / 2;
  sorted.forEach((node, index) => {
    positions.set(node.id, { x, y: startY + index * gap });
  });
}

function nudgeConnectedMaterials(positions, nodes, edges) {
  const itemIds = new Set(nodes.filter((node) => node.type === "Item").map((node) => node.id));
  edges.forEach((edge, index) => {
    if (edge.relation !== "REQUIRES_MATERIAL" || !itemIds.has(edge.target)) return;
    const pos = positions.get(edge.target);
    if (!pos) return;
    positions.set(edge.target, { x: Math.max(pos.x, 1720), y: pos.y + ((index % 5) - 2) * 42 });
  });
}

function edgePath(source, target, index) {
  const dx = target.x - source.x;
  const offset = ((index % 7) - 3) * 38;
  const c1 = { x: source.x + dx * 0.42, y: source.y + offset };
  const c2 = { x: source.x + dx * 0.58, y: target.y - offset };
  return `M ${source.x} ${source.y} C ${c1.x} ${c1.y}, ${c2.x} ${c2.y}, ${target.x} ${target.y}`;
}

function edgeLabelPosition(source, target, index) {
  return {
    x: (source.x + target.x) / 2,
    y: (source.y + target.y) / 2 - 26 + ((index % 7) - 3) * 12,
  };
}

function clampNodePosition(pos, width, height, radius) {
  const margin = radius + 38;
  return {
    x: Math.min(width - margin, Math.max(margin, pos.x)),
    y: Math.min(height - margin, Math.max(margin, pos.y)),
  };
}

function addGraphButton(parent, label, handler) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "graph-tool-button";
  button.textContent = label;
  button.addEventListener("click", handler);
  parent.appendChild(button);
}

function showNodeDetail(node) {
  const detail = document.getElementById("graph-node-detail");
  if (!detail) return;
  const rows = [
    ...Object.entries(node.key || {}),
    ...Object.entries(node.summary || {}),
    ...((node.evidence || []).map((value, index) => [`evidence_${index + 1}`, value])),
  ]
    .slice(0, 18)
    .map(([key, value]) => `<li><strong>${escapeHtml(key)}</strong>: ${escapeHtml(formatDetailValue(value))}</li>`)
    .join("");
  detail.innerHTML = `
    <h3>${escapeHtml(entityTypeLabel(node.type))} · ${escapeHtml(node.label || node.id)}</h3>
    <p>${escapeHtml(node.id || "")}</p>
    ${rows ? `<ul>${rows}</ul>` : "<p>该节点暂无摘要属性。</p>"}
  `;
}

function showEdgeDetail(edge) {
  const detail = document.getElementById("graph-node-detail");
  if (!detail) return;
  const rows = Object.entries({
    relation: edge.relation,
    source: edge.source,
    target: edge.target,
    ...(edge.properties || {}),
  })
    .filter(([, value]) => value !== undefined && value !== null && value !== "")
    .map(([key, value]) => `<li><strong>${escapeHtml(key)}</strong>: ${escapeHtml(formatDetailValue(value))}</li>`)
    .join("");
  detail.innerHTML = `
    <h3>关系 · ${escapeHtml(relationLabel(edge.relation))}</h3>
    <p>${escapeHtml(edge.id || "")}</p>
    ${rows ? `<ul>${rows}</ul>` : "<p>该关系暂无属性。</p>"}
  `;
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

function findFactValue(facts, key) {
  const fact = [...facts].reverse().find((item) => item.key === key);
  return fact?.value;
}

function actionLabel(actionName) {
  return ACTION_LABELS[actionName] || actionName || "未知工具";
}

function actionDescription(actionName, spec) {
  return ACTION_DESCRIPTIONS[actionName] || spec?.description || "根据当前证据判断下一步查询方向。";
}

function summarizeActionResult(actionResult) {
  const facts = actionResult.facts || [];
  if (facts.length) {
    const lines = facts.slice(0, 5).map(formatFact);
    if (facts.length > 5) lines.push(`另有 ${facts.length - 5} 条结构化事实已写入 Working Memory。`);
    return lines.join("；");
  }
  if (actionResult.observation) return String(actionResult.observation);
  if (actionResult.status === "no_data") return "本次查询未找到匹配数据。";
  if (actionResult.status === "failed") return "本次工具调用失败。";
  if (actionResult.status === "rejected") return "本次工具调用被拦截。";
  return "本轮未沉淀新的结构化事实。";
}

function formatFact(fact) {
  const subject = entityDisplay(fact.subject);
  const label = factLabel(fact.key);
  const value = formatDetailValue(fact.value);
  const unit = unitLabel(fact.unit);
  return `${subject}：${label} = ${value}${unit ? ` ${unit}` : ""}`;
}

function factLabel(key) {
  return FACT_LABELS[key] || key || "事实";
}

function evidenceTypeLabel(type) {
  return EVIDENCE_TYPE_LABELS[type] || type || "证据";
}

function unitLabel(unit) {
  return UNIT_LABELS[unit] || unit || "";
}

function entityDisplay(entityId) {
  const text = String(entityId || "");
  if (text.includes("->")) {
    return text.split("->").map(entityDisplay).join(" → ");
  }
  if (text.startsWith("task:")) return `任务 ${text.slice(5)}`;
  if (text.startsWith("order:")) return `订单 ${text.slice(6)}`;
  if (text.startsWith("item:")) return `物料 ${text.slice(5)}`;
  if (text.startsWith("machine:")) return `设备 ${text.slice(8)}`;
  if (text.startsWith("tool:")) return `工装 ${text.slice(5)}`;
  if (text.startsWith("log:")) return `日志 ${text.slice(4)}`;
  return text || "-";
}

function finalDecisionText(state) {
  if (state.answer_sufficiency?.answer_sufficient) {
    return `证据已足够：${state.answer_sufficiency.reason}`;
  }
  return state.answer_sufficiency?.reason || "";
}

function statusText(status) {
  const labels = {
    CREATED: "已创建",
    RUNNING: "分析中",
    COMPLETED: "分析完成",
    FAILED: "执行失败",
    ok: "成功",
    no_data: "无数据",
    failed: "失败",
    rejected: "已拦截",
    pending: "待继续",
  };
  return labels[status] || status || "-";
}

function relationForCompositeFact(key) {
  if (key.includes("usage_quantity")) return "BOM_USAGE";
  if (key.includes("material_required_quantity")) return "BOM_REQUIREMENT";
  if (key.includes("task_substitution")) return "TASK_SUBSTITUTION";
  return "RELATED_TO";
}

function relationLabel(relation) {
  const labels = {
    RELATES_ORDER: "关联订单",
    DEMANDS_ITEM: "需求物料",
    REQUIRES_MATERIAL: "BOM 物料",
    CAN_RUN_ON: "可用设备",
    REQUIRES_TOOL: "需要工装",
    CAN_BE_SUBSTITUTED_BY: "可替代",
    PRODUCED_ON: "生产设备",
    BOM_USAGE: "BOM 单耗",
    BOM_REQUIREMENT: "需求量",
    TASK_SUBSTITUTION: "任务替代",
    HAS_COST_EVIDENCE: "成本证据",
    HAS_DELIVERY_EVIDENCE: "交付证据",
    EXPLAINS_DELAY_COST: "解释延期成本",
    SHORTAGE_EVIDENCE: "缺料证据",
    STILL_INSUFFICIENT_FOR: "仍不足以满足",
    PRODUCED_BATCH: "生产批次",
    PRODUCED_ITEM: "产出物料",
    HAS_EVIDENCE: "关联证据",
    CAUSED_BY: "原因",
    SUPPORTS: "支持",
    BLOCKS: "阻塞",
    CONSUMES: "消耗",
    PRODUCES: "产出",
    BELONGS_TO: "属于",
    USES: "使用",
    SUPPLIES: "供应",
    RELATED_TO: "相关",
  };
  return labels[relation] || relation || "关系";
}

function entityTypeLabel(type) {
  const labels = {
    Task: "任务",
    Order: "订单",
    Item: "物料",
    Machine: "设备",
    Tool: "工装",
    BusinessLog: "业务日志",
    Evidence: "证据",
    Other: "其他",
    Node: "节点",
  };
  return labels[type] || type || "节点";
}

function nodeSubLabel(node) {
  const summary = node.summary || {};
  if (node.type === "Task") return `延期成本 ${formatNumber(summary.delay_cost)}`;
  if (node.type === "Order") {
    const late = summary.late_quantity ?? summary.shortage_quantity ?? summary.delay_cost;
    return late !== undefined ? formatNumber(late) : "订单";
  }
  if (node.type === "Item") {
    const inv = summary.inventory_quantity ?? summary.shortage_quantity ?? summary.task_produced_quantity;
    return inv !== undefined ? formatNumber(inv) : "物料";
  }
  return entityTypeLabel(node.type);
}

function nodeRadius(node) {
  if (node.type === "Order") return 76;
  if (node.type === "Task") return 70;
  if (node.type === "Item") return 66;
  return 60;
}

function entityTypeFromId(id) {
  if (id.startsWith("task:")) return "Task";
  if (id.startsWith("order:")) return "Order";
  if (id.startsWith("item:")) return "Item";
  if (id.startsWith("machine:")) return "Machine";
  if (id.startsWith("tool:")) return "Tool";
  if (id.startsWith("log:")) return "BusinessLog";
  return "Other";
}

function entityLabel(id) {
  return String(id).split(":").slice(1).join(":") || id;
}

function parseEntityKey(id, type) {
  const label = entityLabel(id);
  const keys = {
    Task: "task_id",
    Order: "order_code",
    Item: "item_code",
    Machine: "machine_code",
    Tool: "tool_code",
    BusinessLog: "log_id",
  };
  return { [keys[type] || "id"]: label };
}

function shortLabel(value) {
  const text = String(value ?? "");
  return text.length > 18 ? `${text.slice(0, 15)}...` : text;
}

function formatNumber(value) {
  if (value === null || value === undefined || value === "") return "-";
  const number = Number(value);
  if (!Number.isFinite(number)) return String(value);
  return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(number);
}

function formatDetailValue(value) {
  if (Array.isArray(value)) return value.join(", ");
  if (value && typeof value === "object") return JSON.stringify(value);
  return String(value);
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
