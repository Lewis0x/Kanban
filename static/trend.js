// 版本趋势 tab：tab 切换 + 趋势图渲染。依赖全局 Chart（static/vendor/chart.umd.js）。
if (typeof Chart !== "undefined") {
  Chart.defaults.color = "#87867F";
  Chart.defaults.borderColor = "#EAE8DE";
  Chart.defaults.font.family = '-apple-system, "Segoe UI", "Microsoft YaHei", sans-serif';
  Chart.defaults.plugins.legend.labels.usePointStyle = true;
}

// 明细表多选筛选组件：按钮 + 复选框浮层。同一时刻至多一个浮层展开；
// 点击组件外部关闭所有浮层。全不勾选 = 不过滤该列（回到"全部"）。
const vtMultiFilterRegistry = [];
let vtMultiFilterDocListenerBound = false;

function vtCloseAllMultiFilters(except) {
  vtMultiFilterRegistry.forEach((instance) => {
    if (instance !== except) instance._close();
  });
}

function vtCreateMultiFilter(containerId) {
  const container = document.getElementById(containerId);
  if (!container) return null;
  const label = container.dataset.label || "";

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "multi-filter-btn";

  const menu = document.createElement("div");
  menu.className = "multi-filter-menu hidden";

  const actions = document.createElement("div");
  actions.className = "multi-filter-actions";
  const selectAllBtn = document.createElement("button");
  selectAllBtn.type = "button";
  selectAllBtn.textContent = "全选";
  const clearBtn = document.createElement("button");
  clearBtn.type = "button";
  clearBtn.textContent = "清空";
  actions.appendChild(selectAllBtn);
  actions.appendChild(clearBtn);

  const optionsArea = document.createElement("div");
  optionsArea.className = "multi-filter-options";

  menu.appendChild(actions);
  menu.appendChild(optionsArea);

  container.innerHTML = "";
  container.appendChild(btn);
  container.appendChild(menu);

  let selected = new Set();
  let currentValues = [];
  let changeCallback = null;

  function refreshButtonLabel() {
    btn.textContent = selected.size > 0 ? `${label}：已选 ${selected.size}` : `${label}：全部`;
    btn.classList.toggle("has-selection", selected.size > 0);
  }

  function notifyChange() {
    refreshButtonLabel();
    if (changeCallback) changeCallback();
  }

  function renderOptions() {
    optionsArea.innerHTML = "";
    currentValues.forEach((value) => {
      const optionLabel = document.createElement("label");
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.value = value;
      checkbox.checked = selected.has(value);
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) {
          selected.add(value);
        } else {
          selected.delete(value);
        }
        notifyChange();
      });
      optionLabel.appendChild(checkbox);
      optionLabel.appendChild(document.createTextNode(` ${value}`));
      optionsArea.appendChild(optionLabel);
    });
  }

  selectAllBtn.addEventListener("click", () => {
    selected = new Set(currentValues);
    renderOptions();
    notifyChange();
  });
  clearBtn.addEventListener("click", () => {
    selected = new Set();
    renderOptions();
    notifyChange();
  });

  function open() {
    vtCloseAllMultiFilters(instance);
    menu.classList.remove("hidden");
  }
  function close() {
    menu.classList.add("hidden");
  }

  btn.addEventListener("click", (event) => {
    event.stopPropagation();
    if (menu.classList.contains("hidden")) {
      open();
    } else {
      close();
    }
  });

  const instance = {
    setOptions(values) {
      const previous = selected;
      currentValues = [...values];
      selected = new Set([...previous].filter((v) => currentValues.includes(v)));
      renderOptions();
      refreshButtonLabel();
    },
    getSelected() {
      return new Set(selected);
    },
    onChange(cb) {
      changeCallback = cb;
    },
    _close: close,
  };

  vtMultiFilterRegistry.push(instance);

  if (!vtMultiFilterDocListenerBound) {
    vtMultiFilterDocListenerBound = true;
    document.addEventListener("click", (event) => {
      if (!event.target.closest(".multi-filter")) {
        vtCloseAllMultiFilters(null);
      }
    });
  }

  refreshButtonLabel();
  return instance;
}

