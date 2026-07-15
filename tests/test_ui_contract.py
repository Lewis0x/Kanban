from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_summary_text_can_collapse_by_default():
    html = read_text("templates/index.html")
    js = read_text("static/app.js")
    css = read_text("static/styles.css")

    assert 'id="summaryTextBody" class="summary-text collapsed"' in html
    assert 'id="toggleSummaryBtn"' in html
    assert 'toggleSummaryText' in js
    assert 'summaryTextCollapsed: true' in js
    assert ".summary-text.collapsed textarea" in css


def test_version_trend_charts_have_readable_single_day_and_distribution_defaults():
    js = read_text("static/trend.js")

    assert "vtPointRadius(labels)" in js
    assert "interaction: VT_CHART_INTERACTION" in js
    assert "ticks: { precision: 0" in js
    assert "barPercentage: 0.72" in js
    assert 'type: "doughnut"' in js
    assert "cutout: \"62%\"" in js
    assert "vtCenterTextPlugin" in js


def test_trend_chart_cards_use_stable_canvas_height():
    js = read_text("static/trend.js")
    css = read_text("static/styles.css")

    assert "maintainAspectRatio: false" in js
    assert ".chart-box canvas" in css
    assert "height: 260px !important" in css


def test_version_cockpit_kpi_row_present():
    html = read_text("templates/index.html")
    css = read_text("static/styles.css")
    js = read_text("static/trend.js")

    for kpi_id in ("vtKpiOpen", "vtKpiNet", "vtKpiRate", "vtKpiCoverage", "vtKpiMilestone"):
        assert f'id="{kpi_id}"' in html

    assert 'class="kpi-card hidden" id="vtKpiMilestoneCard"' in html
    assert ".vt-kpi-row" in css
    assert ".kpi-value.kpi-bad" in css
    assert ".kpi-value.kpi-good" in css
    assert "vtFillKpis" in js
    assert "insights.kpis" in js


def test_version_cockpit_new_charts_present():
    html = read_text("templates/index.html")
    js = read_text("static/trend.js")
    css = read_text("static/styles.css")

    assert 'id="vtBurnChart"' in html
    assert 'id="vtFlowChart"' in html
    assert 'id="vtBurnBadge" class="hidden burn-badge"' in html
    assert ".burn-badge" in css

    assert "vtRenderBurnChart" in js
    assert "vtRenderFlowChart" in js
    assert "vtRenderInsightCharts" in js
    assert "vtRenderLegacyCharts" in js
    assert "vtMilestoneAnnotationPlugin" in js


def test_version_cockpit_doughnut_center_uses_kpi_open():
    js = read_text("static/trend.js")

    assert "function vtRenderDeptPie(deptLatest, openTotal)" in js
    assert "centerText: { text: String(openTotal ?? 0) }" in js
    assert "vtRenderDeptPie(insights.dept_open_latest || {}, insights.kpis?.open)" in js


def test_version_cockpit_trend_and_insights_requested_in_parallel():
    js = read_text("static/trend.js")

    assert "Promise.all" in js
    assert "/api/version_tracking/insights" in js
    assert "console.warn" in js


def test_detail_table_column_filters_present():
    html = read_text("templates/index.html")
    js = read_text("static/trend.js")
    css = read_text("static/styles.css")

    for fid in ("vtFilterStatus", "vtFilterDept", "vtFilterReq", "vtFilterAssignee", "vtFilterKeyword", "vtDetailCount"):
        assert f'id="{fid}"' in html
    assert ".detail-filters" in css
    assert "vtApplyDetailFilters" in js
    assert "vtRebuildDetailFilterOptions" in js
    assert "vtState.detailRows" in js
    assert 'class="multi-filter"' in html
    assert "vtCreateMultiFilter" in js
    assert ".multi-filter-menu" in css
