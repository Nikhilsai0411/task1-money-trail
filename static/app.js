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
  const svgEl = document.getElementById("trail-svg");
  const viewportEl = document.getElementById("graph-viewport");
  const inspectorTitle = document.getElementById("inspector-title");
  const inspectorContent = document.getElementById("inspector-content");
  const clearSelectionBtn = document.getElementById("clear-selection-btn");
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
    selectedNodeId: null,
    selectedEdgeId: null,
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
      state.selectedNodeId = null;
      state.selectedEdgeId = null;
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
    renderGraph(data);
    renderInspector();
    renderTables(data);
  }

  function renderSummary(data) {
    const maxLayer = data.accounts.reduce((acc, item) => Math.max(acc, item.layer), 0);
    const totalVolume = data.edges.reduce((acc, edge) => acc + Number(edge.amount), 0);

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
        <div class="stat-label">Accounts Reached</div>
        <div class="stat-value">${data.accounts.length}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Trail Payments</div>
        <div class="stat-value">${data.payment_ids.length}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Max Layer</div>
        <div class="stat-value">${maxLayer}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Trail Volume / Bad Rows</div>
        <div class="stat-value">${formatMoney(totalVolume)} <span style="font-size:13px;color:var(--text-muted)">/ ${data.bad_rows} bad</span></div>
      </div>
    `;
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

    const defs = createSvgElement("defs");
    const markerForward = createSvgElement("marker", {
      id: "arrow-forward",
      viewBox: "0 0 10 10",
      refX: "9",
      refY: "5",
      markerWidth: "7",
      markerHeight: "7",
      orient: "auto-start-reverse",
    });
    markerForward.appendChild(
      createSvgElement("path", { d: "M 0 1 L 10 5 L 0 9 z", fill: "#2563eb" })
    );

    const markerReturn = createSvgElement("marker", {
      id: "arrow-return",
      viewBox: "0 0 10 10",
      refX: "9",
      refY: "5",
      markerWidth: "7",
      markerHeight: "7",
      orient: "auto-start-reverse",
    });
    markerReturn.appendChild(
      createSvgElement("path", { d: "M 0 1 L 10 5 L 0 9 z", fill: "#c2410c" })
    );

    const markerMuted = createSvgElement("marker", {
      id: "arrow-muted",
      viewBox: "0 0 10 10",
      refX: "9",
      refY: "5",
      markerWidth: "7",
      markerHeight: "7",
      orient: "auto-start-reverse",
    });
    markerMuted.appendChild(
      createSvgElement("path", { d: "M 0 1 L 10 5 L 0 9 z", fill: "#cbd5e1" })
    );

    defs.appendChild(markerForward);
    defs.appendChild(markerReturn);
    defs.appendChild(markerMuted);
    svgEl.appendChild(defs);

    // Group nodes by layer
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
      if (!layersMap.has(acc.layer)) {
        layersMap.set(acc.layer, []);
      }
      layersMap.get(acc.layer).push({ ...acc, isOrigin: false });
    }

    const layerKeys = Array.from(layersMap.keys()).sort((a, b) => a - b);
    const colGap = 290;
    const rowGap = 135;
    const nodeW = 190;
    const nodeH = 78;
    const padX = 70;
    const padY = 90;

    let maxRows = 1;
    for (const key of layerKeys) {
      maxRows = Math.max(maxRows, layersMap.get(key).length);
    }

    const totalHeight = Math.max(480, padY * 2 + (maxRows - 1) * rowGap + nodeH);
    const totalWidth = Math.max(900, padX * 2 + (layerKeys.length - 1) * colGap + nodeW);

    const nodePositions = new Map();
    const layerHeadersGroup = createSvgElement("g");

    layerKeys.forEach((layerNum, colIdx) => {
      const nodes = layersMap.get(layerNum);
      const colX = padX + colIdx * colGap;
      const colHeight = (nodes.length - 1) * rowGap + nodeH;
      const startY = (totalHeight - colHeight) / 2;

      const labelText = layerNum === 0 ? "Origin (S)" : `Layer ${layerNum}`;
      layerHeadersGroup.appendChild(
        createSvgElement("rect", {
          x: colX + 20,
          y: 22,
          width: nodeW - 40,
          height: 28,
          rx: 14,
          fill: layerNum === 0 ? "#e6f7f5" : "#e8f0fe",
          stroke: layerNum === 0 ? "#99f6e4" : "#bfdbfe",
        })
      );
      const headerLabel = createSvgElement(
        "text",
        {
          x: colX + nodeW / 2,
          y: 41,
          "text-anchor": "middle",
          "font-size": "12",
          "font-weight": "700",
          fill: layerNum === 0 ? "#0f766e" : "#1d4ed8",
        },
        labelText
      );
      layerHeadersGroup.appendChild(headerLabel);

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

    // Group edges between identical endpoints to spread overlapping curves
    const pairBuckets = new Map();
    for (const edge of data.edges) {
      const key = `${edge.from_account}__${edge.to_account}`;
      if (!pairBuckets.has(key)) pairBuckets.set(key, []);
      pairBuckets.get(key).push(edge);
    }

    const edgesGroup = createSvgElement("g");
    const edgeLabelsGroup = createSvgElement("g");

    data.edges.forEach((edge, idx) => {
      const fromPos = nodePositions.get(edge.from_account);
      const toPos = nodePositions.get(edge.to_account);
      if (!fromPos || !toPos) return;

      const isEdgeSelected = state.selectedEdgeId === edge.txn_id;
      const isNodeRelated =
        state.selectedNodeId &&
        (edge.from_account === state.selectedNodeId || edge.to_account === state.selectedNodeId);
      const hasAnySelection = Boolean(state.selectedNodeId || state.selectedEdgeId);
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
        // Route backward or same-column edges cleanly below or above nodes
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

      const strokeColor = !highlighted
        ? "#cbd5e1"
        : edge.is_return_to_start
          ? "#c2410c"
          : "#2563eb";
      const markerEnd = !highlighted
        ? "url(#arrow-muted)"
        : edge.is_return_to_start
          ? "url(#arrow-return)"
          : "url(#arrow-forward)";

      const edgeGroup = createSvgElement("g", { class: "svg-edge" });
      const hitPath = createSvgElement("path", {
        d: pathD,
        fill: "none",
        stroke: "transparent",
        "stroke-width": "14",
      });
      const visiblePath = createSvgElement("path", {
        d: pathD,
        fill: "none",
        stroke: strokeColor,
        "stroke-width": isEdgeSelected ? "3.5" : "2.2",
        "stroke-dasharray": edge.is_return_to_start ? "6 4" : "none",
        "marker-end": markerEnd,
      });

      edgeGroup.appendChild(hitPath);
      edgeGroup.appendChild(visiblePath);
      edgeGroup.addEventListener("click", (evt) => {
        evt.stopPropagation();
        state.selectedEdgeId = edge.txn_id;
        state.selectedNodeId = null;
        renderGraph(data);
        renderInspector();
      });
      edgesGroup.appendChild(edgeGroup);

      // Edge label pill (Amount + Date + ID)
      const shortDate = edge.paid_at.slice(5, 16); // MM-DD HH:MM
      const labelTitle = `${edge.txn_id} · ${formatMoney(edge.amount)}`;
      const labelSub = shortDate;
      const boxW = Math.max(labelTitle.length * 6.5 + 16, 122);
      const boxH = 32;

      const labelGroup = createSvgElement("g", {
        class: "svg-edge",
        opacity: highlighted ? "1" : "0.35",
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
            "font-size": "9.5",
            "font-family": "ui-monospace, Consolas, monospace",
            fill: "#5a6b82",
          },
          labelSub
        )
      );
      labelGroup.addEventListener("click", (evt) => {
        evt.stopPropagation();
        state.selectedEdgeId = edge.txn_id;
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
      const isSelected = state.selectedNodeId === node.account;
      const connectedToSelection =
        state.selectedNodeId &&
        data.edges.some(
          (e) =>
            (e.from_account === state.selectedNodeId && e.to_account === node.account) ||
            (e.to_account === state.selectedNodeId && e.from_account === node.account)
        );
      const selectedEdgeTouches =
        state.selectedEdgeId &&
        data.edges.some(
          (e) =>
            e.txn_id === state.selectedEdgeId &&
            (e.from_account === node.account || e.to_account === node.account)
        );
      const hasAnySelection = Boolean(state.selectedNodeId || state.selectedEdgeId);
      const active = !hasAnySelection || isSelected || connectedToSelection || selectedEdgeTouches;

      const g = createSvgElement("g", {
        class: "svg-node",
        opacity: active ? "1" : "0.35",
      });

      const stroke = isSelected
        ? "#1d4ed8"
        : node.isOrigin
          ? "#0f766e"
          : "#94a3b8";
      const fill = node.isOrigin ? "#f0fdfa" : "#ffffff";

      g.appendChild(
        createSvgElement("rect", {
          x: node.x,
          y: node.y,
          width: nodeW,
          height: nodeH,
          rx: 10,
          fill,
          stroke,
          "stroke-width": isSelected ? "2.6" : "1.5",
        })
      );

      // Header strip inside node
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

      const badgeText = node.isOrigin ? "ORIGIN" : `L${node.layer}`;
      g.appendChild(
        createSvgElement("rect", {
          x: node.x + nodeW - 58,
          y: node.y + 9,
          width: 48,
          height: 19,
          rx: 6,
          fill: node.isOrigin ? "#ccfbf1" : "#dbeafe",
        })
      );
      g.appendChild(
        createSvgElement(
          "text",
          {
            x: node.x + nodeW - 34,
            y: node.y + 22,
            "text-anchor": "middle",
            "font-size": "10.5",
            "font-weight": "700",
            "font-family": "ui-monospace, Consolas, monospace",
            fill: node.isOrigin ? "#0f766e" : "#1d4ed8",
          },
          badgeText
        )
      );

      const line1 = node.isOrigin
        ? "Starting sender"
        : `Total: ${formatMoney(node.received_total)}`;
      const line2 = node.isOrigin
        ? `Sent: ${node.first_received_at}`
        : `1st: ${node.first_received_at}`;

      g.appendChild(
        createSvgElement(
          "text",
          {
            x: node.x + 12,
            y: node.y + 45,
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
            y: node.y + 63,
            "font-size": "10.5",
            "font-family": "ui-monospace, Consolas, monospace",
            fill: "#64748b",
          },
          line2
        )
      );

      g.addEventListener("click", (evt) => {
        evt.stopPropagation();
        state.selectedNodeId = node.account;
        state.selectedEdgeId = null;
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

    const hasSelection = Boolean(state.selectedNodeId || state.selectedEdgeId);
    clearSelectionBtn.hidden = !hasSelection;

    if (state.selectedEdgeId) {
      const edge = data.edges.find((e) => e.txn_id === state.selectedEdgeId);
      if (edge) {
        inspectorTitle.textContent = `Payment ${edge.txn_id}`;
        inspectorContent.innerHTML = `
          <div class="kv-list">
            <div class="kv-item"><div class="kv-key">Transaction ID</div><div class="kv-val">${escapeHtml(edge.txn_id)}</div></div>
            <div class="kv-item"><div class="kv-key">Route</div><div class="kv-val">${escapeHtml(edge.from_account)} &rarr; ${escapeHtml(edge.to_account)}</div></div>
            <div class="kv-item"><div class="kv-key">Amount</div><div class="kv-val">${formatMoney(edge.amount)}</div></div>
            <div class="kv-item"><div class="kv-key">Paid At</div><div class="kv-val">${escapeHtml(edge.paid_at)}</div></div>
            <div class="kv-item"><div class="kv-key">Note</div><div class="kv-val">${
              edge.is_return_to_start
                ? "Returns to origin account S (included, S not followed further)"
                : `Layer ${edge.from_layer} to Layer ${edge.to_layer}`
            }</div></div>
          </div>
        `;
        return;
      }
    }

    if (state.selectedNodeId) {
      const accName = state.selectedNodeId;
      const accInfo = data.accounts.find((a) => a.account === accName);
      const isOrigin = accName === data.start_account;
      const incoming = data.edges.filter((e) => e.to_account === accName);
      const outgoing = data.edges.filter((e) => e.from_account === accName);

      inspectorTitle.textContent = `Account ${accName}`;
      inspectorContent.innerHTML = `
        <div class="kv-list">
          <div class="kv-item"><div class="kv-key">Role / Layer</div><div class="kv-val">${isOrigin ? "Origin Sender (S) — not listed in accounts" : `Layer ${accInfo.layer}`}</div></div>
          ${
            isOrigin
              ? `<div class="kv-item"><div class="kv-key">Starting Payment</div><div class="kv-val">${escapeHtml(data.start_txn_id)} at ${escapeHtml(data.start_payment.paid_at)}</div></div>`
              : `<div class="kv-item"><div class="kv-key">First Received At</div><div class="kv-val">${escapeHtml(accInfo.first_received_at)}</div></div>
                 <div class="kv-item"><div class="kv-key">Trail Received Total</div><div class="kv-val">${formatMoney(accInfo.received_total)}</div></div>`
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
        <div class="edge-mini-sub">${escapeHtml(e.from_account)} &rarr; ${escapeHtml(e.to_account)} · ${escapeHtml(e.paid_at)}</div>
      </div>
    `
      )
      .join("");
  }

  function bindMiniEdgeClicks() {
    inspectorContent.querySelectorAll(".edge-mini-card").forEach((el) => {
      el.addEventListener("click", () => {
        state.selectedEdgeId = el.getAttribute("data-txn");
        state.selectedNodeId = null;
        renderGraph(state.trailData);
        renderInspector();
      });
    });
  }

  function renderTables(data) {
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
          <td class="num">${formatMoney(e.amount)}</td>
        </tr>
      `
      )
      .join("");
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  // Event bindings
  trailForm.addEventListener("submit", (evt) => {
    evt.preventDefault();
    runTrace(txnInput.value);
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
    state.selectedEdgeId = null;
    if (state.trailData) {
      renderGraph(state.trailData);
      renderInspector();
    }
  });

  svgEl.addEventListener("click", () => {
    if (state.selectedNodeId || state.selectedEdgeId) {
      state.selectedNodeId = null;
      state.selectedEdgeId = null;
      renderGraph(state.trailData);
      renderInspector();
    }
  });

  // Pan & Zoom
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