const vtElements = {
  tabButtons: document.querySelectorAll(".tab-btn"),
  panels: {
    board: document.getElementById("tab-board"),
    trend: document.getElementById("tab-trend"),
  },
  versionSelect: document.getElementById("vtVersionSelect"),
  daysSelect: document.getElementById("vtDaysSelect"),
  collectBtn: document.getElementById("vtCollectBtn"),
  lastCollected: document.getElementById("vtLastCollected"),
  hint: document.getElementById("vtHint"),
  emptyHint: document.getElementById("vtEmptyHint"),
  dateSelect: document.getElementById("vtDateSelect"),
  detailBody: document.querySelector("#vtDetailTable tbody"),
  detailCount: document.getElementById("vtDetailCount"),
  filterStatus: vtCreateMultiFilter("vtFilterStatus"),
  filterDept: vtCreateMultiFilter("vtFilterDept"),
  filterReq: vtCreateMultiFilter("vtFilterReq"),
  filterAssignee: vtCreateMultiFilter("vtFilterAssignee"),
  filterKeyword: document.getElementById("vtFilterKeyword"),
  kpiTotal: document.getElementById("vtKpiTotal"),
  kpiOpen: document.getElementById("vtKpiOpen"),
  kpiNet: document.getElementById("vtKpiNet"),
  kpiRate: document.getElementById("vtKpiRate"),
  kpiCoverage: document.getElementById("vtKpiCoverage"),
  kpiMilestoneCard: document.getElementById("vtKpiMilestoneCard"),
  kpiMilestoneLabel: document.getElementById("vtKpiMilestoneLabel"),
  kpiMilestone: document.getElementById("vtKpiMilestone"),
  burnBadge: document.getElementById("vtBurnBadge"),
  filterSummary: document.getElementById("vtFilterSummary"),
  jqlPreview: document.getElementById("vtJqlPreview"),
};

const vtState = {
  initialized: false,
  charts: {},
  detailRows: [],
};

// dataviz 验证器 PASS，勿随意改序（白面板，最差相邻 CVD ΔE 19.4，固定顺序分配不按余数循环重染）
const VT_COLORS = [
  "#2563EB", "#059669", "#D97706", "#7C3AED",
  "#E11D48", "#0891B2", "#DB2777", "#65A30D",
];

const VT_CHART_INTERACTION = {
  mode: "index",
  intersect: false,
};

// 堆叠柱只圆化"数据端"：最底层贴基线的下边角、最顶层的上边角；中间层四角为直角
// （否则每段独立圆角会在拼接缝处出现凹陷/露底，见 dataviz marks-and-anatomy.md「square at the baseline」）
function vtStackBorderRadius(index, count) {
  if (count <= 1) return 4;
  if (index === 0) return { topLeft: 0, topRight: 0, bottomLeft: 4, bottomRight: 4 };
  if (index === count - 1) return { topLeft: 4, topRight: 4, bottomLeft: 0, bottomRight: 0 };
  return 0;
}

const vtCenterTextPlugin = {
  id: "vtCenterText",
  afterDraw(chart) {
    const text = chart.options.plugins?.centerText?.text;
    if (!text) return;
    const { ctx, chartArea } = chart;
    const x = (chartArea.left + chartArea.right) / 2;
    const y = (chartArea.top + chartArea.bottom) / 2;
    ctx.save();
    ctx.fillStyle = "#141413";
    ctx.font = '600 24px Georgia, "Songti SC", SimSun, serif';
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, x, y - 4);
    ctx.fillStyle = "#87867F";
    ctx.font = '12px -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif';
    ctx.fillText("当日总数", x, y + 18);
    ctx.restore();
  },
};

function vtActivateTab(name) {
  Object.entries(vtElements.panels).forEach(([key, panel]) => {
    if (panel) panel.classList.toggle("hidden", key !== name);
  });
  vtElements.tabButtons.forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === name));
  if (window.location.hash !== `#${name}`) {
    history.replaceState(null, "", `#${name}`);
  }
  if (name === "trend" && !vtState.initialized) {
    vtState.initialized = true;
    vtInit();
  }
}

async function vtInit() {
  const response = await fetch("/api/version_tracking/versions");
  const data = await response.json();
  const versions = data.versions || [];
  if (!versions.length) {
    vtElements.emptyHint.classList.remove("hidden");
    vtElements.collectBtn.disabled = true;
    return;
  }
  vtElements.versionSelect.innerHTML = "";
  versions.forEach((entry) => {
    const option = document.createElement("option");
    option.value = entry.version;
    option.textContent = `${entry.version}（${entry.snapshot_days}天快照）`;
    vtElements.versionSelect.appendChild(option);
  });
  const configured = String(data.trend_days || 30);
  if ([...vtElements.daysSelect.options].some((o) => o.value === configured)) {
    vtElements.daysSelect.value = configured;
  }
  await vtRefreshTrend();
}

