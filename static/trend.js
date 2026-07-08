// 版本趋势 tab：tab 切换 + 趋势图渲染。依赖全局 Chart（static/vendor/chart.umd.js）。
if (typeof Chart !== "undefined") {
  Chart.defaults.color = "#87867F";
  Chart.defaults.borderColor = "#EAE8DE";
  Chart.defaults.font.family = '-apple-system, "Segoe UI", "Microsoft YaHei", sans-serif';
  Chart.defaults.plugins.legend.labels.usePointStyle = true;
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
};

const vtState = {
  initialized: false,
  charts: {},
};

// dataviz 验证器 PASS，勿随意改序（白面板，最差相邻 CVD ΔE 28.6，固定顺序分配不按余数循环重染）
const VT_COLORS = [
  "#C96442", "#0E9384", "#B8860B", "#7C5CBF",
  "#4F8A3D", "#3F7FC2", "#A63D40", "#C2588F",
];

const VT_CHART_INTERACTION = {
  mode: "index",
  intersect: false,
};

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
  vtElements.detailBody.innerHTML = "";
  vtElements.dateSelect.innerHTML = "";
}

function vtMakeChart(canvasId, config) {
  if (vtState.charts[canvasId]) {
    vtState.charts[canvasId].destroy();
  }
  vtState.charts[canvasId] = new Chart(document.getElementById(canvasId), config);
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
      datasets: Object.entries(seriesMap).map(([label, values], index) => ({
        label,
        data: values,
        backgroundColor: VT_COLORS[index % VT_COLORS.length],
        borderColor: "#FFFFFF",
        borderWidth: 2,
        borderSkipped: false,
        borderRadius: 4,
        barPercentage: 0.72,
        categoryPercentage: 0.78,
        maxBarThickness: 36,
      })),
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
  已解决: "#4F8A3D",
  进行中: "#B8860B",
  待处理: "#87867F",
};

function vtRenderCharts(trend) {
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

async function vtRefreshDetail() {
  const version = vtElements.versionSelect.value;
  const date = vtElements.dateSelect.value;
  vtElements.detailBody.innerHTML = "";
  if (!version || !date) return;
  const response = await fetch(
    `/api/version_tracking/snapshot?version=${encodeURIComponent(version)}&date=${encodeURIComponent(date)}`
  );
  if (!response.ok) return;
  const data = await response.json();
  (data.issues_detail || []).forEach((row) => {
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
}

async function vtRefreshTrend() {
  const version = vtElements.versionSelect.value;
  if (!version) return;
  const days = vtElements.daysSelect.value;
  const response = await fetch(
    `/api/version_tracking/trend?version=${encodeURIComponent(version)}&days=${encodeURIComponent(days)}`
  );
  if (response.status === 404) {
    vtClearCharts();
    vtElements.lastCollected.textContent = "最近采集：-";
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
  vtRenderCharts(trend);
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

window.addEventListener("load", () => {
  vtActivateTab(window.location.hash === "#trend" ? "trend" : "board");
});
