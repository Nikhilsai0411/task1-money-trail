(() => {
  const datasetSelect = document.getElementById("dataset-select");
  const csvUploadInput = document.getElementById("csv-upload");
  const trailForm = document.getElementById("trail-form");
  const txnInput = document.getElementById("txn-input");
  const sampleChips = document.getElementById("sample-chips");
  const datasetStats = document.getElementById("dataset-stats");
  const alertBanner = document.getElementById("alert-banner");
  const alertTitle = document.getElementById("alert-title");
  const alertMessage = document.getElementById("alert-message");
  const resultsSection = document.getElementById("results-section");
  const summaryGrid = document.getElementById("summary-grid");
  const graphHint = document.getElementById("graph-hint");
  const layerStepperBar = document.getElementById("layer-stepper-bar");
  const toggleGroupBtn = document.getElementById("toggle-group-btn");
  const toggleWeakBtn = document.getElementById("toggle-weak-btn");
  const svgEl = document.getElementById("trail-svg");
  const viewportEl = document.getElementById("graph-viewport");
  const inspectorTitle = document.getElementById("inspector-title");
  const inspectorContent = document.getElementById("inspector-content");
  const clearSelectionBtn = document.getElementById("clear-selection-btn");
  const suspectsTbody = document.getElementById("suspects-tbody");
  const suspectsCountBadge = document.getElementById("suspects-count-badge");
  const accountsTbody = document.getElementById("accounts-tbody");
  const paymentsTbody = document.getElementById("payments-tbody");
  const accountsCountBadge = document.getElementById("accounts-count-badge");
  const paymentsCountBadge = document.getElementById("payments-count-badge");
  const zoomInBtn = document.getElementById("zoom-in-btn");
  const zoomOutBtn = document.getElementById("zoom-out-btn");
  const zoomResetBtn = document.getElementById("zoom-reset-btn");
  const downloadJsonBtn = document.getElementById("download-json-btn");
  const aiDiscoverBtn = document.getElementById("ai-discover-btn");
  const aiPanel = document.getElementById("ai-panel");
  const aiStatus = document.getElementById("ai-status");
  const aiCards = document.getElementById("ai-cards");
  const aiAskForm = document.getElementById("ai-ask-form");
  const aiQuestionInput = document.getElementById("ai-question-input");
  const aiAnswerBox = document.getElementById("ai-answer-box");

  const state = {
    datasets: [],
    currentDatasetId: null,
    trailData: null,
    maxLayer: 0,
    revealedMaxLayer: 0,
    groupParallel: true,
    hideWeak: false,
    selectedNodeId: null,
    selectedEdgeKey: null,
    viewBox: { x: 0, y: 0, w: 1000, h: 560 },
    defaultViewBox: { x: 0, y: 0, w: 1000, h: 560 },
    isDragging: false,
    dragStart: { x: 0, y: 0, vbX: 0, vbY: 0 },
  };

  function formatMoney(val) {
    return Number(val).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showError(title, message) {
    alertTitle.textContent = title;
    alertMessage.textContent = message;
    alertBanner.hidden = false;
    resultsSection.hidden = true;
  }

  function hideError() {
    alertBanner.hidden = true;
  }

  function setViewBox(vb) {
    state.viewBox = { ...vb };
    svgEl.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
  }

  async function fetchJson(url, options) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = data.detail || `Request failed (${response.status})`;
      throw new Error(detail);
    }
    return data;
  }

  function getSuspectMap(data) {
    const map = new Map();
    for (const s of data.suspects || []) {
      map.set(s.account, s);
    }
    return map;
  }

  function getActiveEdges(data) {
    const rawList =
      state.groupParallel && Array.isArray(data.grouped_edges)
        ? data.grouped_edges.map((g) => ({
            edgeKey: `grp:${g.from_account}->${g.to_account}:${g.is_return_to_start}`,
            isGrouped: true,
            txn_id: g.txn_count > 1 ? `${g.txn_count} txns` : g.txn_ids[0],
            txn_ids: g.txn_ids,
            txn_count: g.txn_count,
            from_account: g.from_account,
            to_account: g.to_account,
            from_layer: g.from_layer,
            to_layer: g.to_layer,
            amount: g.total_amount,
            paid_at: g.txn_count > 1 ? `${g.first_paid_at.slice(5, 10)}..${g.last_paid_at.slice(5, 10)}` : g.first_paid_at,
            first_paid_at: g.first_paid_at,
            last_paid_at: g.last_paid_at,
            is_return_to_start: g.is_return_to_start,
            strength_score: g.strength_score,
            strength_label: g.strength_label,
          }))
        : (data.edges || []).map((e) => ({
            edgeKey: `txn:${e.txn_id}`,
            isGrouped: false,
            txn_id: e.txn_id,
            txn_ids: [e.txn_id],
            txn_count: 1,
            from_account: e.from_account,
            to_account: e.to_account,
            from_layer: e.from_layer,
            to_layer: e.to_layer,
            amount: e.amount,
            paid_at: e.paid_at,
            first_paid_at: e.paid_at,
            last_paid_at: e.paid_at,
            is_return_to_start: e.is_return_to_start,
            strength_score: e.strength_score ?? 50,
            strength_label: e.strength_label ?? "medium",
          }));

    return rawList;
  }

  async function loadDatasets(preferredId = null) {
    const data = await fetchJson("/api/datasets");
    state.datasets = data.datasets || [];
    datasetSelect.innerHTML = "";

    if (state.datasets.length === 0) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "No dataset loaded — upload CSV";
      datasetSelect.appendChild(opt);
      state.currentDatasetId = null;
      datasetStats.hidden = true;
      sampleChips.innerHTML = "";
      return;
    }

    for (const ds of state.datasets) {
      const opt = document.createElement("option");
      opt.value = String(ds.id);
      opt.textContent = `${ds.name} (${ds.valid_success_count.toLocaleString()} SUCCESS)`;
      datasetSelect.appendChild(opt);
    }

    const chosen =
      preferredId && state.datasets.some((d) => d.id === preferredId)
        ? preferredId
        : state.datasets[0].id;
    state.currentDatasetId = chosen;
    datasetSelect.value = String(chosen);
    renderDatasetStats();
    await loadSamples(chosen);
  }

  function renderDatasetStats() {
    const ds = state.datasets.find((d) => d.id === state.currentDatasetId);
    if (!ds) {
      datasetStats.hidden = true;
      return;
    }
    datasetStats.hidden = false;
    datasetStats.innerHTML = `
      <span><strong>Total rows:</strong> ${ds.total_rows.toLocaleString()}</span>
      <span><strong>Valid SUCCESS:</strong> ${ds.valid_success_count.toLocaleString()}</span>
      <span><strong>Bad rows skipped:</strong> ${ds.bad_rows.toLocaleString()}</span>
      <span><strong>Duplicates skipped:</strong> ${ds.duplicate_rows.toLocaleString()}</span>
    `;
  }

  async function loadSamples(datasetId) {
    sampleChips.innerHTML = "";
    try {
      const data = await fetchJson(`/api/datasets/${datasetId}/samples`);
      for (const id of data.success_ids || []) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "chip";
        btn.textContent = id;
        btn.title = "Valid SUCCESS payment";
        btn.addEventListener("click", () => {
          txnInput.value = id;
          runTrace(id);
        });
        sampleChips.appendChild(btn);
      }
      for (const id of data.non_success_ids || []) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "chip chip-fail";
        btn.textContent = `${id} (non-SUCCESS)`;
        btn.title = "Test error handling on non-SUCCESS payment";
        btn.addEventListener("click", () => {
          txnInput.value = id;
          runTrace(id);
        });
        sampleChips.appendChild(btn);
      }
    } catch {
      // Non-critical if samples fail to load
    }
  }

  async function runTrace(rawTxnId) {
    const txnId = (rawTxnId || "").trim();
    if (!txnId) {
      showError("Missing payment ID", "Please enter a starting payment ID (for example, T753254).");
      return;
    }
    if (!state.currentDatasetId) {
      showError("No dataset loaded", "Upload a transactions CSV file first.");
      return;
    }

    hideError();
    try {
      const url = `/api/trail/${encodeURIComponent(txnId)}?dataset_id=${state.currentDatasetId}`;
      const data = await fetchJson(url);
      state.trailData = data;
      state.maxLayer = data.accounts.reduce((acc, item) => Math.max(acc, item.layer), 0);
      // Start progressively at Layer 0 so clicking Layer 0 -> Layer 1 -> Layer 2 feels clean
      state.revealedMaxLayer = 0;
      state.groupParallel = true;
      state.hideWeak = false;
      state.selectedNodeId = data.start_account;
      state.selectedEdgeKey = null;
      renderResults();
    } catch (err) {
      state.trailData = null;
      showError("Cannot trace payment", err.message);
    }
  }

  function renderResults() {
    const data = state.trailData;
    if (!data) return;

    resultsSection.hidden = false;
    renderSummary(data);
    renderToolbarAndStepper(data);
    renderGraph(data);
    renderInspector();
    renderTables(data);
  }

  function renderSummary(data) {
    const totalVolume = data.edges.reduce((acc, edge) => acc + Number(edge.amount), 0);
    const strongSuspects = (data.suspects || []).filter((s) => s.suspect_level === "strong").length;

    summaryGrid.innerHTML = `
      <div class="stat-card">
        <div class="stat-label">Starting Payment</div>
        <div class="stat-value">${escapeHtml(data.start_txn_id)}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Origin Account (S)</div>
        <div class="stat-value">${escapeHtml(data.start_account)}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Accounts / Strong Suspects</div>
        <div class="stat-value">${data.accounts.length} <span style="font-size:13px;color:#b91c1c;">(${strongSuspects} strong)</span></div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Trail Payments</div>
        <div class="stat-value">${data.payment_ids.length}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Layers (Shown / Max)</div>
        <div class="stat-value">L${state.revealedMaxLayer} / L${state.maxLayer}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Trail Volume / Bad Rows</div>
        <div class="stat-value">${formatMoney(totalVolume)} <span style="font-size:13px;color:var(--text-muted)">/ ${data.bad_rows} bad</span></div>
      </div>
    `;
  }

  function renderToolbarAndStepper(data) {
    const allEdges = getActiveEdges(data);
    const weakCount = allEdges.filter((e) => e.strength_label === "weak").length;

    toggleGroupBtn.textContent = state.groupParallel ? "Grouped Edges: ON" : "Grouped Edges: OFF";
    toggleGroupBtn.classList.toggle("active-toggle", state.groupParallel);

    toggleWeakBtn.textContent = state.hideWeak
      ? `Strong/Med Only (${weakCount} weak hidden)`
      : `Hide Weak (${weakCount})`;
    toggleWeakBtn.classList.toggle("active-toggle", state.hideWeak);

    if (state.revealedMaxLayer < state.maxLayer) {
      graphHint.textContent = `Showing Layer 0–${state.revealedMaxLayer} of ${state.maxLayer}. Click a Layer ${state.revealedMaxLayer} node to reveal Layer ${state.revealedMaxLayer + 1}.`;
    } else {
      graphHint.textContent = `All ${state.maxLayer} layers shown. Drag to pan, scroll to zoom, click any node or edge to inspect.`;
    }

    const pills = [];
    for (let layer = 0; layer <= state.maxLayer; layer += 1) {
      const count =
        layer === 0
          ? 1
          : data.accounts.filter((a) => a.layer === layer).length;
      const cls =
        layer === state.revealedMaxLayer
          ? "step-pill frontier"
          : layer < state.revealedMaxLayer
            ? "step-pill revealed"
            : layer === state.revealedMaxLayer + 1
              ? "step-pill next-cta"
              : "step-pill";
      const label =
        layer === state.revealedMaxLayer + 1
          ? `+ Show L${layer} (${count})`
          : `L${layer} (${count})`;
      pills.push(
        `<button type="button" class="${cls}" data-layer="${layer}">${label}</button>`
      );
    }

    layerStepperBar.innerHTML = `
      ${pills.join("")}
      <span class="step-spacer"></span>
      <button type="button" class="btn btn-ghost btn-sm" id="step-reset-btn">Reset to L0</button>
      <button type="button" class="btn btn-secondary btn-sm" id="step-expand-btn">Expand All</button>
    `;

    layerStepperBar.querySelectorAll(".step-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetLayer = Number(btn.getAttribute("data-layer"));
        state.revealedMaxLayer = targetLayer;
        renderResults();
      });
    });

    document.getElementById("step-reset-btn").addEventListener("click", () => {
      state.revealedMaxLayer = 0;
      state.selectedNodeId = data.start_account;
      state.selectedEdgeKey = null;
      renderResults();
    });

    document.getElementById("step-expand-btn").addEventListener("click", () => {
      state.revealedMaxLayer = state.maxLayer;
      renderResults();
    });
  }

  function createSvgElement(tag, attrs = {}, textContent = null) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) {
      el.setAttribute(k, String(v));
    }
    if (textContent !== null) {
      el.textContent = textContent;
    }
    return el;
  }

  function renderGraph(data) {
    svgEl.innerHTML = "";
    const suspectMap = getSuspectMap(data);

    const defs = createSvgElement("defs");
    const markerSpecs = [
      ["arrow-strong", "#1d4ed8"],
      ["arrow-forward", "#3b82f6"],
      ["arrow-weak", "#94a3b8"],
      ["arrow-return", "#c2410c"],
      ["arrow-muted", "#cbd5e1"],
    ];
    for (const [id, color] of markerSpecs) {
      const m = createSvgElement("marker", {
        id,
        viewBox: "0 0 10 10",
        refX: "9",
        refY: "5",
        markerWidth: "7",
        markerHeight: "7",
        orient: "auto-start-reverse",
      });
      m.appendChild(createSvgElement("path", { d: "M 0 1 L 10 5 L 0 9 z", fill: color }));
      defs.appendChild(m);
    }
    svgEl.appendChild(defs);

    // Filter visible accounts by revealedMaxLayer
    const layersMap = new Map();
    layersMap.set(0, [
      {
        account: data.start_account,
        layer: 0,
        isOrigin: true,
        first_received_at: data.start_payment.paid_at,
        received_total: null,
      },
    ]);

    for (const acc of data.accounts) {
      if (acc.layer > state.revealedMaxLayer) continue;
      if (!layersMap.has(acc.layer)) {
        layersMap.set(acc.layer, []);
      }
      layersMap.get(acc.layer).push({ ...acc, isOrigin: false });
    }

    const layerKeys = Array.from(layersMap.keys()).sort((a, b) => a - b);
    const colGap = 390;
    const rowGap = 148;
    const nodeW = 210;
    const nodeH = 92;
    const padX = 70;
    const padY = 95;

    let maxRows = 1;
    for (const key of layerKeys) {
      maxRows = Math.max(maxRows, layersMap.get(key).length);
    }

    const totalHeight = Math.max(480, padY * 2 + (maxRows - 1) * rowGap + nodeH);
    const totalWidth = Math.max(880, padX * 2 + (layerKeys.length - 1) * colGap + nodeW);

    const nodePositions = new Map();
    const layerHeadersGroup = createSvgElement("g");

    layerKeys.forEach((layerNum, colIdx) => {
      const nodes = layersMap.get(layerNum);
      const colX = padX + colIdx * colGap;
      const colHeight = (nodes.length - 1) * rowGap + nodeH;
      const startY = (totalHeight - colHeight) / 2;

      const isFrontier = layerNum === state.revealedMaxLayer && state.revealedMaxLayer < state.maxLayer;
      const labelText =
        layerNum === 0
          ? isFrontier
            ? "Origin (S) · Click to expand L1"
            : "Origin (S)"
          : isFrontier
            ? `Layer ${layerNum} · Click to expand L${layerNum + 1}`
            : `Layer ${layerNum}`;

      const headerGroup = createSvgElement("g", { class: "svg-node" });
      headerGroup.appendChild(
        createSvgElement("rect", {
          x: colX + 4,
          y: 22,
          width: nodeW - 8,
          height: 28,
          rx: 14,
          fill: isFrontier ? "#dcfce7" : layerNum === 0 ? "#e6f7f5" : "#e8f0fe",
          stroke: isFrontier ? "#16a34a" : layerNum === 0 ? "#99f6e4" : "#bfdbfe",
        })
      );
      headerGroup.appendChild(
        createSvgElement(
          "text",
          {
            x: colX + nodeW / 2,
            y: 41,
            "text-anchor": "middle",
            "font-size": "11.5",
            "font-weight": "700",
            fill: isFrontier ? "#15803d" : layerNum === 0 ? "#0f766e" : "#1d4ed8",
          },
          labelText
        )
      );
      headerGroup.addEventListener("click", (evt) => {
        evt.stopPropagation();
        if (layerNum === state.revealedMaxLayer && state.revealedMaxLayer < state.maxLayer) {
          state.revealedMaxLayer = layerNum + 1;
          renderResults();
        }
      });
      layerHeadersGroup.appendChild(headerGroup);

      nodes.forEach((node, rowIdx) => {
        const y = startY + rowIdx * rowGap;
        nodePositions.set(node.account, {
          ...node,
          x: colX,
          y,
          cx: colX + nodeW / 2,
          cy: y + nodeH / 2,
        });
      });
    });

    svgEl.appendChild(layerHeadersGroup);

    // Filter edges to visible layers and optional Hide Weak toggle
    const visibleEdges = getActiveEdges(data).filter((edge) => {
      if (!nodePositions.has(edge.from_account) || !nodePositions.has(edge.to_account)) {
        return false;
      }
      if (state.hideWeak && edge.strength_label === "weak" && edge.from_layer > 0) {
        return false;
      }
      return true;
    });

    const pairBuckets = new Map();
    for (const edge of visibleEdges) {
      const key = `${edge.from_account}__${edge.to_account}`;
      if (!pairBuckets.has(key)) pairBuckets.set(key, []);
      pairBuckets.get(key).push(edge);
    }

    const edgesGroup = createSvgElement("g");
    const edgeLabelsGroup = createSvgElement("g");

    visibleEdges.forEach((edge, idx) => {
      const fromPos = nodePositions.get(edge.from_account);
      const toPos = nodePositions.get(edge.to_account);
      if (!fromPos || !toPos) return;

      const isEdgeSelected = state.selectedEdgeKey === edge.edgeKey;
      const isNodeRelated =
        state.selectedNodeId &&
        (edge.from_account === state.selectedNodeId || edge.to_account === state.selectedNodeId);
      const hasAnySelection = Boolean(state.selectedNodeId || state.selectedEdgeKey);
      const highlighted = !hasAnySelection || isEdgeSelected || isNodeRelated;

      const key = `${edge.from_account}__${edge.to_account}`;
      const bucket = pairBuckets.get(key);
      const bucketIdx = bucket.indexOf(edge);
      const bucketOffset = (bucketIdx - (bucket.length - 1) / 2) * 34;

      const isBackwardOrSameCol = toPos.cx <= fromPos.cx;
      let pathD = "";
      let labelX = 0;
      let labelY = 0;

      if (edge.from_account === edge.to_account) {
        const sx = fromPos.cx;
        const sy = fromPos.y;
        pathD = `M ${sx - 25} ${sy} C ${sx - 45} ${sy - 70}, ${sx + 45} ${sy - 70}, ${sx + 25} ${sy}`;
        labelX = sx;
        labelY = sy - 58;
      } else if (isBackwardOrSameCol) {
        const sx = fromPos.cx;
        const sy = fromPos.y + nodeH;
        const tx = toPos.cx;
        const ty = toPos.y + nodeH;
        const arcDrop = Math.max(fromPos.y, toPos.y) + nodeH + 78 + Math.abs(bucketOffset) + (idx % 2) * 14;
        pathD = `M ${sx} ${sy} C ${sx} ${arcDrop}, ${tx} ${arcDrop}, ${tx} ${ty + 3}`;
        labelX = (sx + tx) / 2;
        labelY = arcDrop - 16;
      } else {
        const sx = fromPos.x + nodeW;
        const sy = fromPos.cy + bucketOffset * 0.25;
        const tx = toPos.x - 3;
        const ty = toPos.cy + bucketOffset * 0.25;
        const dx = (tx - sx) * 0.45;
        const c1x = sx + dx;
        const c1y = sy + bucketOffset;
        const c2x = tx - dx;
        const c2y = ty + bucketOffset;
        pathD = `M ${sx} ${sy} C ${c1x} ${c1y}, ${c2x} ${c2y}, ${tx} ${ty}`;
        labelX = 0.125 * sx + 0.375 * c1x + 0.375 * c2x + 0.125 * tx;
        labelY = 0.125 * sy + 0.375 * c1y + 0.375 * c2y + 0.125 * ty;
      }

      const isStrong = edge.strength_label === "strong";
      const isWeak = edge.strength_label === "weak";

      const strokeColor = !highlighted
        ? "#cbd5e1"
        : edge.is_return_to_start
          ? "#c2410c"
          : isStrong
            ? "#1d4ed8"
            : isWeak
              ? "#94a3b8"
              : "#3b82f6";

      const strokeWidth = isEdgeSelected
        ? "4"
        : isStrong
          ? "3.2"
          : isWeak
            ? "1.4"
            : "2.2";

      const strokeDash = edge.is_return_to_start
        ? "6 4"
        : isWeak
          ? "4 4"
          : "none";

      const markerEnd = !highlighted
        ? "url(#arrow-muted)"
        : edge.is_return_to_start
          ? "url(#arrow-return)"
          : isStrong
            ? "url(#arrow-strong)"
            : isWeak
              ? "url(#arrow-weak)"
              : "url(#arrow-forward)";

      const edgeGroup = createSvgElement("g", { class: "svg-edge" });
      edgeGroup.appendChild(
        createSvgElement("path", {
          d: pathD,
          fill: "none",
          stroke: "transparent",
          "stroke-width": "14",
        })
      );
      edgeGroup.appendChild(
        createSvgElement("path", {
          d: pathD,
          fill: "none",
          stroke: strokeColor,
          "stroke-width": strokeWidth,
          "stroke-dasharray": strokeDash,
          "marker-end": markerEnd,
        })
      );
      edgeGroup.addEventListener("click", (evt) => {
        evt.stopPropagation();
        state.selectedEdgeKey = edge.edgeKey;
        state.selectedNodeId = null;
        renderGraph(data);
        renderInspector();
      });
      edgesGroup.appendChild(edgeGroup);

      const shortDate = edge.isGrouped && edge.txn_count > 1
        ? `${edge.paid_at} · ${edge.strength_label.toUpperCase()}`
        : `${edge.paid_at.slice(5, 16)} · ${edge.strength_label.toUpperCase()}`;
      const labelTitle = `${edge.txn_id} · ${formatMoney(edge.amount)}`;
      const boxW = Math.max(labelTitle.length * 6.5 + 18, shortDate.length * 5.8 + 16, 134);
      const boxH = 32;

      const labelGroup = createSvgElement("g", {
        class: "svg-edge",
        opacity: highlighted ? "1" : "0.3",
      });
      labelGroup.appendChild(
        createSvgElement("rect", {
          x: labelX - boxW / 2,
          y: labelY - boxH / 2,
          width: boxW,
          height: boxH,
          rx: 7,
          fill: isEdgeSelected
            ? "#eff6ff"
            : edge.is_return_to_start
              ? "#fff7ed"
              : "#ffffff",
          stroke: isEdgeSelected
            ? "#1d4ed8"
            : edge.is_return_to_start
              ? "#fdba74"
              : isStrong
                ? "#93c5fd"
                : "#cbd5e1",
          "stroke-width": isEdgeSelected ? "1.8" : "1",
        })
      );
      labelGroup.appendChild(
        createSvgElement(
          "text",
          {
            x: labelX,
            y: labelY - 2,
            "text-anchor": "middle",
            "font-size": "10.5",
            "font-weight": "700",
            "font-family": "ui-monospace, Consolas, monospace",
            fill: edge.is_return_to_start ? "#9a3412" : "#0f172a",
          },
          labelTitle
        )
      );
      labelGroup.appendChild(
        createSvgElement(
          "text",
          {
            x: labelX,
            y: labelY + 10,
            "text-anchor": "middle",
            "font-size": "9.2",
            "font-family": "ui-monospace, Consolas, monospace",
            fill: isStrong ? "#1d4ed8" : "#5a6b82",
          },
          shortDate
        )
      );
      labelGroup.addEventListener("click", (evt) => {
        evt.stopPropagation();
        state.selectedEdgeKey = edge.edgeKey;
        state.selectedNodeId = null;
        renderGraph(data);
        renderInspector();
      });
      edgeLabelsGroup.appendChild(labelGroup);
    });

    svgEl.appendChild(edgesGroup);
    svgEl.appendChild(edgeLabelsGroup);

    // Draw nodes on top
    const nodesGroup = createSvgElement("g");
    for (const node of nodePositions.values()) {
      const suspect = suspectMap.get(node.account);
      const isSelected = state.selectedNodeId === node.account;
      const connectedToSelection =
        state.selectedNodeId &&
        visibleEdges.some(
          (e) =>
            (e.from_account === state.selectedNodeId && e.to_account === node.account) ||
            (e.to_account === state.selectedNodeId && e.from_account === node.account)
        );
      const selectedEdgeTouches =
        state.selectedEdgeKey &&
        visibleEdges.some(
          (e) =>
            e.edgeKey === state.selectedEdgeKey &&
            (e.from_account === node.account || e.to_account === node.account)
        );
      const hasAnySelection = Boolean(state.selectedNodeId || state.selectedEdgeKey);
      const active = !hasAnySelection || isSelected || connectedToSelection || selectedEdgeTouches;

      const isFrontier = node.layer === state.revealedMaxLayer && state.revealedMaxLayer < state.maxLayer;
      const g = createSvgElement("g", {
        class: "svg-node",
        opacity: active ? "1" : "0.35",
      });

      const isStrongSuspect = suspect && suspect.suspect_level === "strong";
      const stroke = isSelected
        ? "#1d4ed8"
        : node.isOrigin
          ? "#0f766e"
          : isStrongSuspect
            ? "#dc2626"
            : "#94a3b8";
      const fill = node.isOrigin
        ? "#f0fdfa"
        : isStrongSuspect
          ? "#fffafa"
          : "#ffffff";

      g.appendChild(
        createSvgElement("rect", {
          x: node.x,
          y: node.y,
          width: nodeW,
          height: nodeH,
          rx: 10,
          fill,
          stroke,
          "stroke-width": isSelected ? "2.6" : isStrongSuspect ? "2" : "1.5",
        })
      );

      g.appendChild(
        createSvgElement(
          "text",
          {
            x: node.x + 12,
            y: node.y + 23,
            "font-size": "14",
            "font-weight": "700",
            "font-family": "ui-monospace, Consolas, monospace",
            fill: "#0f172a",
          },
          node.account
        )
      );

      const badgeText = node.isOrigin
        ? "ORIGIN"
        : suspect
          ? `L${node.layer} · ${suspect.suspect_level.toUpperCase()}`
          : `L${node.layer}`;
      const badgeW = node.isOrigin ? 56 : 84;
      const badgeBg = node.isOrigin
        ? "#ccfbf1"
        : suspect && suspect.suspect_level === "strong"
          ? "#fee2e2"
          : suspect && suspect.suspect_level === "medium"
            ? "#fef3c7"
            : "#e2e8f0";
      const badgeFg = node.isOrigin
        ? "#0f766e"
        : suspect && suspect.suspect_level === "strong"
          ? "#b91c1c"
          : suspect && suspect.suspect_level === "medium"
            ? "#b45309"
            : "#475569";

      g.appendChild(
        createSvgElement("rect", {
          x: node.x + nodeW - badgeW - 10,
          y: node.y + 9,
          width: badgeW,
          height: 19,
          rx: 6,
          fill: badgeBg,
        })
      );
      g.appendChild(
        createSvgElement(
          "text",
          {
            x: node.x + nodeW - badgeW / 2 - 10,
            y: node.y + 22,
            "text-anchor": "middle",
            "font-size": "10",
            "font-weight": "700",
            "font-family": "ui-monospace, Consolas, monospace",
            fill: badgeFg,
          },
          badgeText
        )
      );

      const line1 = node.isOrigin
        ? "Starting sender (S)"
        : `Total: ${formatMoney(node.received_total)}`;
      const line2 = node.isOrigin
        ? `Sent: ${node.first_received_at}`
        : suspect
          ? `Pass-through: ${suspect.pass_through_pct}% · Score ${suspect.suspect_score}`
          : `1st: ${node.first_received_at}`;
      const line3 = isFrontier
        ? `Click to reveal Layer ${node.layer + 1} →`
        : node.isOrigin
          ? `Layer 0`
          : `1st: ${node.first_received_at}`;

      g.appendChild(
        createSvgElement(
          "text",
          {
            x: node.x + 12,
            y: node.y + 44,
            "font-size": "11.5",
            "font-weight": "600",
            fill: node.isOrigin ? "#0f766e" : "#1e293b",
          },
          line1
        )
      );
      g.appendChild(
        createSvgElement(
          "text",
          {
            x: node.x + 12,
            y: node.y + 61,
            "font-size": "10.5",
            "font-family": "ui-monospace, Consolas, monospace",
            fill: "#475569",
          },
          line2
        )
      );
      g.appendChild(
        createSvgElement(
          "text",
          {
            x: node.x + 12,
            y: node.y + 78,
            "font-size": "10.5",
            "font-weight": isFrontier ? "700" : "400",
            "font-family": isFrontier ? "system-ui, sans-serif" : "ui-monospace, Consolas, monospace",
            fill: isFrontier ? "#15803d" : "#64748b",
          },
          line3
        )
      );

      g.addEventListener("click", (evt) => {
        evt.stopPropagation();
        state.selectedNodeId = node.account;
        state.selectedEdgeKey = null;
        if (node.layer === state.revealedMaxLayer && state.revealedMaxLayer < state.maxLayer) {
          state.revealedMaxLayer = node.layer + 1;
          renderResults();
          return;
        }
        renderGraph(data);
        renderInspector();
      });

      nodesGroup.appendChild(g);
    }
    svgEl.appendChild(nodesGroup);

    const vb = { x: 0, y: 0, w: totalWidth, h: totalHeight + 50 };
    state.defaultViewBox = vb;
    setViewBox(vb);
  }

  function renderInspector() {
    const data = state.trailData;
    if (!data) return;

    const suspectMap = getSuspectMap(data);
    const activeEdges = getActiveEdges(data);
    const hasSelection = Boolean(state.selectedNodeId || state.selectedEdgeKey);
    clearSelectionBtn.hidden = !hasSelection;

    if (state.selectedEdgeKey) {
      const edge = activeEdges.find((e) => e.edgeKey === state.selectedEdgeKey);
      if (edge) {
        const underlying = (data.edges || []).filter((raw) => edge.txn_ids.includes(raw.txn_id));
        inspectorTitle.textContent = edge.txn_count > 1 ? `${edge.from_account} → ${edge.to_account} (${edge.txn_count} txns)` : `Payment ${edge.txn_id}`;
        inspectorContent.innerHTML = `
          <div class="kv-list">
            <div class="kv-item"><div class="kv-key">Route</div><div class="kv-val">${escapeHtml(edge.from_account)} &rarr; ${escapeHtml(edge.to_account)}</div></div>
            <div class="kv-item"><div class="kv-key">Total Amount</div><div class="kv-val">${formatMoney(edge.amount)}</div></div>
            <div class="kv-item"><div class="kv-key">Link Strength</div><div class="kv-val"><span class="suspect-pill suspect-${escapeHtml(edge.strength_label)}">${escapeHtml(edge.strength_label)} (${edge.strength_score}/100)</span></div></div>
            <div class="kv-item"><div class="kv-key">Date Range</div><div class="kv-val">${escapeHtml(edge.first_paid_at)}${edge.txn_count > 1 ? ` to ${escapeHtml(edge.last_paid_at)}` : ""}</div></div>
          </div>
          <h3 style="margin:12px 0 8px;font-size:13px;">Included Payments (${underlying.length})</h3>
          <div class="edge-mini-list">${renderMiniEdges(underlying)}</div>
        `;
        return;
      }
    }

    if (state.selectedNodeId) {
      const accName = state.selectedNodeId;
      const accInfo = data.accounts.find((a) => a.account === accName);
      const suspect = suspectMap.get(accName);
      const isOrigin = accName === data.start_account;
      const incoming = (data.edges || []).filter((e) => e.to_account === accName);
      const outgoing = (data.edges || []).filter((e) => e.from_account === accName);

      inspectorTitle.textContent = `Account ${accName}`;
      inspectorContent.innerHTML = `
        <div class="kv-list">
          <div class="kv-item"><div class="kv-key">Role / Layer</div><div class="kv-val">${isOrigin ? "Origin Sender (S) — starting source" : `Layer ${accInfo.layer}`}</div></div>
          ${
            isOrigin
              ? `<div class="kv-item"><div class="kv-key">Starting Payment</div><div class="kv-val">${escapeHtml(data.start_txn_id)} at ${escapeHtml(data.start_payment.paid_at)}</div></div>`
              : `<div class="kv-item"><div class="kv-key">Suspect Likelihood</div><div class="kv-val"><span class="suspect-pill suspect-${escapeHtml(suspect.suspect_level)}">${escapeHtml(suspect.suspect_level)} (${suspect.suspect_score}/100)</span></div></div>
                 <div class="kv-item"><div class="kv-key">Why</div><div class="kv-val" style="font-family:var(--font-sans);font-weight:500;">${escapeHtml(suspect.reason)}</div></div>
                 <div class="kv-item"><div class="kv-key">Received / Forwarded</div><div class="kv-val">${formatMoney(accInfo.received_total)} in · ${formatMoney(suspect.sent_total)} out (${suspect.pass_through_pct}%)</div></div>
                 <div class="kv-item"><div class="kv-key">First Received / Fastest Hop</div><div class="kv-val">${escapeHtml(accInfo.first_received_at)} · ${escapeHtml(suspect.fastest_forward_label)}</div></div>`
          }
        </div>
        <h3 style="margin:12px 0 8px;font-size:13px;">Incoming Trail Payments (${incoming.length})</h3>
        <div class="edge-mini-list">${renderMiniEdges(incoming)}</div>
        <h3 style="margin:16px 0 8px;font-size:13px;">Outgoing Trail Payments (${outgoing.length})</h3>
        <div class="edge-mini-list">${renderMiniEdges(outgoing)}</div>
      `;
      bindMiniEdgeClicks();
      return;
    }

    inspectorTitle.textContent = "Trail Summary";
    inspectorContent.innerHTML = `
      <div class="kv-list">
        <div class="kv-item"><div class="kv-key">Start Transaction</div><div class="kv-val">${escapeHtml(data.start_txn_id)} (${escapeHtml(data.start_account)} &rarr; ${escapeHtml(data.start_payment.to_account)})</div></div>
        <div class="kv-item"><div class="kv-key">Start Date</div><div class="kv-val">${escapeHtml(data.start_payment.paid_at)}</div></div>
        <div class="kv-item"><div class="kv-key">Start Amount</div><div class="kv-val">${formatMoney(data.start_payment.amount)}</div></div>
      </div>
      <h3 style="margin:12px 0 8px;font-size:13px;">All Trail Payments (${data.edges.length})</h3>
      <div class="edge-mini-list">${renderMiniEdges(data.edges)}</div>
    `;
    bindMiniEdgeClicks();
  }

  function renderMiniEdges(edges) {
    if (!edges.length) {
      return `<p style="color:var(--text-muted);margin:0;">None</p>`;
    }
    return edges
      .map(
        (e) => `
      <div class="edge-mini-card ${e.is_return_to_start ? "return-edge" : ""}" data-txn="${escapeHtml(e.txn_id)}">
        <div class="edge-mini-top">
          <span>${escapeHtml(e.txn_id)}</span>
          <span>${formatMoney(e.amount)}</span>
        </div>
        <div class="edge-mini-sub">${escapeHtml(e.from_account)} &rarr; ${escapeHtml(e.to_account)} · ${escapeHtml(e.paid_at)} · ${escapeHtml(e.strength_label || "")}</div>
      </div>
    `
      )
      .join("");
  }

  function bindMiniEdgeClicks() {
    inspectorContent.querySelectorAll(".edge-mini-card").forEach((el) => {
      el.addEventListener("click", () => {
        const tid = el.getAttribute("data-txn");
        const rawEdge = (state.trailData.edges || []).find((e) => e.txn_id === tid);
        if (rawEdge) {
          state.revealedMaxLayer = Math.max(state.revealedMaxLayer, rawEdge.from_layer, rawEdge.to_layer);
          state.selectedEdgeKey = state.groupParallel
            ? `grp:${rawEdge.from_account}->${rawEdge.to_account}:${rawEdge.is_return_to_start}`
            : `txn:${rawEdge.txn_id}`;
          state.selectedNodeId = null;
          renderResults();
        }
      });
    });
  }

  function renderTables(data) {
    const suspects = data.suspects || [];
    suspectsCountBadge.textContent = String(suspects.length);
    suspectsTbody.innerHTML = suspects
      .map(
        (s) => `
        <tr class="clickable-row" data-account="${escapeHtml(s.account)}" data-layer="${s.layer}">
          <td><span class="suspect-pill suspect-${escapeHtml(s.suspect_level)}">${escapeHtml(s.suspect_level)}</span></td>
          <td class="mono">${s.suspect_score}/100</td>
          <td class="mono"><strong>${escapeHtml(s.account)}</strong></td>
          <td><span class="layer-pill">L${s.layer}</span></td>
          <td class="num">${formatMoney(s.received_total)}</td>
          <td class="num">${s.pass_through_pct}%</td>
          <td class="mono">${escapeHtml(s.fastest_forward_label)}</td>
          <td>${escapeHtml(s.reason)}</td>
        </tr>
      `
      )
      .join("");

    suspectsTbody.querySelectorAll("tr.clickable-row").forEach((tr) => {
      tr.addEventListener("click", () => {
        const acc = tr.getAttribute("data-account");
        const layer = Number(tr.getAttribute("data-layer"));
        state.revealedMaxLayer = Math.max(state.revealedMaxLayer, layer);
        state.selectedNodeId = acc;
        state.selectedEdgeKey = null;
        renderResults();
      });
    });

    accountsCountBadge.textContent = String(data.accounts.length);
    paymentsCountBadge.textContent = String(data.edges.length);

    accountsTbody.innerHTML = data.accounts
      .map(
        (acc) => `
        <tr>
          <td><span class="layer-pill">L${acc.layer}</span></td>
          <td class="mono">${escapeHtml(acc.account)}</td>
          <td class="mono">${escapeHtml(acc.first_received_at)}</td>
          <td class="num">${formatMoney(acc.received_total)}</td>
        </tr>
      `
      )
      .join("");

    const sortedEdges = [...data.edges].sort((a, b) => a.paid_at.localeCompare(b.paid_at));
    paymentsTbody.innerHTML = sortedEdges
      .map(
        (e) => `
        <tr>
          <td class="mono">${escapeHtml(e.txn_id)}</td>
          <td class="mono">${escapeHtml(e.paid_at)}</td>
          <td class="mono">${escapeHtml(e.from_account)} &rarr; ${escapeHtml(e.to_account)}${e.is_return_to_start ? " (S)" : ""}</td>
          <td><span class="suspect-pill suspect-${escapeHtml(e.strength_label || "medium")}">${escapeHtml(e.strength_label || "med")} (${e.strength_score ?? ""})</span></td>
          <td class="num">${formatMoney(e.amount)}</td>
        </tr>
      `
      )
      .join("");
  }

  // Event bindings
  trailForm.addEventListener("submit", (evt) => {
    evt.preventDefault();
    runTrace(txnInput.value);
  });

  toggleGroupBtn.addEventListener("click", () => {
    state.groupParallel = !state.groupParallel;
    state.selectedEdgeKey = null;
    if (state.trailData) renderResults();
  });

  toggleWeakBtn.addEventListener("click", () => {
    state.hideWeak = !state.hideWeak;
    state.selectedEdgeKey = null;
    if (state.trailData) renderResults();
  });

  datasetSelect.addEventListener("change", async () => {
    state.currentDatasetId = Number(datasetSelect.value) || null;
    renderDatasetStats();
    if (state.currentDatasetId) {
      await loadSamples(state.currentDatasetId);
    }
    if (txnInput.value.trim()) {
      runTrace(txnInput.value);
    }
  });

  csvUploadInput.addEventListener("change", async () => {
    const file = csvUploadInput.files && csvUploadInput.files[0];
    if (!file) return;
    hideError();
    const formData = new FormData();
    formData.append("file", file);
    try {
      const resp = await fetchJson("/api/datasets/upload", {
        method: "POST",
        body: formData,
      });
      await loadDatasets(resp.dataset.id);
      txnInput.value = "";
      resultsSection.hidden = true;
    } catch (err) {
      showError("Upload failed", err.message);
    } finally {
      csvUploadInput.value = "";
    }
  });

  clearSelectionBtn.addEventListener("click", () => {
    state.selectedNodeId = null;
    state.selectedEdgeKey = null;
    if (state.trailData) {
      renderGraph(state.trailData);
      renderInspector();
    }
  });

  svgEl.addEventListener("click", () => {
    if (state.selectedNodeId || state.selectedEdgeKey) {
      state.selectedNodeId = null;
      state.selectedEdgeKey = null;
      renderGraph(state.trailData);
      renderInspector();
    }
  });

  function zoomBy(factor) {
    const vb = state.viewBox;
    const nw = vb.w * factor;
    const nh = vb.h * factor;
    const dx = (vb.w - nw) / 2;
    const dy = (vb.h - nh) / 2;
    setViewBox({ x: vb.x + dx, y: vb.y + dy, w: nw, h: nh });
  }

  zoomInBtn.addEventListener("click", () => zoomBy(0.8));
  zoomOutBtn.addEventListener("click", () => zoomBy(1.25));
  zoomResetBtn.addEventListener("click", () => setViewBox(state.defaultViewBox));

  viewportEl.addEventListener(
    "wheel",
    (evt) => {
      evt.preventDefault();
      zoomBy(evt.deltaY > 0 ? 1.12 : 0.89);
    },
    { passive: false }
  );

  viewportEl.addEventListener("mousedown", (evt) => {
    if (evt.target.closest(".svg-node") || evt.target.closest(".svg-edge")) return;
    state.isDragging = true;
    state.dragStart = {
      x: evt.clientX,
      y: evt.clientY,
      vbX: state.viewBox.x,
      vbY: state.viewBox.y,
    };
  });

  window.addEventListener("mousemove", (evt) => {
    if (!state.isDragging) return;
    const rect = viewportEl.getBoundingClientRect();
    const scaleX = state.viewBox.w / rect.width;
    const scaleY = state.viewBox.h / rect.height;
    const dx = (evt.clientX - state.dragStart.x) * scaleX;
    const dy = (evt.clientY - state.dragStart.y) * scaleY;
    setViewBox({
      ...state.viewBox,
      x: state.dragStart.vbX - dx,
      y: state.dragStart.vbY - dy,
    });
  });

  window.addEventListener("mouseup", () => {
    state.isDragging = false;
  });

  downloadJsonBtn.addEventListener("click", () => {
    if (!state.trailData) return;
    const exported = {
      start_txn_id: state.trailData.start_txn_id,
      accounts: state.trailData.accounts,
      payment_ids: state.trailData.payment_ids,
      bad_rows: state.trailData.bad_rows,
    };
    const blob = new Blob([JSON.stringify(exported, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `trail_${state.trailData.start_txn_id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  });

  aiDiscoverBtn.addEventListener("click", async () => {
    if (!state.currentDatasetId) {
      showError("No dataset loaded", "Upload a transactions CSV file first.");
      return;
    }
    aiPanel.hidden = false;
    aiStatus.textContent = "Scanning dataset and asking qwen2.5:1.5b...";
    aiCards.innerHTML = "";
    aiDiscoverBtn.disabled = true;

    try {
      const data = await fetchJson(`/api/ai/discover?dataset_id=${state.currentDatasetId}`, {
        method: "POST",
      });
      const trails = data.trails || [];
      aiStatus.textContent = `Identified ${trails.length} notable trail(s) — click any card to trace`;
      aiCards.innerHTML = trails
        .map(
          (t) => `
          <button type="button" class="ai-card" data-txn="${escapeHtml(t.start_txn_id)}">
            <div class="ai-card-top">
              <span>${escapeHtml(t.start_txn_id)} · ${escapeHtml(t.pattern)}</span>
              <span class="risk-pill risk-${escapeHtml(t.risk_level)}">${escapeHtml(t.risk_level)}</span>
            </div>
            <p class="ai-card-reason">${escapeHtml(t.reason)}</p>
            <div class="ai-card-meta">
              L${t.metrics.max_layer} · ${t.metrics.accounts_reached} accts · vol ${formatMoney(t.metrics.total_volume)} · returns ${t.metrics.return_to_start_count}
            </div>
          </button>
        `
        )
        .join("");

      aiCards.querySelectorAll(".ai-card").forEach((btn) => {
        btn.addEventListener("click", () => {
          const tid = btn.getAttribute("data-txn");
          txnInput.value = tid;
          runTrace(tid);
        });
      });
    } catch (err) {
      aiStatus.textContent = err.message;
    } finally {
      aiDiscoverBtn.disabled = false;
    }
  });

  aiAskForm.addEventListener("submit", async (evt) => {
    evt.preventDefault();
    const q = aiQuestionInput.value.trim();
    if (!q || !state.currentDatasetId) return;
    aiAnswerBox.hidden = false;
    aiAnswerBox.textContent = "Thinking with qwen2.5:1.5b...";
    try {
      const data = await fetchJson("/api/ai/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dataset_id: state.currentDatasetId, question: q }),
      });
      const pills = (data.referenced_txn_ids || [])
        .map((id) => `<button type="button" class="chip ai-ref-chip" data-txn="${escapeHtml(id)}">${escapeHtml(id)}</button>`)
        .join(" ");
      aiAnswerBox.innerHTML = `<p style="margin:0 0 8px;">${escapeHtml(data.answer)}</p><div class="sample-chips">${pills}</div>`;
      aiAnswerBox.querySelectorAll(".ai-ref-chip").forEach((btn) => {
        btn.addEventListener("click", () => {
          const tid = btn.getAttribute("data-txn");
          txnInput.value = tid;
          runTrace(tid);
        });
      });
    } catch (err) {
      aiAnswerBox.textContent = err.message;
    }
  });

  // Boot
  (async () => {
    try {
      await loadDatasets();
      if (state.currentDatasetId) {
        const firstChip = sampleChips.querySelector(".chip:not(.chip-fail)");
        if (firstChip && firstChip.textContent === "T753254") {
          txnInput.value = "T753254";
          await runTrace("T753254");
        }
      }
    } catch (err) {
      showError("Startup error", err.message);
    }
  })();
})();