function vtSetHint(text) {
  vtElements.hint.textContent = text || "";
}

function vtClearCharts() {
  Object.values(vtState.charts).forEach((chart) => chart.destroy());
  vtState.charts = {};
  vtState.detailRows = [];
  vtElements.detailBody.innerHTML = "";
  vtElements.dateSelect.innerHTML = "";
  if (vtElements.detailCount) vtElements.detailCount.textContent = "";
  vtResetKpis();
}

function vtMakeChart(canvasId, config) {
  if (vtState.charts[canvasId]) {
    vtState.charts[canvasId].destroy();
  }
  vtState.charts[canvasId] = new Chart(document.getElementById(canvasId), config);
}

function vtDestroyChart(canvasId) {
  if (vtState.charts[canvasId]) {
    vtState.charts[canvasId].destroy();
    delete vtState.charts[canvasId];
  }
}

function vtResetKpis() {
  [
    vtElements.kpiTotal,
    vtElements.kpiOpen,
    vtElements.kpiNet,
    vtElements.kpiRate,
    vtElements.kpiCoverage,
    vtElements.kpiMilestone,
  ].forEach((el) => {
    if (el) el.textContent = "-";
  });
  vtElements.kpiNet?.classList.remove("kpi-bad", "kpi-good");
  vtElements.kpiMilestoneCard?.classList.add("hidden");
  vtElements.burnBadge?.classList.add("hidden");
}

// 当前筛选摘要：选中的版本 + 天数窗口 + 最新快照采集时用的原始 JQL（回答"这些数字是在统计什么"）
function vtRenderFilterSummary(version, days, jql) {
  if (vtElements.filterSummary) {
    vtElements.filterSummary.textContent = version ? `${version} · 最近${days}天` : "-";
  }
  if (vtElements.jqlPreview) {
    vtElements.jqlPreview.textContent = jql || "-";
  }
}

function vtFormatSigned(value) {
  const num = Number(value) || 0;
  return num > 0 ? `+${num}` : `${num}`;
}

// kpis: /insights 的 kpis 字段（open/net_change/resolution_rate/coverage_rate/milestone_name/days_to_milestone）
function vtFillKpis(kpis) {
  if (!kpis) {
    vtResetKpis();
    return;
  }
  vtElements.kpiTotal.textContent = String(kpis.total ?? 0);
  vtElements.kpiOpen.textContent = String(kpis.open ?? 0);
  const net = kpis.net_change ?? 0;
  vtElements.kpiNet.textContent = vtFormatSigned(net);
  vtElements.kpiNet.classList.toggle("kpi-bad", net > 0);
  vtElements.kpiNet.classList.toggle("kpi-good", net < 0);
  vtElements.kpiRate.textContent = `${kpis.resolution_rate ?? 0}%`;
  vtElements.kpiCoverage.textContent = `${kpis.coverage_rate ?? 0}%`;
  if (kpis.milestone_name && kpis.days_to_milestone !== null && kpis.days_to_milestone !== undefined) {
    vtElements.kpiMilestoneCard.classList.remove("hidden");
    vtElements.kpiMilestoneLabel.textContent = `距「${kpis.milestone_name}」`;
    vtElements.kpiMilestone.textContent = `${kpis.days_to_milestone}天`;
  } else {
    vtElements.kpiMilestoneCard.classList.add("hidden");
  }
}

function vtShortDates(labels) {
  return labels.map((date) => date.slice(5));
}

function vtPointRadius(labels) {
  return labels.length <= 1 ? 5 : 3;
}

function vtLineOptions(labels) {
  return {
    responsive: true,
    maintainAspectRatio: false,
    interaction: VT_CHART_INTERACTION,
    plugins: {
      tooltip: { mode: "index", intersect: false },
    },
    scales: {
      x: {
        ticks: {
          callback(value) {
            return vtShortDates(labels)[value] || labels[value] || value;
          },
        },
      },
      y: {
        beginAtZero: true,
        ticks: { precision: 0 },
      },
    },
  };
}

function vtLineDatasets(seriesMap) {
  return Object.entries(seriesMap).map(([label, values], index) => ({
    label,
    data: values,
    borderColor: VT_COLORS[index % VT_COLORS.length],
    backgroundColor: VT_COLORS[index % VT_COLORS.length],
    fill: false,
    borderWidth: 2,
    pointRadius: vtPointRadius(values),
    pointHoverRadius: vtPointRadius(values) + 2,
    tension: 0.2,
  }));
}

