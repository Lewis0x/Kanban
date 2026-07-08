// 版本趋势 tab：tab 切换 + 趋势图渲染。依赖全局 Chart（static/vendor/chart.umd.js）。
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

const VT_COLORS = [
  "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
  "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac",
];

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

function vtLineDatasets(seriesMap) {
  return Object.entries(seriesMap).map(([label, values], index) => ({
    label,
    data: values,
    borderColor: VT_COLORS[index % VT_COLORS.length],
    backgroundColor: VT_COLORS[index % VT_COLORS.length],
    fill: false,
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
      })),
    },
    options: {
      responsive: true,
      scales: { x: { stacked: true }, y: { stacked: true } },
    },
  };
}

function vtRenderCharts(trend) {
  vtMakeChart("vtTotalChart", {
    type: "line",
    data: {
      labels: trend.dates,
      datasets: vtLineDatasets({
        总问题数: trend.total_issues,
        已解决: trend.resolved,
        进行中: trend.in_progress,
        待处理: trend.todo,
      }),
    },
    options: { responsive: true },
  });
  vtMakeChart("vtDeptChart", {
    type: "line",
    data: { labels: trend.dates, datasets: vtLineDatasets(trend.department_trends || {}) },
    options: { responsive: true },
  });
  const latestDepts = trend.latest?.department_counts || {};
  vtMakeChart("vtDeptPie", {
    type: "pie",
    data: {
      labels: Object.keys(latestDepts),
      datasets: [
        {
          data: Object.values(latestDepts),
          backgroundColor: Object.keys(latestDepts).map((_, i) => VT_COLORS[i % VT_COLORS.length]),
        },
      ],
    },
    options: { responsive: true },
  });
  vtMakeChart("vtStatusChart", vtStackedBarConfig(trend.dates, trend.status_trends || {}));
  vtMakeChart("vtReqChart", vtStackedBarConfig(trend.dates, trend.requirement_status_trends || {}));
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
