(() => {
  "use strict";

  const API = "/api/v1";
  const ROLE_LABELS = {
    C: "当前状态",
    G: "Topic 总控",
    P: "推进进度",
  };
  const ENTRY_TYPE_LABELS = {
    note: "笔记",
    task: "任务",
    argument: "论证",
    test: "测试",
  };
  const STATUS_LABELS = {
    open: "待处理",
    active: "进行中",
    blocked: "阻塞",
    done: "完成",
    cancelled: "已取消",
    archived: "已归档",
  };
  const EXECUTION_STATUS_LABELS = {
    open: "未开始",
    active: "进行中",
    blocked: "阻塞",
    done: "已完成",
  };
  const STAGE_STATUS_LABELS = {
    active: "进行中",
    sealed: "已封存",
  };
  const RELATION_LABELS = {
    depends_on: "依赖",
    supports: "支持",
    contradicts: "矛盾",
    references: "引用",
  };
  const ACTION_LABELS = {
    create: "创建",
    update: "更新",
    move: "移动",
    reorder: "排序",
    archive: "归档",
    remove: "删除",
    seal: "封存",
  };
  const lifecycleClientId =
    window.crypto?.randomUUID?.() || `planlist-${Date.now()}-${Math.random()}`;
  const COLUMN_STORAGE_KEY = "planlist.layout.columns.v1";
  const COLUMN_LIMITS = {
    spacesMin: 210,
    spacesMax: 480,
    treeMin: 260,
    treeMax: 680,
    detailMin: 320,
  };
  const state = {
    workspace: null,
    spaces: [],
    space: null,
    topics: [],
    topicTrees: new Map(),
    revision: null,
    selectedTopicId: null,
    selectedEntryId: null,
    selectedStageId: null,
    focusLocateToken: 0,
    view: "entry",
    pollTimer: null,
    lifecycle: null,
    hub: null,
    resize: null,
  };

  const el = {
    workspaceId: document.getElementById("workspace-id"),
    connectionLight: document.getElementById("connection-light"),
    connectionStatus: document.getElementById("connection-status"),
    revision: document.getElementById("revision-badge"),
    spaceCount: document.getElementById("space-count"),
    activeSpaceCount: document.getElementById("active-space-count"),
    archivedSpaceCount: document.getElementById("archived-space-count"),
    activeSpaceList: document.getElementById("active-space-list"),
    archivedSpaceList: document.getElementById("archived-space-list"),
    activeSpacesEmpty: document.getElementById("active-spaces-empty"),
    archivedSpacesEmpty: document.getElementById("archived-spaces-empty"),
    recentWorkspacesCount: document.getElementById("recent-workspaces-count"),
    recentWorkspacesList: document.getElementById("recent-workspaces-list"),
    pickWorkspace: document.getElementById("pick-workspace"),
    initializeWorkspace: document.getElementById("initialize-workspace"),
    contextProjectName: document.getElementById("context-project-name"),
    contextWorkspacePath: document.getElementById("context-workspace-path"),
    contextSpaceName: document.getElementById("context-space-name"),
    contextSpaceMeta: document.getElementById("context-space-meta"),
    startupNotice: document.getElementById("startup-notice"),
    startupNoticeTitle: document.getElementById("startup-notice-title"),
    startupNoticeMessage: document.getElementById("startup-notice-message"),
    startupNoticePath: document.getElementById("startup-notice-path"),
    startupNoticePick: document.getElementById("startup-notice-pick"),
    spaceTitle: document.getElementById("space-title"),
    itemCount: document.getElementById("item-count"),
    treeShortcuts: document.getElementById("tree-shortcuts"),
    treeExpandToggle: document.getElementById("tree-expand-toggle"),
    treeExpandLabel: document.getElementById("tree-expand-label"),
    treeSectionToggle: document.getElementById("tree-section-toggle"),
    treeSectionLabel: document.getElementById("tree-section-label"),
    treeStatus: document.getElementById("tree-status"),
    searchResults: document.getElementById("search-results"),
    tree: document.getElementById("tree"),
    detail: document.getElementById("detail-panel"),
    search: document.getElementById("search-form"),
    searchInput: document.getElementById("search-input"),
    tabs: [...document.querySelectorAll(".tab")],
    layout: document.getElementById("layout"),
    resizeSpaces: document.getElementById("resize-spaces"),
    resizeTree: document.getElementById("resize-tree"),
    toast: document.getElementById("toast"),
  };

  async function api(path, options = {}) {
    const response = await fetch(`${API}${path}`, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const payload = await response.json();
    if (!response.ok || !payload.ok) {
      const error = payload.error || {};
      throw new Error(error.message || `HTTP ${response.status}`);
    }
    return payload;
  }

  function label(labels, value) {
    return labels[value] || value;
  }

  function entryTypeLabel(entry) {
    if (entry.type === "test") return "测试用例";
    if (entry.type === "argument") return "论证 + 决策";
    if (entry.section === "G") return "全局控制";
    if (entry.section === "P") return "执行计划";
    return label(ENTRY_TYPE_LABELS, entry.type);
  }

  function isExecutionEntry(entry) {
    return ["task", "argument", "test"].includes(entry.type);
  }

  function entryStatusLabel(entry) {
    return isExecutionEntry(entry)
      ? label(EXECUTION_STATUS_LABELS, entry.status)
      : label(STATUS_LABELS, entry.status);
  }

  function generatedCode(entry) {
    return entry.code || "";
  }

  function codeBadge(entry, className) {
    const code = generatedCode(entry);
    const badge = node("span", className);
    const parts = code.match(/[GSAT]\d+|\.\d+|\./g) || [code];
    let tone = "";
    for (const part of parts) {
      const semantic = /^[GSAT]\d+$/.test(part);
      if (semantic) tone = part[0].toLowerCase();
      const segmentClass =
        part === "."
          ? "code-separator"
          : tone
            ? `code-segment code-${tone}`
            : "code-segment code-index";
      badge.append(node("span", segmentClass, part));
    }
    return badge;
  }

  function node(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }

  const DIAGRAM_NAMESPACE = "agent.diagram";
  const DIAGRAM_MAX_NODES = 32;
  const DIAGRAM_MAX_EDGES = 64;
  const DIAGRAM_TONES = new Set([
    "neutral",
    "input",
    "process",
    "decision",
    "output",
    "warning",
  ]);
  let diagramRenderCount = 0;

  function svgNode(tag, attributes = {}, text) {
    const element = document.createElementNS(
      "http://www.w3.org/2000/svg",
      tag,
    );
    for (const [name, value] of Object.entries(attributes)) {
      if (value !== undefined && value !== null) {
        element.setAttribute(name, String(value));
      }
    }
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function diagramText(value, maxLength) {
    if (typeof value !== "string") return "";
    const normalized = value
      .replace(/\r\n?/g, "\n")
      .split("\n")
      .map((line) => line.replace(/\s+/g, " ").trim())
      .filter(Boolean)
      .join("\n");
    return normalized.length > maxLength
      ? `${normalized.slice(0, maxLength - 1)}…`
      : normalized;
  }

  function wrapDiagramText(value, maxUnits, maxLines) {
    const source = typeof value === "string" ? value.trim() : "";
    if (!source) return [];
    const allLines = [];
    for (const paragraph of source.split(/\r?\n/)) {
      let line = "";
      let units = 0;
      for (const char of [...paragraph.trim()]) {
        const charUnits = diagramWidth(char);
        if (line && units + charUnits > maxUnits) {
          allLines.push(line);
          line = "";
          units = 0;
          if (allLines.length > maxLines) break;
        }
        line += char;
        units += charUnits;
      }
      if (line) allLines.push(line);
      if (allLines.length > maxLines) break;
    }
    const lines = allLines.slice(0, maxLines);
    if (allLines.length > maxLines && lines.length) {
      const last = [...lines[lines.length - 1]];
      lines[lines.length - 1] = `${last.slice(0, Math.max(0, last.length - 1)).join("")}…`;
    }
    return lines;
  }

  function diagramWidth(textValue) {
    return [...String(textValue || "")].reduce(
      (total, char) => total + (char.codePointAt(0) > 0x2e7f ? 2 : 1),
      0,
    );
  }

  function normalizeDiagram(packageValue) {
    if (
      !packageValue ||
      typeof packageValue !== "object" ||
      packageValue.schema_version !== 1 ||
      !packageValue.payload ||
      typeof packageValue.payload !== "object"
    ) {
      return null;
    }
    const payload = packageValue.payload;
    const rawNodes = Array.isArray(payload.nodes)
      ? payload.nodes.slice(0, DIAGRAM_MAX_NODES)
      : [];
    const nodes = [];
    const nodeIds = new Set();
    for (const raw of rawNodes) {
      if (!raw || typeof raw !== "object") continue;
      const id = diagramText(raw.id, 48);
      const title = diagramText(raw.title, 48);
      if (!/^[A-Za-z0-9_-]+$/.test(id) || !title || nodeIds.has(id)) {
        continue;
      }
      const column = Number.isInteger(raw.column) ? raw.column : 0;
      const row = Number.isInteger(raw.row) ? raw.row : nodes.length;
      if (column < 0 || column > 5 || row < 0 || row > 15) continue;
      nodeIds.add(id);
      nodes.push({
        id,
        title,
        detail: diagramText(raw.detail, 160),
        column,
        row,
        tone: DIAGRAM_TONES.has(raw.tone) ? raw.tone : "neutral",
      });
    }
    if (!nodes.length) return null;
    const columns = Math.max(...nodes.map((item) => item.column)) + 1;
    const rows = Math.max(...nodes.map((item) => item.row)) + 1;
    const edges = [];
    const rawEdges = Array.isArray(payload.edges)
      ? payload.edges.slice(0, DIAGRAM_MAX_EDGES)
      : [];
    for (const raw of rawEdges) {
      if (!raw || typeof raw !== "object") continue;
      if (
        !nodeIds.has(raw.from) ||
        !nodeIds.has(raw.to) ||
        raw.from === raw.to
      ) {
        continue;
      }
      edges.push({
        from: raw.from,
        to: raw.to,
        label: diagramText(raw.label, 36),
        style: raw.style === "dashed" ? "dashed" : "solid",
      });
    }
    return {
      title: diagramText(payload.title, 100) || "流程图",
      description: diagramText(payload.description, 240),
      nodes,
      edges,
      columns,
      rows,
    };
  }

  function buildDiagramSvg(diagram) {
    const nodeWidth = 196;
    const nodeHeight = 88;
    // Keep enough gutter for edge labels and branching curves.
    const columnGap = 128;
    const rowGap = 44;
    const paddingX = 20;
    const paddingTop = 56;
    const paddingBottom = 26;
    const width =
      paddingX * 2 +
      diagram.columns * nodeWidth +
      Math.max(0, diagram.columns - 1) * columnGap;
    const height =
      paddingTop +
      diagram.rows * nodeHeight +
      Math.max(0, diagram.rows - 1) * rowGap +
      paddingBottom;
    diagramRenderCount += 1;
    const markerId = `diagram-arrow-${diagramRenderCount}`;
    const svg = svgNode("svg", {
      class: "plan-diagram",
      viewBox: `0 0 ${width} ${height}`,
      role: "img",
      "aria-label": `${diagram.title}流程图`,
      preserveAspectRatio: "xMidYMid meet",
    });

    const defs = svgNode("defs");
    const marker = svgNode("marker", {
      id: markerId,
      viewBox: "0 0 10 10",
      refX: 8.5,
      refY: 5,
      markerWidth: 8,
      markerHeight: 8,
      orient: "auto-start-reverse",
    });
    marker.append(
      svgNode("path", { d: "M 0 0 L 10 5 L 0 10 z", class: "plan-diagram-arrow" }),
    );
    defs.append(marker);
    svg.append(defs);
    svg.append(
      svgNode(
        "text",
        { x: paddingX, y: 31, class: "plan-diagram-title" },
        diagram.title,
      ),
    );

    const positions = new Map();
    for (const item of diagram.nodes) {
      positions.set(item.id, {
        ...item,
        x: paddingX + item.column * (nodeWidth + columnGap),
        y: paddingTop + item.row * (nodeHeight + rowGap),
        width: nodeWidth,
        height: nodeHeight,
      });
    }

    const edgeLayer = svgNode("g", { class: "plan-diagram-edges" });
    const routes = [];
    const ports = new Map();
    for (const edge of diagram.edges) {
      const from = positions.get(edge.from);
      const to = positions.get(edge.to);
      if (!from || !to) continue;
      const fromCenterX = from.x + from.width / 2;
      const fromCenterY = from.y + from.height / 2;
      const toCenterX = to.x + to.width / 2;
      const toCenterY = to.y + to.height / 2;
      const dx = toCenterX - fromCenterX;
      const dy = toCenterY - fromCenterY;
      const horizontal =
        from.column !== to.column && Math.abs(dx) >= Math.abs(dy) * 1.15;
      const movingRight = dx >= 0;
      const movingDown = dy >= 0;
      const route = {
        edge,
        horizontal,
        fromPoint: null,
        toPoint: null,
      };
      routes.push(route);
      // Spread multiple arrows across each node side so ports stay distinct.
      const connections = horizontal
        ? [
            [from, movingRight ? "right" : "left", "fromPoint", toCenterY],
            [to, movingRight ? "left" : "right", "toPoint", fromCenterY],
          ]
        : [
            [from, movingDown ? "bottom" : "top", "fromPoint", toCenterX],
            [to, movingDown ? "top" : "bottom", "toPoint", fromCenterX],
          ];
      for (const [node, side, pointKey, order] of connections) {
        const key = `${node.id}:${side}`;
        if (!ports.has(key)) ports.set(key, []);
        ports.get(key).push({ route, pointKey, node, side, order });
      }
    }
    for (const entries of ports.values()) {
      entries.sort((a, b) => a.order - b.order);
      const { node, side } = entries[0];
      const verticalSide = side === "left" || side === "right";
      const dimension = verticalSide ? node.height : node.width;
      const step =
        entries.length > 1
          ? Math.min(18, (dimension - 32) / (entries.length - 1))
          : 0;
      entries.forEach((entry, index) => {
        const offset = (index - (entries.length - 1) / 2) * step;
        entry.route[entry.pointKey] = verticalSide
          ? {
              x: side === "left" ? node.x : node.x + node.width,
              y: node.y + node.height / 2 + offset,
            }
          : {
              x: node.x + node.width / 2 + offset,
              y: side === "top" ? node.y : node.y + node.height,
            };
      });
    }
    for (const { edge, horizontal, fromPoint, toPoint } of routes) {
      const { x: x1, y: y1 } = fromPoint;
      const { x: x2, y: y2 } = toPoint;
      const middleX = (x1 + x2) / 2;
      const middleY = (y1 + y2) / 2;
      const pathData = horizontal
        ? `M ${x1} ${y1} C ${middleX} ${y1}, ${middleX} ${y2}, ${x2} ${y2}`
        : `M ${x1} ${y1} C ${x1} ${middleY}, ${x2} ${middleY}, ${x2} ${y2}`;
      edgeLayer.append(
        svgNode("path", {
          d: pathData,
          class: `plan-diagram-edge-path${edge.style === "dashed" ? " is-dashed" : ""}`,
          "marker-end": `url(#${markerId})`,
        }),
      );
      if (edge.label) {
        const labelWidth = Math.max(34, diagramWidth(edge.label) * 6.2 + 14);
        edgeLayer.append(
          svgNode("rect", {
            x: middleX - labelWidth / 2,
            y: middleY - 10,
            width: labelWidth,
            height: 20,
            rx: 10,
            class: "plan-diagram-edge-label-bg",
          }),
          svgNode(
            "text",
            {
              x: middleX,
              y: middleY + 4,
              "text-anchor": "middle",
              class: "plan-diagram-edge-label",
            },
            edge.label,
          ),
        );
      }
    }
    svg.append(edgeLayer);

    const nodeLayer = svgNode("g", { class: "plan-diagram-nodes" });
    for (const item of positions.values()) {
      const group = svgNode("g", {
        class: `plan-diagram-node tone-${item.tone}`,
        "data-node-id": item.id,
      });
      group.append(
        svgNode("rect", {
          x: item.x,
          y: item.y,
          width: item.width,
          height: item.height,
          rx: 12,
          class: "plan-diagram-node-box",
        }),
      );
      const titleLines = wrapDiagramText(item.title, 22, 1);
      titleLines.forEach((line, index) => {
        group.append(
          svgNode(
            "text",
            {
              x: item.x + 14,
              y: item.y + 24 + index * 17,
              class: "plan-diagram-node-title",
            },
            line,
          ),
        );
      });
      const detailLines = wrapDiagramText(item.detail, 28, 2);
      const detailStart = item.y + 49;
      detailLines.forEach((line, index) => {
        group.append(
          svgNode(
            "text",
            {
              x: item.x + 14,
              y: detailStart + index * 16,
              class: "plan-diagram-node-detail",
            },
            line,
          ),
        );
      });
      nodeLayer.append(group);
    }
    svg.append(nodeLayer);
    return svg;
  }

  function renderEntryDiagram(entry) {
    const diagram = normalizeDiagram(
      entry.content.extensions?.[DIAGRAM_NAMESPACE],
    );
    if (!diagram) return null;
    const panel = node("section", "entry-diagram");
    const header = node("div", "entry-diagram-header");
    const heading = node("div");
    heading.append(node("span", "entry-diagram-kicker", "固化流程图"));
    heading.append(node("h4", "", diagram.title));
    header.append(heading);
    if (diagram.description) {
      header.append(node("p", "", diagram.description));
    }
    const viewport = node("div", "entry-diagram-viewport");
    viewport.append(buildDiagramSvg(diagram));
    panel.append(header, viewport);
    return panel;
  }

  function locateFocusIcon() {
    const namespace = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(namespace, "svg");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    const circle = document.createElementNS(namespace, "circle");
    circle.setAttribute("cx", "8");
    circle.setAttribute("cy", "8");
    circle.setAttribute("r", "3");
    const path = document.createElementNS(namespace, "path");
    path.setAttribute("d", "M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2");
    svg.append(circle, path);
    return svg;
  }

  function refLink(ref, className = "") {
    if (!ref) return node("span", "muted", "根节点");
    const button = node("button", `ref-link ${className}`.trim(), ref);
    button.type = "button";
    button.title = `跳转到 ${ref}`;
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      void activateRef(ref);
    });
    return button;
  }

  function isPlanListRef(value) {
    return /^(SPC|STG|TOP|ENT):/.test(String(value || ""));
  }

  function referenceStamp(ref) {
    if (isPlanListRef(ref)) {
      return refLink(ref, "reference-stamp");
    }
    if (/^https?:\/\//i.test(ref)) {
      const link = node("a", "reference-stamp", ref);
      link.href = ref;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      return link;
    }
    return node("span", "reference-stamp", ref);
  }

  function renderReferenceGroup(title, refs, emptyText) {
    const group = node("section", "reference-group");
    group.append(node("h5", "", title));
    if (!refs?.length) {
      group.append(node("p", "reference-empty", emptyText));
      return group;
    }
    const list = node("ul", "reference-list");
    for (const ref of refs) {
      const item = node("li");
      item.append(referenceStamp(ref));
      list.append(item);
    }
    group.append(list);
    return group;
  }

  function startLifecycle() {
    if (state.lifecycle || typeof EventSource !== "function") return;
    state.lifecycle = new EventSource(
      `${API}/lifecycle?client_id=${encodeURIComponent(lifecycleClientId)}`,
    );
    state.lifecycle.onopen = () => setConnectionState("已连接", "connected");
    state.lifecycle.onerror = () => setConnectionState("重连中", "busy");
    window.addEventListener("pagehide", (event) => {
      if (event.persisted) return;
      const closeUrl =
        `${API}/lifecycle/close?client_id=${encodeURIComponent(lifecycleClientId)}`;
      if (navigator.sendBeacon) {
        navigator.sendBeacon(closeUrl, "");
      } else {
        fetch(closeUrl, { method: "POST", keepalive: true }).catch(() => {});
      }
      state.lifecycle?.close();
      state.lifecycle = null;
    });
  }

  function setConnectionState(text, kind) {
    el.connectionStatus.textContent = text;
    el.connectionLight.classList.toggle("is-connected", kind === "connected");
    el.connectionLight.classList.toggle("is-busy", kind === "busy");
    el.connectionLight.classList.toggle("is-error", kind === "error");
  }

  function showToast(message, isError = false) {
    el.toast.textContent = message;
    el.toast.className = `toast is-visible${isError ? " is-error" : ""}`;
    window.clearTimeout(showToast.timer);
    showToast.timer = window.setTimeout(() => {
      el.toast.className = "toast";
    }, 2600);
  }

  function statusLine(message, isError = false) {
    el.treeStatus.textContent = message;
    el.treeStatus.classList.toggle("is-error", isError);
  }

  function setRevision(value) {
    state.revision = value;
    el.revision.textContent = value == null ? "修订 -" : `修订 ${value}`;
  }

  async function initialize() {
    if (!("showDirectoryPicker" in window)) {
      el.pickWorkspace.disabled = true;
      el.pickWorkspace.title = "当前浏览器不支持本地目录选择";
    }
    try {
      await loadHub();
      await loadWorkspace();
      startPolling();
    } catch (error) {
      setConnectionState("连接异常", "error");
      statusLine(error.message, true);
      showToast(error.message, true);
    }
  }

  async function loadHub() {
    const payload = await api("/hub/state");
    state.hub = payload.data;
    renderWorkspacePicker();
  }

  function renderWorkspacePicker() {
    if (!state.hub?.current || !Array.isArray(state.hub.recent)) return;
    const items = [
      state.hub.current,
      ...state.hub.recent.filter((item) => item.path !== state.hub.current.path),
    ];
    renderRecentWorkspaces(items);
    el.contextProjectName.textContent = state.hub.current.name;
    el.contextWorkspacePath.textContent = state.hub.current.path;
    el.contextWorkspacePath.title = state.hub.current.path;
    renderStartupNotice(state.hub.notice);
  }

  function renderStartupNotice(notice) {
    if (!notice) {
      el.startupNotice.hidden = true;
      return;
    }
    el.startupNoticeTitle.textContent = notice.title || "原工程无法载入";
    el.startupNoticeMessage.textContent =
      notice.message || "请选择其他工程继续。";
    el.startupNoticePath.textContent = notice.requested_path || "";
    el.startupNotice.hidden = false;
  }

  function renderRecentWorkspaces(items) {
    el.recentWorkspacesList.replaceChildren();
    el.recentWorkspacesCount.textContent = String(items.length);
    for (const item of items) {
      const isCurrent = item.path === state.hub.current.path;
      const row = node(
        "div",
        `recent-workspace-item${isCurrent ? " is-current" : ""}`,
      );
      const openButton = node("button", "recent-workspace-open");
      openButton.type = "button";
      openButton.title = `打开 ${item.path}`;
      openButton.append(
        node("strong", "recent-workspace-name", item.name),
        node("code", "recent-workspace-path", item.path),
      );
      if (item.last_opened_at) {
        openButton.append(
          node(
            "span",
            "recent-workspace-time",
            `最近打开 ${formatTime(item.last_opened_at)}`,
          ),
        );
      }
      openButton.addEventListener("click", () => void openWorkspace(item.path));
      row.append(openButton);
      if (isCurrent) {
        row.append(node("span", "recent-workspace-current", "当前"));
      } else {
        const remove = node("button", "recent-workspace-remove", "删除");
        remove.type = "button";
        remove.title = `从近期工程中移除 ${item.path}`;
        remove.addEventListener("click", (event) => {
          event.stopPropagation();
          void removeRecentWorkspace(item, remove);
        });
        row.append(remove);
      }
      el.recentWorkspacesList.append(row);
    }
  }

  async function loadWorkspace() {
    resetSearch();
    state.space = null;
    state.spaces = [];
    state.topics = [];
    state.topicTrees.clear();
    state.selectedTopicId = null;
    state.selectedEntryId = null;
    state.selectedStageId = null;
    setRevision(null);
    el.spaceTitle.textContent = "请选择计划空间";
    el.contextSpaceName.textContent = "请选择计划空间";
    el.contextSpaceMeta.textContent = "等待载入";
    el.itemCount.textContent = "";
    renderSpaces();
    renderTopics([]);
    renderEmpty("请选择计划空间", "每个空间包含一个或多个固定 C/G/P 主题。");

    const workspace = await api("/workspace");
    state.workspace = workspace.data;
    el.workspaceId.textContent = workspace.data.id;
    const list = await api("/spaces?include_archived=1");
    state.spaces = list.data.spaces;
    renderSpaces();
    if (state.spaces.length) {
      const focusId = workspace.data.focus?.space_id;
      const selected =
        state.spaces.find((space) => space.id === focusId) || state.spaces[0];
      await selectSpace(selected.id);
    } else {
      statusLine("当前工程还没有计划空间。");
    }
  }

  async function openWorkspace(path) {
    if (!path) return;
    if (path === state.hub?.current.path) {
      await loadWorkspace();
      return;
    }
    try {
      const payload = await api("/hub/select", {
        method: "POST",
        body: JSON.stringify({ path }),
      });
      state.hub = payload.data;
      renderWorkspacePicker();
      if (state.hub.notice) {
        statusLine(state.hub.notice.message, true);
        showToast("工程打开失败，请查看顶部提示。", true);
        return;
      }
      await loadWorkspace();
      showToast(`已切换到 ${state.hub.current.name}`);
    } catch (error) {
      showWorkspaceOpenError(path, error);
    }
  }

  function showWorkspaceOpenError(path, error) {
    state.hub = {
      ...(state.hub || {}),
      notice: {
        kind: "workspace_open_failed",
        title: "工程无法打开",
        message: `${error.message || error}。当前页面保持可用，请选择其他工程。`,
        requested_path: path || "所选目录",
        error_code: "workspace.open_failed",
      },
    };
    renderStartupNotice(state.hub.notice);
    renderWorkspacePicker();
    statusLine(error.message || String(error), true);
    showToast("工程打开失败，请查看顶部提示。", true);
  }

  async function removeRecentWorkspace(item, button) {
    const confirmed = window.confirm(
      `从近期工程中移除“${item.name}”？\n不会删除工程文件。`,
    );
    if (!confirmed) return;
    button.disabled = true;
    try {
      const payload = await api("/hub/recent/remove", {
        method: "POST",
        body: JSON.stringify({ path: item.path }),
      });
      state.hub = payload.data;
      renderWorkspacePicker();
      showToast(`已从近期工程移除 ${item.name}`);
    } catch (error) {
      showToast(error.message, true);
    } finally {
      button.disabled = false;
    }
  }

  async function pickWorkspace() {
    if (!("showDirectoryPicker" in window)) {
      showToast("当前浏览器不支持选择本地目录。", true);
      return;
    }
    el.pickWorkspace.disabled = true;
    let directoryHandle = null;
    let workspacePath = "";
    statusLine("请选择包含 .planlist 的工程目录…");
    try {
      directoryHandle = await window.showDirectoryPicker({
        id: "planlist-workspace",
        mode: "read",
      });
      workspacePath = await readWorkspaceLocator(directoryHandle);
      const payload = await api("/hub/select", {
        method: "POST",
        body: JSON.stringify({ path: workspacePath }),
      });
      state.hub = payload.data;
      renderWorkspacePicker();
      if (state.hub.notice) {
        statusLine(state.hub.notice.message, true);
        showToast("工程打开失败，请查看顶部提示。", true);
        return;
      }
      await loadWorkspace();
      showToast(`已切换到 ${state.hub.current.name}`);
    } catch (error) {
      if (error?.name === "AbortError") {
        statusLine("已取消选择工程");
        return;
      }
      showWorkspaceOpenError(
        workspacePath || directoryHandle?.name || "所选目录",
        error,
      );
    } finally {
      el.pickWorkspace.disabled = false;
    }
  }

  async function initializeWorkspace() {
    el.initializeWorkspace.disabled = true;
    statusLine("请选择要创建标准 .planlist 的工程文件夹…");
    try {
      const payload = await api("/hub/initialize", {
        method: "POST",
        body: "{}",
      });
      state.hub = payload.data;
      renderWorkspacePicker();
      if (state.hub.cancelled) {
        statusLine("已取消初始化工程");
        return;
      }
      if (state.hub.notice) {
        statusLine(state.hub.notice.message, true);
        showToast("工程初始化失败，请查看顶部提示。", true);
        return;
      }
      await loadWorkspace();
      showToast(`已创建并打开 ${state.hub.current.name}`);
    } catch (error) {
      showWorkspaceOpenError("所选文件夹", error);
    } finally {
      el.initializeWorkspace.disabled = false;
    }
  }

  async function readWorkspaceLocator(directoryHandle) {
    let planlistHandle = directoryHandle;
    if (directoryHandle.name !== ".planlist") {
      try {
        planlistHandle = await directoryHandle.getDirectoryHandle(".planlist");
      } catch {
        throw new Error("所选目录不包含 .planlist。");
      }
    }
    let locatorFile;
    try {
      const locatorHandle = await planlistHandle.getFileHandle("workspace.json");
      locatorFile = await locatorHandle.getFile();
    } catch {
      throw new Error("所选目录缺少 .planlist/workspace.json 定位文件。");
    }
    let locator;
    try {
      locator = JSON.parse(await locatorFile.text());
    } catch {
      throw new Error("PlanList 工作区定位文件格式无效。");
    }
    if (typeof locator.workspace_path !== "string" || !locator.workspace_path) {
      throw new Error("PlanList 工作区定位文件缺少 workspace_path。");
    }
    return locator.workspace_path;
  }

  function renderSpaces() {
    const groups = { active: [], archived: [] };
    for (const space of state.spaces) {
      const archived =
        space.status === "archived" ||
        /^归档\s*[·:：-]/.test(space.name);
      groups[archived ? "archived" : "active"].push(space);
    }
    renderSpaceGroup(el.activeSpaceList, el.activeSpacesEmpty, groups.active);
    renderSpaceGroup(el.archivedSpaceList, el.archivedSpacesEmpty, groups.archived);
    el.spaceCount.textContent = String(state.spaces.length);
    el.activeSpaceCount.textContent = String(groups.active.length);
    el.archivedSpaceCount.textContent = String(groups.archived.length);
  }

  function renderSpaceGroup(list, empty, spaces) {
    list.replaceChildren();
    empty.hidden = spaces.length > 0;
    for (const space of spaces) {
      const button = node("button", "space-button");
      button.type = "button";
      button.dataset.spaceId = space.id;
      button.classList.toggle("is-active", space.id === state.space?.id);
      const displayName = space.name.replace(/^(活跃|归档)\s*[·:：-]\s*/, "");
      button.append(node("span", "space-name", displayName));
      const sub = node("span", "space-sub");
      sub.append(
        node("span", "", `${space.topic_count} 主题 · ${space.entry_count} 条`),
        node("span", "", space.ref),
      );
      button.append(sub);
      button.addEventListener("click", () => selectSpace(space.id));
      list.append(button);
    }
  }

  async function selectSpace(spaceId) {
    state.focusLocateToken += 1;
    resetSearch();
    try {
      state.selectedTopicId = null;
      state.selectedEntryId = null;
      state.selectedStageId = null;
      state.topicTrees.clear();
      state.view = "entry";
      syncTabs();
      const [spacePayload, topicsPayload, stagesPayload] = await Promise.all([
        api(`/spaces/${encodeURIComponent(spaceId)}`),
        api(`/spaces/${encodeURIComponent(spaceId)}/topics?include_archived=1`),
        api(`/spaces/${encodeURIComponent(spaceId)}/stages`),
      ]);
      state.space = spacePayload.data.space;
      state.topics = topicsPayload.data.topics;
      state.space.stagesLive = stagesPayload.data.stages;
      setRevision(state.space.revision);
      el.spaceTitle.textContent = state.space.name;
      el.contextSpaceName.textContent = state.space.name;
      el.contextSpaceMeta.textContent =
        `${state.space.topic_count} 个主题 · ${state.space.entry_count} 条记忆 · 修订 ${state.space.revision}`;
      el.itemCount.textContent = `${state.space.entry_count} 条`;
      renderSpaces();
      renderTopics(state.topics);
      renderEmpty(
        "请选择主题或条目",
        "主题固定包含 C、G、P 三个区域；argument 和 test 作为 G/P 子条目声明归属。",
      );
      const activeTopics = state.topics.filter((topic) => !topic.archived_at);
      if (activeTopics.length) {
        await openTopic(activeTopics[0].id, null, { expand: true, quiet: true });
      } else {
        renderEmpty(
          "当前阶段没有活跃主题",
          state.topics.length
            ? "旧主题已封存。请新建 Topic，或显式恢复一个旧主题后继续。"
            : "当前阶段还没有 Topic。请通过 Agent API 新建 Topic。",
        );
      }
      statusLine(`当前快照修订：${state.revision}`);
    } catch (error) {
      statusLine(error.message, true);
      showToast(error.message, true);
    }
  }

  function renderTopics(topics) {
    el.tree.replaceChildren();
    if (!topics.length) {
      el.tree.append(node("p", "muted", "当前计划空间没有主题。"));
      updateTreeToolbar();
      return;
    }
    const activeTopics = topics.filter((topic) => !topic.archived_at);
    const sealedTopics = topics.filter((topic) => Boolean(topic.archived_at));
    const activeGroup = node("section", "topic-directory active-topic-directory");
    const activeHeading = node("div", "topic-directory-heading");
    activeHeading.append(
      node("strong", "", "活跃主题"),
      node("span", "group-count", String(activeTopics.length)),
    );
    activeGroup.append(activeHeading);
    if (activeTopics.length) {
      for (const topic of activeTopics) {
        activeGroup.append(renderTopicNode(topic));
      }
    } else {
      activeGroup.append(
        node("p", "group-empty", "当前阶段没有活跃主题。"),
      );
    }
    el.tree.append(activeGroup);
    if (sealedTopics.length) {
      const sealedGroup = document.createElement("details");
      sealedGroup.className = "topic-archive-group";
      sealedGroup.dataset.topicGroup = "sealed";
      const summary = node("summary", "topic-archive-summary");
      summary.append(
        node("strong", "", "已封存主题"),
        node("span", "group-count", String(sealedTopics.length)),
      );
      const sealedList = node("div", "topic-archive-list");
      for (const topic of sealedTopics) {
        sealedList.append(renderTopicNode(topic));
      }
      sealedGroup.append(summary, sealedList);
      el.tree.append(sealedGroup);
    }
    updateTreeToolbar();
  }

  function renderTopicNode(topic) {
    const sealed = Boolean(topic.archived_at);
    const group = node("div", `topic-group${sealed ? " is-sealed-topic" : ""}`);
    group.dataset.topicId = topic.id;
    group.dataset.topicTitle = topic.title;
    const row = node("div", "tree-row topic-row");
    row.dataset.topicId = topic.id;
    const toggle = node("button", "tree-toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-label", "展开或收起固定主题区域");
    const button = node("button", "tree-item");
    button.type = "button";
    button.append(
      node("span", "tree-item-title", topic.title),
      node("span", "tree-item-ref", topic.ref),
      node(
        "span",
        "tree-item-meta",
        sealed
          ? `${topic.entry_count} 条 · 已封存`
          : `${topic.entry_count} 条 · ${label(STATUS_LABELS, topic.status)}`,
      ),
    );
    const badge = node(
      "span",
      `kind topic-kind${sealed ? " topic-sealed-kind" : ""}`,
      sealed ? "已封存" : "主题",
    );
    const focusButton = node("button", "topic-focus-locate");
    focusButton.type = "button";
    focusButton.dataset.loading = "false";
    focusButton.append(
      locateFocusIcon(),
      node("span", "topic-focus-label", "定位焦点"),
    );
    focusButton.addEventListener("click", (event) => {
      event.stopPropagation();
      void locateTopicFocus(topic.id, focusButton);
    });
    updateTopicFocusButton(focusButton, topic.id, topic.title);
    const actions = node("span", "tree-badges topic-row-actions");
    actions.append(focusButton, badge);
    const children = node("div", "tree-children topic-sections");
    children.hidden = true;
    const childrenId = `topic-sections-${topic.id}`;
    toggle.setAttribute("aria-controls", childrenId);
    button.setAttribute("aria-controls", childrenId);
    button.setAttribute("aria-expanded", "false");
    children.id = childrenId;
    row.addEventListener("click", (event) => {
      if (event.target.closest(".tree-toggle, .topic-focus-locate")) return;
      state.focusLocateToken += 1;
      void openTopic(topic.id, row, { expand: true });
    });
    toggle.addEventListener("click", (event) => {
      event.stopPropagation();
      state.focusLocateToken += 1;
      void openTopic(topic.id, row, { expand: null });
    });
    row.append(toggle, button, actions);
    group.append(row, children);
    return group;
  }

  async function openTopic(topicId, row, { expand = true, quiet = false } = {}) {
    state.selectedTopicId = topicId;
    state.selectedEntryId = null;
    state.view = "entry";
    syncTabs();
    if (row) markSelected(row);
    try {
      const tree = await loadTopicTree(topicId);
      const group = el.tree.querySelector(
        `.topic-group[data-topic-id="${cssEscape(topicId)}"]`,
      );
      if (!group) return;
      const toggle = group.querySelector(".tree-toggle");
      const button = group.querySelector(".tree-item");
      const children = group.querySelector(".topic-sections");
      const expanded = toggle.getAttribute("aria-expanded") === "true";
      const shouldExpand = expand === null ? !expanded : expand;
      setExpanded(toggle, button, children, shouldExpand);
      renderTopicDetail(tree.topic, tree.sections);
      if (!quiet) statusLine(`当前主题：${tree.topic.title} · 修订 ${tree.revision}`);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  async function loadTopicTree(topicId) {
    if (state.topicTrees.has(topicId)) {
      const cached = state.topicTrees.get(topicId);
      populateTopicTree(topicId, cached);
      return cached;
    }
    const payload = await api(
      `/topics/${encodeURIComponent(topicId)}/tree?depth=12`,
    );
    const tree = payload.data;
    state.topicTrees.set(topicId, tree);
    populateTopicTree(topicId, tree);
    return tree;
  }

  function populateTopicTree(topicId, tree) {
    const group = el.tree.querySelector(
      `.topic-group[data-topic-id="${cssEscape(topicId)}"]`,
    );
    if (!group) return;
    updateTopicFocusButton(
      group.querySelector(":scope > .topic-row .topic-focus-locate"),
      topicId,
      tree.topic?.title,
    );
    const container = group.querySelector(".topic-sections");
    if (container.dataset.loaded === "true") return;
    const focusEntryId =
      tree.sections.find((section) => section.section === "C")?.focus?.entry_id ||
      null;
    container.replaceChildren(
      ...tree.sections.map((section) =>
        renderSectionNode(section, focusEntryId),
      ),
    );
    container.dataset.loaded = "true";
    updateTreeToolbar();
  }

  function renderSectionNode(section, focusEntryId = null) {
    const group = node("div", "section-group");
    group.dataset.section = section.section;
    const row = node("div", "tree-row section-row");
    const toggle = node("button", "tree-toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-label", `展开或收起${section.title}`);
    const button = node("button", "tree-item section-item");
    button.type = "button";
    button.append(
      node("span", "tree-item-title", section.title),
      node("span", "tree-item-meta", `${section.entry_count} 条 · ${section.purpose}`),
    );
    const badges = node("span", "tree-badges");
    if (section.focus) {
      const focusBadge = node("span", "focus-badge");
      focusBadge.append(node("span", "focus-mark", "◆"));
      if (section.focus.code) {
        focusBadge.append(
          codeBadge(section.focus, "focus-badge-code"),
        );
      } else {
        focusBadge.append(node("span", "", "焦点"));
      }
      focusBadge.title = `当前焦点：${section.focus.title}`;
      badges.append(focusBadge);
    }
    badges.append(
      node("span", `kind role-${section.section}`, section.section),
    );
    const children = node("div", "tree-children section-entries");
    children.hidden = true;
    const childrenId = `section-entries-${section.id}`;
    toggle.setAttribute("aria-controls", childrenId);
    button.setAttribute("aria-controls", childrenId);
    button.setAttribute("aria-expanded", "false");
    children.id = childrenId;
    if (section.entries.length) {
      children.replaceChildren(
        ...section.entries.map((entry) =>
          renderEntryNode(entry, focusEntryId),
        ),
      );
    } else {
      children.append(node("p", "muted section-empty", "此区域尚无条目。"));
    }
    row.addEventListener("click", (event) => {
      if (event.target.closest(".tree-toggle")) return;
      setExpanded(
        toggle,
        button,
        children,
        toggle.getAttribute("aria-expanded") !== "true",
      );
      renderSectionDetail(section);
    });
    toggle.addEventListener("click", (event) => {
      event.stopPropagation();
      setExpanded(
        toggle,
        button,
        children,
        toggle.getAttribute("aria-expanded") !== "true",
      );
    });
    row.append(toggle, button, badges);
    group.append(row, children);
    return group;
  }

  function renderEntryNode(entry, focusEntryId = null) {
    const group = node("div", "tree-group entry-group");
    group.dataset.entryId = entry.id;
    const row = node("div", "tree-row entry-row");
    row.dataset.entryId = entry.id;
    if (focusEntryId && entry.id === focusEntryId) {
      row.classList.add("is-focus-target");
      group.classList.add("is-focus-target");
    }
    const toggle = node("button", "tree-toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", "false");
    toggle.disabled = !entry.has_children;
    toggle.setAttribute("aria-label", entry.has_children ? "展开或收起子条目" : "");
    const button = node("button", "tree-item");
    button.type = "button";
    const code = generatedCode(entry);
    const executionEntry = isExecutionEntry(entry);
    if (code) {
      button.append(codeBadge(entry, "plan-code"));
    }
    button.append(
      node("span", "tree-item-title", entry.title),
      node("span", "tree-item-ref", entry.ref),
      node(
        "span",
        "tree-item-meta",
        executionEntry
          ? entryTypeLabel(entry)
          : `${entryTypeLabel(entry)} · ${entryStatusLabel(entry)}`,
      ),
    );
    const children = node("div", "tree-children");
    children.hidden = true;
    if (entry.has_children) {
      const childrenId = `entry-children-${entry.id}`;
      toggle.setAttribute("aria-controls", childrenId);
      button.setAttribute("aria-controls", childrenId);
      button.setAttribute("aria-expanded", "false");
      children.id = childrenId;
      children.replaceChildren(
        ...entry.children.map((child) =>
          renderEntryNode(child, focusEntryId),
        ),
      );
    }
    row.addEventListener("click", (event) => {
      if (event.target.closest(".tree-toggle")) return;
      state.focusLocateToken += 1;
      void openEntry(entry.id, row);
      if (entry.has_children) {
        setExpanded(
          toggle,
          button,
          children,
          toggle.getAttribute("aria-expanded") !== "true",
        );
      }
    });
    toggle.addEventListener("click", (event) => {
      event.stopPropagation();
      if (!entry.has_children) return;
      setExpanded(
        toggle,
        button,
        children,
        toggle.getAttribute("aria-expanded") !== "true",
      );
    });
    const badges = node("span", "tree-badges");
    if (focusEntryId && entry.id === focusEntryId) {
      badges.append(node("span", "focus-badge", "◆ 焦点"));
    }
    if (executionEntry) {
      badges.append(
        node(
          "span",
          `execution-status status-${entry.status}`,
          entryStatusLabel(entry),
        ),
      );
    }
    badges.append(
      node("span", `kind role-${entry.section}`, entry.section),
    );
    row.append(toggle, button, badges);
    group.append(row, children);
    return group;
  }

  function setExpanded(
    toggle,
    button,
    children,
    expanded,
    { updateToolbar = true } = {},
  ) {
    toggle.setAttribute("aria-expanded", String(expanded));
    button?.setAttribute("aria-expanded", String(expanded));
    children.hidden = !expanded;
    if (updateToolbar) updateTreeToolbar();
  }

  function treeToggleElements() {
    return [...el.tree.querySelectorAll(".tree-toggle:not(:disabled)")];
  }

  function sectionToggleElements() {
    return [
      ...el.tree.querySelectorAll(
        ".section-group > .section-row > .tree-toggle:not(:disabled)",
      ),
    ];
  }

  function allTopicsLoaded() {
    return (
      state.topics.length > 0 &&
      state.topics.every((topic) => state.topicTrees.has(topic.id))
    );
  }

  function allTreeExpanded() {
    const toggles = treeToggleElements();
    return (
      allTopicsLoaded() &&
      toggles.length > 0 &&
      toggles.every(
        (toggle) => toggle.getAttribute("aria-expanded") === "true",
      )
    );
  }

  function allSectionsExpanded() {
    const toggles = sectionToggleElements();
    return (
      allTopicsLoaded() &&
      toggles.length > 0 &&
      toggles.every(
        (toggle) => toggle.getAttribute("aria-expanded") === "true",
      )
    );
  }

  function topicFocus(tree) {
    return (
      tree?.sections.find((section) => section.section === "C")?.focus || null
    );
  }

  function updateTopicFocusButton(button, topicId, topicTitle = null) {
    if (!button) return;
    const tree = state.topicTrees.get(topicId);
    const focus = topicFocus(tree);
    const title = tree?.topic?.title || topicTitle || "当前主题";
    const loading = button.dataset.loading === "true";
    const loaded = Boolean(tree);
    const label = loading
      ? `正在定位焦点：主题“${title}”`
      : focus
        ? `定位焦点：主题“${title}” · ${focus.code || "当前焦点"} · ${focus.title}`
        : loaded
          ? `未设置焦点：主题“${title}”`
          : `定位焦点：主题“${title}”`;
    button.disabled = loading || (loaded && !focus);
    button.setAttribute("aria-busy", String(loading));
    button.setAttribute("aria-label", label);
    button.title = label;
    button.classList.toggle("has-focus", Boolean(focus));
  }

  function updateTreeToolbar() {
    const allLoaded = allTopicsLoaded();
    const hasTopicTree = Boolean(el.tree.querySelector(".topic-group"));
    const busy = el.treeShortcuts.getAttribute("aria-busy") === "true";
    const expandedTree = allTreeExpanded();
    const sectionToggles = sectionToggleElements();
    const expandedSections =
      allTopicsLoaded() &&
      sectionToggles.length > 0 &&
      sectionToggles.every(
        (toggle) => toggle.getAttribute("aria-expanded") === "true",
      );

    el.treeExpandToggle.setAttribute("aria-pressed", String(expandedTree));
    el.treeExpandLabel.textContent = expandedTree ? "全部收起" : "全部展开";
    el.treeExpandToggle.title = expandedTree
      ? "收起全部主题、分区和条目"
      : "展开全部主题、分区和条目";

    el.treeSectionToggle.setAttribute(
      "aria-pressed",
      String(expandedSections),
    );
    el.treeSectionLabel.textContent = expandedSections
      ? "收起分区"
      : "展开分区";
    el.treeSectionToggle.title = expandedSections
      ? "收起所有分区，保留主题展开"
      : "展开所有分区，不展开条目";

    el.treeExpandToggle.disabled = busy || !hasTopicTree;
    el.treeSectionToggle.disabled = busy || !hasTopicTree;
  }

  function setToggleExpanded(toggle, expanded, updateToolbar = true) {
    if (!toggle || toggle.disabled) return;
    const row = toggle.closest(".tree-row");
    const container = toggle.closest(
      ".topic-group, .section-group, .entry-group",
    );
    const button = row?.querySelector(".tree-item");
    const children = container
      ? [...container.children].find((child) =>
          child.classList.contains("tree-children"),
        )
      : null;
    if (button && children) {
      setExpanded(toggle, button, children, expanded, { updateToolbar });
    }
  }

  async function ensureAllTopicTreesLoaded() {
    await Promise.all(
      state.topics
        .filter((topic) => !state.topicTrees.has(topic.id))
        .map((topic) => loadTopicTree(topic.id)),
    );
  }

  async function withTreeShortcutBusy(action) {
    if (el.treeShortcuts.getAttribute("aria-busy") === "true") return;
    el.treeShortcuts.setAttribute("aria-busy", "true");
    for (const button of el.treeShortcuts.querySelectorAll("button")) {
      button.disabled = true;
    }
    try {
      await action();
    } catch (error) {
      statusLine(error.message || String(error), true);
      showToast(error.message || String(error), true);
    } finally {
      el.treeShortcuts.removeAttribute("aria-busy");
      updateTreeToolbar();
    }
  }

  async function toggleAllTree() {
    const collapse = allTreeExpanded();
    await withTreeShortcutBusy(async () => {
      if (!collapse) await ensureAllTopicTreesLoaded();
      for (const toggle of treeToggleElements()) {
        setToggleExpanded(toggle, !collapse, false);
      }
      statusLine(collapse ? "已收起全部计划条目" : "已展开全部计划条目");
    });
  }

  async function toggleAllSections() {
    const collapse = allSectionsExpanded();
    await withTreeShortcutBusy(async () => {
      if (!collapse) await ensureAllTopicTreesLoaded();
      if (!collapse) {
        for (const topic of el.tree.querySelectorAll(".topic-group")) {
          setToggleExpanded(
            topic.querySelector(":scope > .topic-row > .tree-toggle"),
            true,
            false,
          );
        }
      }
      for (const toggle of sectionToggleElements()) {
        setToggleExpanded(toggle, !collapse, false);
      }
      statusLine(collapse ? "已收起全部固定分区" : "已展开全部固定分区");
    });
  }

  async function locateTopicFocus(topicId, button) {
    const token = ++state.focusLocateToken;
    if (button) {
      button.dataset.loading = "true";
      updateTopicFocusButton(button, topicId);
    }
    try {
      const tree = await loadTopicTree(topicId);
      if (token !== state.focusLocateToken) return;
      const focus = topicFocus(tree);
      const topicTitle = tree.topic.title;
      if (!focus) {
        statusLine(`主题“${topicTitle}”未设置当前焦点`);
        return;
      }
      const group = el.tree.querySelector(
        `.topic-group[data-topic-id="${cssEscape(topicId)}"]`,
      );
      const topicRow = group?.querySelector(":scope > .topic-row");
      await openTopic(topicId, topicRow, { expand: true, quiet: true });
      if (token !== state.focusLocateToken) return;
      revealEntryTree(focus.entry_id);
      const row = group?.querySelector(
        `.entry-group[data-entry-id="${cssEscape(focus.entry_id)}"] > .entry-row`,
      );
      if (!row) {
        throw new Error(`主题“${topicTitle}”的焦点条目未出现在计划树中`);
      }
      await openEntry(focus.entry_id, row);
      if (token !== state.focusLocateToken) return;
      row.scrollIntoView({ block: "center", behavior: "smooth" });
      statusLine(
        `已定位主题“${topicTitle}”焦点：${focus.code || "焦点"} · ${focus.title}`,
      );
    } catch (error) {
      statusLine(error.message || String(error), true);
      showToast(error.message || String(error), true);
    } finally {
      if (button) {
        button.dataset.loading = "false";
        updateTopicFocusButton(button, topicId);
      }
    }
  }

  function markSelected(row) {
    for (const selected of document.querySelectorAll(
      "#tree .tree-row.is-selected, #search-results .tree-row.is-selected",
    )) {
      selected.classList.remove("is-selected");
    }
    row?.classList.add("is-selected");
  }

  async function openEntry(entryId, row) {
    state.selectedEntryId = entryId;
    state.view = "entry";
    syncTabs();
    if (row) markSelected(row);
    try {
      const payload = await api(
        `/entries/${encodeURIComponent(entryId)}`,
      );
      const entry = payload.data.entry;
      if (entry.topic_id) state.selectedTopicId = entry.topic_id;
      renderEntry(entry);
      statusLine(`当前快照修订：${state.revision}`);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  async function activateRef(ref) {
    try {
      const payload = await api(`/refs/resolve?ref=${encodeURIComponent(ref)}`);
      const resource = payload.data.resource;
      if (resource.type === "space") {
        await selectSpace(resource.id);
        return;
      }
      const targetSpaceId = resource.space_id;
      if (state.space?.id !== targetSpaceId) {
        await selectSpace(targetSpaceId);
      }
      if (resource.type === "stage") {
        state.view = "stages";
        syncTabs();
        const stage = (state.space.stagesLive || []).find(
          (item) => item.id === resource.id,
        );
        if (!stage) throw new Error("阶段索引已变化，请刷新后重试");
        selectStage(stage);
        return;
      }
      if (resource.type === "topic") {
        await revealTopic(resource.id);
        return;
      }
      await revealTopic(resource.topic_id);
      const entryId = resource.id;
      revealEntryTree(entryId);
      const row = el.tree.querySelector(
        `.entry-group[data-entry-id="${cssEscape(entryId)}"] > .entry-row`,
      );
      await openEntry(entryId, row);
      row?.scrollIntoView({ block: "center", behavior: "smooth" });
    } catch (error) {
      showToast(error.message, true);
    }
  }

  async function revealTopic(topicId) {
    state.view = "entry";
    syncTabs();
    await openTopic(topicId, null, { expand: true });
    const row = el.tree.querySelector(
      `.topic-group[data-topic-id="${cssEscape(topicId)}"] > .topic-row`,
    );
    markSelected(row);
    row?.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  function revealEntryTree(entryId) {
    const group = el.tree.querySelector(
      `.entry-group[data-entry-id="${cssEscape(entryId)}"]`,
    );
    if (!group) return;
    const section = group.closest(".section-group");
    if (section) {
      const toggle = section.querySelector(":scope > .section-row > .tree-toggle");
      const button = section.querySelector(":scope > .section-row > .tree-item");
      const children = section.querySelector(":scope > .section-entries");
      if (toggle && button && children) {
        setExpanded(toggle, button, children, true);
      }
    }
    let child = group;
    let parent = group.parentElement?.closest(".entry-group");
    while (parent) {
      const toggle = parent.querySelector(":scope > .entry-row > .tree-toggle");
      const button = parent.querySelector(":scope > .entry-row > .tree-item");
      const children = parent.querySelector(":scope > .tree-children");
      if (toggle && button && children) {
        setExpanded(toggle, button, children, true);
      }
      child = parent;
      parent = parent.parentElement?.closest(".entry-group");
    }
    child.hidden = false;
  }

  function renderEmpty(title, text) {
    const box = node("div", "empty-state");
    box.append(node("h3", "", title), node("p", "", text));
    el.detail.replaceChildren(box);
  }

  function renderTopicDetail(topic, sections) {
    const header = node("div", "item-header");
    const titleBox = node("div");
    titleBox.append(
      node("span", "eyebrow", "固定主题"),
      node("h3", "", topic.title),
    );
    const chips = node("div", "chips");
    chips.append(
      node(
        "span",
        `chip status-${topic.status}`,
        label(STATUS_LABELS, topic.status),
      ),
      ...(topic.archived_at
        ? [node("span", "chip stage-sealed", "已封存 · 只读")]
        : []),
      refLink(topic.ref, "chip ref-chip"),
    );
    titleBox.append(chips);
    header.append(titleBox, node("span", "muted", `修订 ${topic.updated_revision}`));

    const intro = node(
      "p",
      "item-summary",
      "该主题固定包含当前状态、Topic 总控和推进进度三个区域。",
    );
    const grid = node("div", "section-role-grid");
    for (const section of sections) {
      const card = node("article", `role-card role-${section.section}`);
      card.append(
        node("span", "role-code", section.section),
        node("h4", "", section.title),
        node("p", "", section.purpose),
        node("strong", "", `${section.entry_count} 条`),
      );
      if (section.focus) {
        const focusLine = node("p", "role-card-focus");
        focusLine.append(
          node("span", "", "当前焦点："),
          refLink(section.focus.ref, "inline-ref"),
          node("span", "", ` ${section.focus.title}`),
        );
        card.append(focusLine);
      } else if (section.section === "C") {
        card.append(node("p", "role-card-focus muted", "当前焦点：未设置"));
      }
      grid.append(card);
    }
    el.detail.replaceChildren(header, intro, grid);
  }

  function renderSectionDetail(section) {
    const header = node("div", "item-header");
    const titleBox = node("div");
    titleBox.append(
      node("span", "eyebrow", `固定区域 ${section.section}`),
      node("h3", "", section.title),
    );
    titleBox.append(node("p", "item-summary", section.purpose));
    header.append(titleBox, node("span", "muted", `${section.entry_count} 条`));
    const children = [header];
    if (section.section === "C") {
      const focusPanel = node("section", "section current-focus-panel");
      focusPanel.append(node("h4", "", "当前聚焦条目"));
      if (section.focus) {
        const focusHeader = node("div", "current-focus-header");
        focusHeader.append(
          refLink(section.focus.ref, "chip ref-chip"),
          ...(section.focus.code
            ? [codeBadge(section.focus, "chip focus-code-chip")]
            : []),
          node(
            "span",
            `chip execution-status status-${section.focus.status}`,
            entryStatusLabel(section.focus),
          ),
        );
        focusPanel.append(
          focusHeader,
          node("h3", "", section.focus.title),
          node(
            "p",
            "muted",
            `${section.focus.section} 区 · ${entryTypeLabel(section.focus)}`,
          ),
        );
      } else {
        focusPanel.append(
          node("p", "muted", "尚未设置。当前状态描述仍可独立维护。"),
        );
      }
      children.push(focusPanel);
    }
    const allowed = node("section", "section");
    allowed.append(
      node("h4", "", "允许的条目类型"),
      node(
        "p",
        "",
        section.types
          .map((type) => label(ENTRY_TYPE_LABELS, type))
          .join(" · "),
      ),
    );
    children.push(allowed);
    el.detail.replaceChildren(...children);
  }

  function renderEntry(entry) {
    const header = node("div", "item-header");
    const titleBox = node("div");
    titleBox.append(
      node(
        "span",
        "eyebrow",
        `${ROLE_LABELS[entry.section]} / ${entryTypeLabel(entry)}`,
      ),
      node("h3", "", entry.title),
    );
    const chips = node("div", "chips");
    chips.append(
      node(
        "span",
        `chip${isExecutionEntry(entry) ? " execution-status" : ""} status-${entry.status}`,
        isExecutionEntry(entry)
          ? `执行状态 · ${entryStatusLabel(entry)}`
          : entryStatusLabel(entry),
      ),
      ...(generatedCode(entry)
        ? [codeBadge(entry, "chip plan-code-chip")]
        : []),
      node("span", `chip role-${entry.section}`, entry.section),
      refLink(entry.ref, "chip ref-chip"),
    );
    titleBox.append(chips);
    header.append(
      titleBox,
      node("span", "muted", `修订 ${entry.updated_revision}`),
    );

    const text = entry.content.text || "无正文。";
    const summary = node("p", "item-summary entry-text", text);
    summary.classList.toggle("is-empty", !entry.content.text);
    const grid = node("div", "grid-two");
    const body = node("div");
    const childrenSummary = entry.children_summary;
    if (childrenSummary?.total) {
      const summaryPanel = node("section", "section children-summary");
      summaryPanel.append(
        node("h4", "", "子项汇总"),
        node(
          "p",
          "",
          `共 ${childrenSummary.total} 项 · 待处理 ${childrenSummary.open} · ` +
            `进行中 ${childrenSummary.active} · 阻塞 ${childrenSummary.blocked} · ` +
            `完成 ${childrenSummary.done} · 已取消 ${childrenSummary.cancelled}`,
        ),
      );
      body.append(summaryPanel);
    }
    if (entry.warnings?.length) {
      const warningPanel = node("section", "section warning-panel");
      const warningList = node("ul", "list");
      for (const warning of entry.warnings) {
        warningList.append(node("li", "", warning));
      }
      warningPanel.append(node("h4", "", "结构提醒"), warningList);
      body.append(warningPanel);
    }
    const diagramPanel = renderEntryDiagram(entry);
    const dataText = JSON.stringify(entry.content.data || {}, null, 2);
    const contentDisclosure = document.createElement("details");
    contentDisclosure.className = "content-disclosure";
    const contentSummary = node("summary", "disclosure-summary");
    contentSummary.append(
      node("span", "", "结构化数据"),
      node("span", "disclosure-meta", `${dataText.length} 字符`),
    );
    contentDisclosure.append(contentSummary, node("pre", "", dataText));
    body.append(contentDisclosure);
    const extensions = entry.content.extensions || {};
    const remainingExtensions = Object.fromEntries(
      Object.entries(extensions).filter(
        ([namespace]) => !(diagramPanel && namespace === DIAGRAM_NAMESPACE),
      ),
    );
    if (Object.keys(remainingExtensions).length) {
      const extensionsText = JSON.stringify(remainingExtensions, null, 2);
      const extensionsDisclosure = document.createElement("details");
      extensionsDisclosure.className = "content-disclosure";
      const extensionsSummary = node("summary", "disclosure-summary");
      extensionsSummary.append(
        node("span", "", "Agent 扩展"),
        node(
          "span",
          "disclosure-meta",
          `${Object.keys(remainingExtensions).length} 个命名空间`
        ),
      );
      extensionsDisclosure.append(
        extensionsSummary,
        node("pre", "", extensionsText),
      );
      body.append(extensionsDisclosure);
    }
    const meta = node("div");
    const table = node("table", "meta-table");
    const tbody = node("tbody");
    for (const [fieldLabel, value] of [
      ["主题", entry.topic?.title || entry.topic_id],
      ["固定区域", `${entry.section} · ${ROLE_LABELS[entry.section]}`],
      ["身份标签", refLink(entry.ref)],
      ["主题标签", refLink(entry.topic_ref)],
      [
        "生成编号",
        generatedCode(entry) ? codeBadge(entry, "meta-code") : "无",
      ],
      ["父条目标签", refLink(entry.parent_ref)],
      ["条目 ID", entry.id],
      ["父条目", entry.parent_id || "根节点"],
      [
        isExecutionEntry(entry) ? "执行状态" : "状态",
        entryStatusLabel(entry),
      ],
      ["创建时间", formatTime(entry.created_at)],
      ["更新时间", formatTime(entry.updated_at)],
      ["子条目数", String(entry.children_count ?? entry.children?.length ?? 0)],
    ]) {
      const tr = node("tr");
      const cell = node("td");
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value;
      tr.append(node("th", "", fieldLabel), cell);
      tbody.append(tr);
    }
    table.append(tbody);
    meta.append(node("h4", "", "元数据"), table);
    grid.append(body, meta);

    const references = node("section", "section reference-sections");
    references.append(
      renderReferenceGroup(
        "来源证据",
        entry.content.source_refs,
        "未登记来源。",
      ),
      renderReferenceGroup(
        "相关页面引用戳",
        entry.content.related_refs,
        "尚未添加相关页面。",
      ),
    );

    const relations = node("section", "section");
    relations.append(node("h4", "", "语义关系"));
    const relationList = node("ul", "list");
    if (!entry.relations.length) {
      relationList.append(node("li", "muted", "无语义关系。"));
    } else {
      for (const relation of entry.relations) {
        const card = node("li", "list-card");
        const path = node("p", "relation-path");
        path.append(
          refLink(relation.from_ref),
          node("span", "relation-arrow", " → "),
          refLink(relation.to_ref),
        );
        card.append(
          node("strong", "", label(RELATION_LABELS, relation.relation_type)),
          path,
        );
        relationList.append(card);
      }
    }
    relations.append(relationList);

    const history = node("section", "section timeline");
    history.append(node("h4", "", "变更历史"));
    if (!entry.history.length) {
      history.append(node("p", "muted", "尚无变更历史。"));
    } else {
      for (const item of entry.history) {
        const block = node("div", "history-entry");
        block.append(
          node(
            "strong",
            "",
            `修订 ${item.revision} · ${label(ACTION_LABELS, item.action)}`,
          ),
          node("p", "muted", `${formatTime(item.created_at)} · ${item.request_id}`),
        );
        history.append(block);
      }
    }
    const detailChildren = [header, summary];
    if (diagramPanel) detailChildren.push(diagramPanel);
    detailChildren.push(grid, references, relations, history);
    el.detail.replaceChildren(...detailChildren);
  }

  function renderStages() {
    if (!state.space) {
      return renderEmpty("请选择计划空间", "阶段列表将在选择空间后显示。");
    }
    const items = state.space.stagesLive || state.space.stages || [];
    const selected = items.find((stage) => stage.id === state.selectedStageId);
    if (selected) {
      syncStageStatus(selected);
    } else {
      statusLine(items.length ? "请选择阶段" : "当前空间没有阶段");
    }
    const wrapper = node("div");
    wrapper.append(node("h3", "", "阶段时间线"));
    const list = node("ul", "list section");
    for (const stage of [...items].sort((a, b) => b.sequence - a.sequence)) {
      const entry = node("li");
      const card = node("button", "list-card stage-card");
      card.type = "button";
      card.setAttribute("aria-pressed", String(stage.id === state.selectedStageId));
      card.classList.toggle("is-selected", stage.id === state.selectedStageId);
      const chip = node(
        "span",
        `chip stage-${stage.status}`,
        label(STAGE_STATUS_LABELS, stage.status),
      );
      const heading = node("span", "stage-card-heading");
      heading.append(node("strong", "", `${stage.sequence}. ${stage.name}`), chip);
      card.append(heading);
      card.append(
        node(
          "p",
          "",
          `开始于修订 ${stage.opened_revision}${stage.sealed_revision ? ` · 封存于修订 ${stage.sealed_revision}` : ""}`,
        ),
        node("code", "stage-ref", stage.ref),
      );
      if (stage.id === state.selectedStageId && stage.sealed_snapshot_id) {
        card.append(node("p", "", `快照 ${stage.sealed_snapshot_id}`));
      }
      card.addEventListener("click", () => selectStage(stage));
      entry.append(card);
      list.append(entry);
    }
    wrapper.append(list);
    el.detail.replaceChildren(wrapper);
  }

  function selectStage(stage) {
    state.selectedStageId = stage.id;
    renderStages();
  }

  function syncStageStatus(stage) {
    if (stage.sealed_snapshot_id) {
      statusLine(
        `阶段快照：${stage.sealed_snapshot_id} · 修订 ${stage.sealed_revision}`,
      );
    } else {
      statusLine(`当前阶段：${stage.name} · 修订 ${stage.opened_revision}`);
    }
  }

  function syncTabs() {
    for (const tab of el.tabs) {
      tab.classList.toggle("is-active", tab.dataset.view === state.view);
    }
  }

  function setView(view) {
    state.view = view;
    syncTabs();
    if (view === "stages") {
      renderStages();
      return;
    }
    if (state.selectedEntryId) {
      void openEntry(state.selectedEntryId, null);
    } else if (state.selectedTopicId) {
      const tree = state.topicTrees.get(state.selectedTopicId);
      if (tree) renderTopicDetail(tree.topic, tree.sections);
    } else {
      renderEmpty("请选择主题或条目", "C/G/P 内容将在此显示。");
      statusLine("请选择主题或条目");
    }
  }

  function clearSearchResults() {
    el.searchResults.replaceChildren();
    el.searchResults.hidden = true;
  }

  function renderSearchResults(entries, query) {
    const header = node("div", "search-results-header");
    header.append(
      node("strong", "", "搜索结果"),
      node("span", "muted", `${entries.length} 个匹配 · “${query}”`),
    );
    const body = node("div", "search-results-list");
    if (entries.length) {
      for (const entry of entries) {
        const group = renderEntryNode({
          ...entry,
          children: [],
          has_children: false,
        });
        group.classList.add("search-result");
        body.append(group);
      }
    } else {
      body.append(node("p", "muted", "没有找到匹配条目。"));
    }
    el.searchResults.replaceChildren(header, body);
    el.searchResults.hidden = false;
  }

  function resetSearch() {
    el.searchInput.value = "";
    clearSearchResults();
  }

  async function search(event) {
    event.preventDefault();
    const value = el.searchInput.value.trim();
    if (isPlanListRef(value)) {
      clearSearchResults();
      await activateRef(value);
      return;
    }
    if (!state.space) return;
    if (!value) {
      clearSearchResults();
      statusLine(`当前快照修订：${state.revision}`);
      return;
    }
    try {
      const payload = await api(
        `/spaces/${encodeURIComponent(state.space.id)}/search?q=${encodeURIComponent(value)}&limit=100`,
      );
      const entries = payload.data.entries;
      renderSearchResults(entries, value);
      statusLine(`找到 ${entries.length} 个结果`);
    } catch (error) {
      showToast(error.message, true);
    }
  }

  function startPolling() {
    window.clearInterval(state.pollTimer);
    state.pollTimer = window.setInterval(async () => {
      if (!state.space) return;
      try {
        const payload = await api(
          `/spaces/${encodeURIComponent(state.space.id)}/revision`,
        );
        if (payload.data.revision === state.revision) return;
        const changedEntry = state.selectedEntryId;
        await selectSpace(state.space.id);
        if (changedEntry) {
          await openEntry(changedEntry, null);
        }
        showToast(`已加载修订 ${payload.data.revision}`);
      } catch (error) {
        statusLine(error.message, true);
      }
    }, 2500);
  }

  function formatTime(value) {
    if (!value) return "";
    const parsed = new Date(value);
    return Number.isNaN(parsed.valueOf()) ? value : parsed.toLocaleString();
  }

  function readColumnWidths() {
    try {
      const value = JSON.parse(localStorage.getItem(COLUMN_STORAGE_KEY) || "{}");
      return {
        spaces: Number(value.spaces) || 280,
        tree: Number(value.tree) || 400,
      };
    } catch {
      return { spaces: 280, tree: 400 };
    }
  }

  function columnBudget() {
    const style = getComputedStyle(el.layout);
    const padding =
      Number.parseFloat(style.paddingLeft) +
      Number.parseFloat(style.paddingRight);
    const handles =
      el.resizeSpaces.getBoundingClientRect().width +
      el.resizeTree.getBoundingClientRect().width;
    const available = Math.max(0, el.layout.clientWidth - padding - handles);
    const detailMin = Math.min(
      COLUMN_LIMITS.detailMin,
      Math.max(220, available - COLUMN_LIMITS.spacesMin - COLUMN_LIMITS.treeMin),
    );
    return { available, detailMin };
  }

  function normalizeColumnWidths(widths, changed = null) {
    const { available, detailMin } = columnBudget();
    const spacesMin = Math.min(COLUMN_LIMITS.spacesMin, available / 3);
    const treeMin = Math.min(COLUMN_LIMITS.treeMin, available / 3);
    let spaces = clamp(
      widths.spaces,
      spacesMin,
      Math.min(COLUMN_LIMITS.spacesMax, available - treeMin - detailMin),
    );
    let tree = clamp(
      widths.tree,
      treeMin,
      Math.min(COLUMN_LIMITS.treeMax, available - spaces - detailMin),
    );
    if (changed === "spaces") {
      spaces = Math.min(spaces, available - tree - detailMin);
    } else if (changed === "tree") {
      tree = Math.min(tree, available - spaces - detailMin);
    }
    const normalized = {
      spaces: Math.max(spacesMin, spaces),
      tree: Math.max(treeMin, tree),
    };
    if (normalized.spaces + normalized.tree > available - detailMin) {
      if (changed === "tree") {
        normalized.tree = Math.max(
          treeMin,
          available - detailMin - normalized.spaces,
        );
      } else {
        normalized.spaces = Math.max(
          spacesMin,
          available - detailMin - normalized.tree,
        );
      }
    }
    return normalized;
  }

  function applyColumnWidths(widths, { persist = false } = {}) {
    const normalized = normalizeColumnWidths(widths);
    el.layout.style.setProperty("--spaces-width", `${normalized.spaces}px`);
    el.layout.style.setProperty("--tree-width", `${normalized.tree}px`);
    el.resizeSpaces.setAttribute(
      "aria-valuenow",
      String(Math.round(normalized.spaces)),
    );
    el.resizeTree.setAttribute(
      "aria-valuenow",
      String(Math.round(normalized.tree)),
    );
    if (persist) {
      localStorage.setItem(COLUMN_STORAGE_KEY, JSON.stringify(normalized));
    }
    return normalized;
  }

  function currentColumnWidths() {
    return {
      spaces: Number.parseFloat(
        getComputedStyle(el.layout).getPropertyValue("--spaces-width"),
      ),
      tree: Number.parseFloat(
        getComputedStyle(el.layout).getPropertyValue("--tree-width"),
      ),
    };
  }

  function startColumnResize(event, pane) {
    if (window.matchMedia("(max-width: 780px)").matches) return;
    event.preventDefault();
    const startX = event.clientX;
    const startWidths = currentColumnWidths();
    state.resize = { pane, startX, startWidths };
    document.body.classList.add("is-column-resizing");
    event.currentTarget.setPointerCapture?.(event.pointerId);
  }

  function moveColumnResize(event) {
    if (!state.resize) return;
    const delta = event.clientX - state.resize.startX;
    const next = { ...state.resize.startWidths };
    next[state.resize.pane] += delta;
    applyColumnWidths(next, { persist: false });
  }

  function stopColumnResize(event) {
    if (!state.resize) return;
    const widths = currentColumnWidths();
    state.resize = null;
    document.body.classList.remove("is-column-resizing");
    event.currentTarget.releasePointerCapture?.(event.pointerId);
    applyColumnWidths(widths, { persist: true });
  }

  function nudgeColumn(handle, pane, direction) {
    const widths = currentColumnWidths();
    widths[pane] += direction * 18;
    applyColumnWidths(widths, { persist: true });
  }

  function resetColumns() {
    localStorage.removeItem(COLUMN_STORAGE_KEY);
    applyColumnWidths({ spaces: 280, tree: 400 }, { persist: true });
  }

  function clamp(value, minimum, maximum) {
    return Math.min(Math.max(value, minimum), maximum);
  }

  function cssEscape(value) {
    if (window.CSS?.escape) return window.CSS.escape(value);
    return String(value).replace(/["\\]/g, "\\$&");
  }

  function setupColumnResizers() {
    const handles = [
      [el.resizeSpaces, "spaces"],
      [el.resizeTree, "tree"],
    ];
    for (const [handle, pane] of handles) {
      handle.addEventListener("pointerdown", (event) =>
        startColumnResize(event, pane),
      );
      handle.addEventListener("pointermove", moveColumnResize);
      handle.addEventListener("pointerup", stopColumnResize);
      handle.addEventListener("pointercancel", stopColumnResize);
      handle.addEventListener("dblclick", resetColumns);
      handle.addEventListener("keydown", (event) => {
        if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
          event.preventDefault();
          nudgeColumn(handle, pane, event.key === "ArrowRight" ? 1 : -1);
        }
      });
    }
    applyColumnWidths(readColumnWidths());
    window.addEventListener("resize", () => {
      applyColumnWidths(currentColumnWidths());
    });
  }

  for (const tab of el.tabs) {
    tab.addEventListener("click", () => setView(tab.dataset.view));
  }
  el.treeExpandToggle.addEventListener("click", () => void toggleAllTree());
  el.treeSectionToggle.addEventListener(
    "click",
    () => void toggleAllSections(),
  );
  el.search.addEventListener("submit", search);
  el.pickWorkspace.addEventListener("click", () => void pickWorkspace());
  el.initializeWorkspace.addEventListener(
    "click",
    () => void initializeWorkspace(),
  );
  el.startupNoticePick.addEventListener("click", () => void pickWorkspace());
  setupColumnResizers();
  startLifecycle();
  initialize();
})();