function vtStackedBarConfig(labels, seriesMap) {
  return {
    type: "bar",
    data: {
      labels,
      datasets: (() => {
        const entries = Object.entries(seriesMap);
        return entries.map(([label, values], index) => ({
          label,
          data: values,
          backgroundColor: VT_COLORS[index % VT_COLORS.length],
          borderColor: "#FFFFFF",
          borderWidth: 2,
          borderSkipped: false,
          borderRadius: vtStackBorderRadius(index, entries.length),
          barPercentage: 0.72,
          categoryPercentage: 0.78,
          maxBarThickness: 24,
        }));
      })(),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: VT_CHART_INTERACTION,
      plugins: {
        tooltip: { mode: "index", intersect: false },
      },
      scales: {
        x: {
          stacked: true,
          ticks: {
            callback(value) {
              return vtShortDates(labels)[value] || labels[value] || value;
            },
          },
        },
        y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } },
      },
    },
  };
}

const VT_TOTAL_CHART_COLORS = {
  总问题数: "#141413",
  已解决: "#059669",
  进行中: "#D97706",
  待处理: "#64748B",
};

// 降级渲染：/insights 拿不到时回退到 /trend 原有口径，保证页面不白屏（DESIGN.md 附：版本驾驶舱 §前端）
function vtRenderLegacyCharts(trend) {
  vtResetKpis();
  vtDestroyChart("vtBurnChart");
  vtDestroyChart("vtFlowChart");
  const labels = trend.dates || [];
  vtMakeChart("vtTotalChart", {
    type: "line",
    data: {
      labels,
      datasets: Object.entries({
        总问题数: trend.total_issues,
        已解决: trend.resolved,
        进行中: trend.in_progress,
        待处理: trend.todo,
      }).map(([label, values]) => ({
        label,
        data: values,
        borderColor: VT_TOTAL_CHART_COLORS[label],
        backgroundColor: VT_TOTAL_CHART_COLORS[label],
        fill: false,
        borderWidth: 2,
        pointRadius: vtPointRadius(labels),
        pointHoverRadius: vtPointRadius(labels) + 2,
        tension: 0.2,
      })),
    },
    options: vtLineOptions(labels),
  });
  vtMakeChart("vtDeptChart", {
    type: "line",
    data: { labels, datasets: vtLineDatasets(trend.department_trends || {}) },
    options: vtLineOptions(labels),
  });
  const latestDepts = trend.latest?.department_counts || {};
  const latestDeptTotal = Object.values(latestDepts).reduce((sum, value) => sum + Number(value || 0), 0);
  vtMakeChart("vtDeptPie", {
    type: "doughnut",
    data: {
      labels: Object.keys(latestDepts),
      datasets: [
        {
          data: Object.values(latestDepts),
          backgroundColor: Object.keys(latestDepts).map((_, i) => VT_COLORS[i % VT_COLORS.length]),
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: "62%",
      plugins: {
        centerText: { text: String(latestDeptTotal) },
      },
    },
    plugins: [vtCenterTextPlugin],
  });
  vtMakeChart("vtStatusChart", vtStackedBarConfig(labels, trend.status_trends || {}));
  vtMakeChart("vtReqChart", vtStackedBarConfig(labels, trend.requirement_status_trends || {}));
}

// 里程碑竖线：afterDraw 内联插件（不引第三方 annotation 库），挂到 vtTotalChart / vtBurnChart
function vtMilestoneAnnotationPlugin(milestones) {
  return {
    id: "vtMilestoneLines",
    afterDraw(chart) {
      if (!milestones || !milestones.length) return;
      const { ctx, chartArea, scales } = chart;
      const xScale = scales.x;
      const labels = chart.data.labels || [];
      milestones.forEach((milestone) => {
        const idx = labels.indexOf(milestone.date);
        if (idx === -1) return;
        const x = xScale.getPixelForValue(idx);
        if (x < chartArea.left || x > chartArea.right) return;
        ctx.save();
        ctx.strokeStyle = "#E11D48";
        ctx.setLineDash([4, 4]);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x, chartArea.top);
        ctx.lineTo(x, chartArea.bottom);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = "#E11D48";
        ctx.font = '11px -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif';
        ctx.textAlign = "center";
        ctx.fillText(milestone.name || "", x, Math.max(chartArea.top - 4, 10));
        ctx.restore();
      });
    },
  };
}

// 图①：构成守恒堆叠面积（已解决/进行中/待处理/其他），沿用 vtLineOptions 轴与交互规格 + y 轴 stacked
const VT_STACKED_STATUS_SERIES = [
  { key: "resolved", label: "已解决", color: "#059669" },
  { key: "in_progress", label: "进行中", color: "#D97706" },
  { key: "todo", label: "待处理", color: "#64748B" },
  { key: "other", label: "其他", color: "#DB2777" },
];

function vtRenderTotalChart(labels, stackedStatus, milestonePlugin) {
  const options = vtLineOptions(labels);
  options.scales.x.stacked = true;
  options.scales.y.stacked = true;
  vtMakeChart("vtTotalChart", {
    type: "line",
    data: {
      labels,
      datasets: VT_STACKED_STATUS_SERIES.map(({ key, label, color }) => ({
        label,
        data: stackedStatus[key] || [],
        borderColor: color,
        // ~55% alpha：堆叠面积各段互不重叠，需要足够不透明才能读成实体色带；
        // 纯 10% wash 只适合非堆叠/可能重叠的图层（见 dataviz marks-and-anatomy.md）
        backgroundColor: `${color}8c`,
        fill: true,
        borderWidth: 2,
        pointRadius: vtPointRadius(labels),
        pointHoverRadius: vtPointRadius(labels) + 2,
        // 堆叠面积用直线段：贝塞尔曲线在堆叠场景下会在拐点处越过累加基线，
        // 造成色带互相"咬入"的渲染瑕疵
        tension: 0,
      })),
    },
    options,
    plugins: [milestonePlugin],
  });
}

// 图②：未解决余量 + 外推虚线（diverging=true 时线色转警示红并亮 vtBurnBadge）
function vtBuildBurnLabels(dates, forecast) {
  const labels = dates.slice();
  if (!forecast) return labels;
  const lastDate = new Date(`${dates[dates.length - 1]}T00:00:00`);
  let extraDays = 0;
  if (forecast.diverging) {
    extraDays = 7;
  } else if (forecast.eta_date) {
    const etaDate = new Date(`${forecast.eta_date}T00:00:00`);
    extraDays = Math.max(0, Math.round((etaDate - lastDate) / 86400000));
  }
  for (let i = 1; i <= extraDays; i += 1) {
    const d = new Date(lastDate);
    d.setDate(d.getDate() + i);
    // 不用 toISOString()：本地时区(UTC+8)零点转 UTC 会回退一天，产生重复日期标签
    const pad = (n) => String(n).padStart(2, "0");
    labels.push(`${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`);
  }
  return labels;
}

function vtRenderBurnChart(dates, openRemaining, forecast, milestonePlugin) {
  const labels = vtBuildBurnLabels(dates, forecast);
  const actualData = dates.map((_, i) => openRemaining[i] ?? null);
  while (actualData.length < labels.length) actualData.push(null);

  const datasets = [
    {
      label: "未解决余量",
      data: actualData,
      borderColor: "#EA580C",
      backgroundColor: "#EA580C",
      borderWidth: 2,
      pointRadius: vtPointRadius(dates),
      pointHoverRadius: vtPointRadius(dates) + 2,
      fill: false,
      tension: 0.2,
    },
  ];

  const diverging = !!(forecast && forecast.diverging);
  if (forecast && labels.length > dates.length) {
    const extraDays = labels.length - dates.length;
    const lastOpen = openRemaining[openRemaining.length - 1] ?? 0;
    const endValue = diverging ? Math.max(0, lastOpen + forecast.slope_per_day * extraDays) : 0;
    const forecastData = labels.map((_, i) => {
      if (i === dates.length - 1) return lastOpen;
      if (i === labels.length - 1) return endValue;
      return null;
    });
    datasets.push({
      label: "外推",
      data: forecastData,
      borderColor: diverging ? "#E11D48" : "#EA580C",
      backgroundColor: diverging ? "#E11D48" : "#EA580C",
      borderWidth: 2,
      borderDash: [6, 4],
      pointRadius: 0,
      fill: false,
      spanGaps: true,
      tension: 0,
    });
  }

  vtElements.burnBadge?.classList.toggle("hidden", !diverging);

  vtMakeChart("vtBurnChart", {
    type: "line",
    data: { labels, datasets },
    options: vtLineOptions(labels),
    plugins: [milestonePlugin],
  });
}

// 图③：每日净流量双向柱（inflow 向上 #E11D48 / outflow 取负向下 #059669），tooltip 列 added/removed/resolved_new
function vtFlowListLine(label, keys) {
  const list = keys || [];
  return `${label}(${list.length}): ${list.slice(0, 5).join(", ") || "-"}`;
}

function vtRenderFlowChart(flow) {
  const labels = flow.map((entry) => entry.date);
  vtMakeChart("vtFlowChart", {
    type: "bar",
    data: {
      labels,
      datasets: [
        {
          label: "流入",
          data: flow.map((entry) => entry.inflow || 0),
          backgroundColor: "#E11D48",
          borderRadius: 4,
          maxBarThickness: 36,
        },
        {
          label: "流出",
          data: flow.map((entry) => -(entry.outflow || 0)),
          backgroundColor: "#059669",
          borderRadius: 4,
          maxBarThickness: 36,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: VT_CHART_INTERACTION,
      plugins: {
        tooltip: {
          mode: "index",
          intersect: false,
          callbacks: {
            afterBody(items) {
              const idx = items[0]?.dataIndex;
              const entry = flow[idx];
              if (!entry) return [];
              return [
                vtFlowListLine("新增", entry.added),
                vtFlowListLine("移出", entry.removed),
                vtFlowListLine("新解决", entry.resolved_new),
              ];
            },
          },
        },
      },
      scales: {
        x: {
          ticks: {
            callback(value) {
              return vtShortDates(labels)[value] || labels[value] || value;
            },
          },
        },
        y: { ticks: { precision: 0 } },
      },
    },
  });
}

// 图⑤：未解决按部门（环形图），中心数字改用 kpis.open（当前未解决），不再是部门加总
function vtRenderDeptPie(deptLatest, openTotal) {
  const labels = Object.keys(deptLatest || {});
  vtMakeChart("vtDeptPie", {
    type: "doughnut",
    data: {
      labels,
      datasets: [
        {
          data: labels.map((key) => deptLatest[key] ?? 0),
          backgroundColor: labels.map((_, i) => VT_COLORS[i % VT_COLORS.length]),
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: "62%",
      plugins: {
        centerText: { text: String(openTotal ?? 0) },
      },
    },
    plugins: [vtCenterTextPlugin],
  });
}

// 图⑥：状态大类分布（5 桶固定色），tooltip afterBody 列该日原始状态明细（/trend 的 status_trends）
const VT_STATUS_BUCKET_ORDER = ["待处理", "进行中", "审核中", "已解决", "其他"];
const VT_STATUS_BUCKET_COLORS = {
  待处理: "#64748B",
  进行中: "#D97706",
  审核中: "#7C3AED",
  已解决: "#059669",
  其他: "#DB2777",
};

function vtRenderStatusBucketChart(labels, bucketTrends, rawStatusTrends) {
  vtMakeChart("vtStatusChart", {
    type: "bar",
    data: {
      labels,
      datasets: VT_STATUS_BUCKET_ORDER.map((name, index) => ({
        label: name,
        data: bucketTrends[name] || [],
        backgroundColor: VT_STATUS_BUCKET_COLORS[name],
        borderColor: "#FFFFFF",
        borderWidth: 2,
        borderSkipped: false,
        borderRadius: vtStackBorderRadius(index, VT_STATUS_BUCKET_ORDER.length),
        barPercentage: 0.72,
        categoryPercentage: 0.78,
        maxBarThickness: 24,
      })),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: VT_CHART_INTERACTION,
      plugins: {
        tooltip: {
          mode: "index",
          intersect: false,
          callbacks: {
            afterBody(items) {
              const idx = items[0]?.dataIndex;
              if (idx === undefined) return [];
              const lines = ["原始状态："];
              Object.entries(rawStatusTrends || {}).forEach(([status, values]) => {
                const count = values[idx] || 0;
                if (count) lines.push(`  ${status}: ${count}`);
              });
              return lines;
            },
          },
        },
      },
      scales: {
        x: {
          stacked: true,
          ticks: {
            callback(value) {
              return vtShortDates(labels)[value] || labels[value] || value;
            },
          },
        },
        y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } },
      },
    },
  });
}

// 图⑦：需求状态占比 100% 堆叠柱，tooltip 同显绝对值（/trend 的 requirement_status_trends）
function vtRenderReqChart(labels, pctTrends, rawTrends) {
  vtMakeChart("vtReqChart", {
    type: "bar",
    data: {
      labels,
      datasets: (() => {
        const entries = Object.entries(pctTrends);
        return entries.map(([label, values], index) => ({
          label,
          data: values,
          backgroundColor: VT_COLORS[index % VT_COLORS.length],
          borderColor: "#FFFFFF",
          borderWidth: 2,
          borderSkipped: false,
          borderRadius: vtStackBorderRadius(index, entries.length),
          barPercentage: 0.72,
          categoryPercentage: 0.78,
          maxBarThickness: 24,
        }));
      })(),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: VT_CHART_INTERACTION,
      plugins: {
        tooltip: {
          mode: "index",
          intersect: false,
          callbacks: {
            label(context) {
              const idx = context.dataIndex;
              const raw = (rawTrends[context.dataset.label] || [])[idx] ?? 0;
              return `${context.dataset.label}: ${context.formattedValue}% (${raw})`;
            },
          },
        },
      },
      scales: {
        x: {
          stacked: true,
          ticks: {
            callback(value) {
              return vtShortDates(labels)[value] || labels[value] || value;
            },
          },
        },
        y: { stacked: true, beginAtZero: true, max: 100, ticks: { precision: 0, callback: (v) => `${v}%` } },
      },
    },
  });
}

// 主渲染路径：/insights 可用时的驾驶舱视图（KPI + 7 图 + 里程碑竖线）
function vtRenderInsightCharts(trend, insights) {
  const labels = insights.dates || trend.dates || [];
  const milestonePlugin = vtMilestoneAnnotationPlugin(insights.milestones || []);

  vtFillKpis(insights.kpis || {});

  vtRenderTotalChart(labels, insights.stacked_status || {}, milestonePlugin);
  vtRenderBurnChart(insights.dates || [], insights.open_remaining || [], insights.forecast, milestonePlugin);
  vtRenderFlowChart(insights.flow || []);
  vtMakeChart("vtDeptChart", {
    type: "line",
    data: { labels, datasets: vtLineDatasets(insights.dept_open_trends || {}) },
    options: vtLineOptions(labels),
  });
  vtRenderDeptPie(insights.dept_open_latest || {}, insights.kpis?.open);
  vtRenderStatusBucketChart(labels, insights.status_bucket_trends || {}, trend.status_trends || {});
  vtRenderReqChart(labels, insights.requirement_pct_trends || {}, trend.requirement_status_trends || {});
}

function vtRebuildDetailFilterOptions(rows) {
  const fieldFilters = [
    [vtElements.filterStatus, "status"],
    [vtElements.filterDept, "department"],
    [vtElements.filterReq, "requirement_status"],
    [vtElements.filterAssignee, "assignee"],
  ];
  fieldFilters.forEach(([instance, field]) => {
    if (!instance) return;
    const values = [...new Set(rows.map((row) => row[field]).filter((value) => value))].sort();
    instance.setOptions(values);
  });
}

function vtApplyDetailFilters() {
  const statusSelected = vtElements.filterStatus?.getSelected() || new Set();
  const deptSelected = vtElements.filterDept?.getSelected() || new Set();
  const reqSelected = vtElements.filterReq?.getSelected() || new Set();
  const assigneeSelected = vtElements.filterAssignee?.getSelected() || new Set();
  const keyword = (vtElements.filterKeyword?.value || "").trim().toLowerCase();

  const hasFilter = Boolean(
    statusSelected.size || deptSelected.size || reqSelected.size || assigneeSelected.size || keyword
  );

  const filtered = vtState.detailRows.filter((row) => {
    if (statusSelected.size && !statusSelected.has(row.status)) return false;
    if (deptSelected.size && !deptSelected.has(row.department)) return false;
    if (reqSelected.size && !reqSelected.has(row.requirement_status)) return false;
    if (assigneeSelected.size && !assigneeSelected.has(row.assignee)) return false;
    if (keyword) {
      const key = (row.key || "").toLowerCase();
      const summary = (row.summary || "").toLowerCase();
      if (!key.includes(keyword) && !summary.includes(keyword)) return false;
    }
    return true;
  });

  vtElements.detailBody.innerHTML = "";
  filtered.forEach((row) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><a href="${row.url || "#"}" target="_blank">${row.key || "-"}</a></td>
      <td>${row.summary || "-"}</td>
      <td>${row.status || "-"}</td>
      <td>${row.department || "-"}</td>
      <td>${row.requirement_status || "-"}</td>
      <td>${row.assignee || "-"}</td>
    `;
    vtElements.detailBody.appendChild(tr);
  });

  if (vtElements.detailCount) {
    const total = vtState.detailRows.length;
    vtElements.detailCount.textContent = hasFilter
      ? `共 ${total} 条 · 显示 ${filtered.length} 条`
      : `共 ${total} 条`;
  }
}

async function vtRefreshDetail() {
  const version = vtElements.versionSelect.value;
  const date = vtElements.dateSelect.value;
  if (!version || !date) {
    vtState.detailRows = [];
    vtElements.detailBody.innerHTML = "";
    if (vtElements.detailCount) vtElements.detailCount.textContent = "";
    return;
  }
  const response = await fetch(
    `/api/version_tracking/snapshot?version=${encodeURIComponent(version)}&date=${encodeURIComponent(date)}`
  );
  if (!response.ok) {
    vtState.detailRows = [];
    vtElements.detailBody.innerHTML = "";
    if (vtElements.detailCount) vtElements.detailCount.textContent = "";
    return;
  }
  const data = await response.json();
  vtState.detailRows = data.issues_detail || [];
  vtRebuildDetailFilterOptions(vtState.detailRows);
  vtApplyDetailFilters();
}

async function vtRefreshTrend() {
  const version = vtElements.versionSelect.value;
  if (!version) return;
  const days = vtElements.daysSelect.value;
  const trendUrl = `/api/version_tracking/trend?version=${encodeURIComponent(version)}&days=${encodeURIComponent(days)}`;
  const insightsUrl = `/api/version_tracking/insights?version=${encodeURIComponent(version)}&days=${encodeURIComponent(days)}`;

  // /trend 与 /insights 并行请求；insights 失败只 warn 并降级到旧图集，不阻塞/不白屏
  const [response, insightsResponse] = await Promise.all([
    fetch(trendUrl),
    fetch(insightsUrl).catch((err) => {
      console.warn("version_tracking insights fetch failed", err);
      return null;
    }),
  ]);

  if (response.status === 404) {
    vtClearCharts();
    vtElements.lastCollected.textContent = "最近采集：-";
    vtRenderFilterSummary(version, days, null);
    vtSetHint("该版本暂无快照，请点「采集今日快照」。");
    return;
  }
  if (!response.ok) {
    const error = await response.json();
    vtSetHint(error.error || "趋势加载失败");
    return;
  }
  vtSetHint("");
  const trend = await response.json();

  let insights = null;
  if (insightsResponse && insightsResponse.ok) {
    try {
      insights = await insightsResponse.json();
    } catch (err) {
      console.warn("version_tracking insights parse failed", err);
    }
  } else if (insightsResponse) {
    console.warn(`version_tracking insights request failed: HTTP ${insightsResponse.status}`);
  }

  if (insights) {
    vtRenderInsightCharts(trend, insights);
  } else {
    vtRenderLegacyCharts(trend);
  }
  vtRenderFilterSummary(version, days, insights?.jql || null);

  vtElements.lastCollected.textContent = `最近采集：${trend.latest?.collected_at || "-"}`;
  vtElements.dateSelect.innerHTML = "";
  [...trend.dates].reverse().forEach((date) => {
    const option = document.createElement("option");
    option.value = date;
    option.textContent = date;
    vtElements.dateSelect.appendChild(option);
  });
  await vtRefreshDetail();
}

async function vtCollect() {
  const version = vtElements.versionSelect.value;
  if (!version) return;
  const confirmed = window.confirm(`将连接 JIRA 采集「${version}」今日快照，继续？`);
  if (!confirmed) return;
  const previousLabel = vtElements.collectBtn.textContent;
  vtElements.collectBtn.disabled = true;
  vtElements.collectBtn.textContent = "采集中...";
  try {
    const response = await fetch(
      `/api/version_tracking/collect?version=${encodeURIComponent(version)}&confirmed=true`,
      { method: "POST" }
    );
    if (!response.ok) {
      const error = await response.json();
      vtSetHint(error.error || "采集失败");
      return;
    }
    await vtRefreshTrend();
  } finally {
    vtElements.collectBtn.disabled = false;
    vtElements.collectBtn.textContent = previousLabel;
  }
}

vtElements.tabButtons.forEach((btn) => {
  btn.addEventListener("click", () => vtActivateTab(btn.dataset.tab));
});
vtElements.versionSelect.addEventListener("change", vtRefreshTrend);
vtElements.daysSelect.addEventListener("change", vtRefreshTrend);
vtElements.dateSelect.addEventListener("change", vtRefreshDetail);
vtElements.collectBtn.addEventListener("click", vtCollect);
vtElements.filterStatus?.onChange(vtApplyDetailFilters);
vtElements.filterDept?.onChange(vtApplyDetailFilters);
vtElements.filterReq?.onChange(vtApplyDetailFilters);
vtElements.filterAssignee?.onChange(vtApplyDetailFilters);
vtElements.filterKeyword?.addEventListener("input", vtApplyDetailFilters);

window.addEventListener("load", () => {
  vtActivateTab(window.location.hash === "#trend" ? "trend" : "board");
});
