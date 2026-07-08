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
