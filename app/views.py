from collections import Counter, defaultdict
from datetime import datetime, UTC
from math import cos, hypot, isfinite, sin, sqrt
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import json
import queue
import re
import threading
import time

from sqlalchemy import desc, func, or_

from flask import Blueprint, Response, abort, current_app, has_request_context, jsonify, redirect, render_template, request, session, stream_with_context, url_for

from app import db
from app.health_dynamics.exploration_briefs import load_or_create_exploration_brief
from app.health_dynamics.executive_briefs import build_dashboard_verified_insights, load_or_create_executive_brief
from app.health_dynamics.explorations import (
    EXPLORE_SCREENING_METRICS, build_exploration_context,
    load_bp_exploration_movements, load_tg_hdl_exploration_movements,
)
from app.health_dynamics.person_summaries import load_or_create_person_health_summary
from app.health_dynamics.localization import (
    build_dashboard_copy,
    build_explore_copy,
    build_forecast_copy,
    build_participation_copy,
    get_current_locale,
    localized_metric_label,
    translate,
)
from app.health_dynamics.insight_rules import (
    build_verified_insight_payload,
    build_verified_insight_packets,
    select_top_priority_insights,
)
from analytics.participation import build_participation_analysis
from analytics.participation import build_participation_api_response
from analytics.participation import PARTICIPATION_MEASURES
from analytics.markov_forecast import (
    build_interpretation as build_forecast_interpretation,
    build_transition_probabilities,
    forecast_next_state,
    load_current_state_counts,
)
from analytics.health_profile import PROFILE_INDICATORS, TG_HDL_RATIO, TG_HDL_RESEARCH_CUTOFF, build_health_profile, load_tg_hdl_ratios
from analytics.organization_scope import snapshot_scope, measurement_scope, trajectory_scope, visit_organization_labels
from analytics.visual_insights import build_summary_visual_candidates, select_visual_insight
from analytics.llm_client import (
    LocalLLMError,
    answer_dashboard_question,
    check_ai_service_availability,
    generate_dashboard_summary,
    generate_exploration_brief,
    generate_forecast_interpretation,
)
from analytics.narrative_generator import generate_executive_summary
from analytics.risk_rules import BMI_NORMAL_MIN, BMI_OBESITY_MIN, BMI_OVERWEIGHT_MIN, HIGHER_IS_BETTER, THRESHOLD_RULES, classify_screening_bp, classify_status
from analytics.yoy_brief import DASHBOARD_HIDDEN_MEASURES, YOY_MEASURE_CODES, generate_yoy_brief as generate_year_brief, load_available_years, load_selected_year_movements, load_snapshot_population, load_year_measure_maps
from app.models import (
    DimCampus,
    DimDate,
    DimMeasure,
    DimPerson,
    DimOrganization,
    ExecutiveBrief,
    FactCheckupMeasurement,
    FactDataQuality,
    FactHealthArchetype,
    FactPopulationForecast,
    FactHealthTrajectory,
    FactPersonCheckupSnapshot,
    OrganizationCampusMapping,
)

main_bp = Blueprint("main", __name__)
_AI_STATUS_LOCK = threading.Lock()
_AI_STATUS_CACHE = None
_AI_STATUS_CACHE_AT = 0.0


def selected_organization():
    raw = request.args.get("organization_id")
    if raw is None:
        return None
    try:
        key = int(raw)
    except ValueError:
        abort(400, description="Invalid organization identifier.")
    organization = db.session.get(DimOrganization, key)
    if organization is None:
        abort(404, description="Organization not found.")
    return organization


def selected_organization_key():
    organization = selected_organization() if has_request_context() else None
    return organization.organization_key if organization else None


def executive_organization_id():
    key = selected_organization_key()
    return str(key) if key is not None else None


@main_bp.context_processor
def organization_template_context():
    organization = selected_organization()
    return dict(selected_organization=organization,
                selected_organization_id=organization.organization_key if organization else None)


def current_reporting_year():
    return datetime.now(ZoneInfo("Asia/Bangkok")).year


def remember_dashboard_years(year, previous):
    if (request.args.get("year") or request.args.get("previous_year")) and request.headers.get("HX-Request") != "true":
        selection = {"year": year, "previous_year": previous}
        if session.get("dashboard_years") != selection:
            session["dashboard_years"] = selection


def dashboard_year_scope():
    years = load_available_years(organization_key=selected_organization_key())
    current_year = current_reporting_year()
    raw_year = request.args.get("year")
    raw_previous = request.args.get("previous_year")
    saved = session.get("dashboard_years", {})
    saved_year = saved.get("year")
    try:
        year = int(raw_year) if raw_year else (
            saved_year if saved_year in years or saved_year == current_year else current_year
        )
        if year not in years and year != current_year:
            raise ValueError()
        earlier = [value for value in years if year is not None and value < year]
        saved_previous = saved.get("previous_year")
        previous = int(raw_previous) if raw_previous else (
            saved_previous if year == saved_year and saved_previous in earlier else (earlier[-1] if earlier else None)
        )
        if previous is not None and previous not in earlier:
            raise ValueError()
    except ValueError:
        abort(400, description="Choose an available reporting year and an earlier comparison year.")
    return sorted(set(years) | {current_year}), year, previous


def generate_yoy_brief(*, locale="en", include_participation=True):
    if not has_request_context():
        return generate_year_brief(locale=locale, include_participation=include_participation)
    _, year, previous = dashboard_year_scope()
    return generate_year_brief(locale=locale, year=year, previous_year=previous,
        organization_key=selected_organization_key(), include_participation=include_participation)


def health_profile_context():
    indicator = request.args.get("indicator", "BMI")
    if indicator not in PROFILE_INDICATORS:
        abort(400, description="Choose a supported health indicator.")
    _, year, _ = dashboard_year_scope()
    profile = build_health_profile(year=year, indicator=indicator, locale=get_current_locale(),
        organization_key=selected_organization_key(),
        minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5))
    profile["archetypes"] = build_health_profile_archetypes(
        year=year, indicator=indicator, locale=get_current_locale(),
        organization_key=selected_organization_key(),
        minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5))
    return profile


def build_health_profile_archetypes(*, year, indicator, locale="en", organization_key=None, minimum_cell_size=5):
    """Build a parameter-specific archetype percentage chart for the profile card."""
    from analytics.health_profile import STATUS_PROFILE_INDICATORS
    from analytics.trajectory_archetypes import classify_archetype
    from sqlalchemy.orm import aliased

    thai = locale == "th"
    if indicator not in STATUS_PROFILE_INDICATORS:
        return {"available": False, "message": "", "sankey": {"available": False}}
    participants = load_snapshot_population(year, organization_key=organization_key)
    year_order = [report_year for report_year in load_available_years(organization_key=organization_key)
                  if year - 4 <= report_year <= year]
    groups = defaultdict(list)
    person_year_statuses = defaultdict(dict)
    person_year_values = defaultdict(dict)
    from_date = aliased(DimDate)
    to_date = aliased(DimDate)
    query = db.session.query(FactHealthTrajectory, from_date.checkup_year, to_date.checkup_year).join(
        from_date, FactHealthTrajectory.from_date_key == from_date.date_key
    ).join(to_date, FactHealthTrajectory.to_date_key == to_date.date_key).join(
        DimMeasure, FactHealthTrajectory.measure_key == DimMeasure.measure_key
    ).filter(
        DimMeasure.measure_code == indicator,
        trajectory_scope(organization_key),
    ).order_by(to_date.checkup_date, FactHealthTrajectory.trajectory_key)
    for row, from_year, to_year in query:
        if row.person_key not in participants or to_year > year:
            continue
        groups[row.person_key].append(row)
        yearly = person_year_statuses[row.person_key]
        yearly.setdefault(from_year, row.previous_status)
        yearly[to_year] = row.current_status
        values = person_year_values[row.person_key]
        values.setdefault(from_year, row.previous_value)
        values[to_year] = row.current_value
    category_names = ["Stable Healthy", "Emerging Risk", "Progressive Deterioration",
                      "Chronic High Risk", "Recovering", "Fluctuating", "Insufficient Data"]
    archetypes_by_person = {person_key: classify_archetype(person_rows)[0]
                            for person_key, person_rows in groups.items()}
    counts = Counter(archetypes_by_person.values())
    pie_suppressed = any(0 < counts[name] < minimum_cell_size for name in category_names)
    labels = {
        "Stable Healthy": "คงสุขภาพดี" if thai else "Stable Healthy",
        "Emerging Risk": "เริ่มมีความเสี่ยง" if thai else "Emerging Risk",
        "Progressive Deterioration": "แย่ลงต่อเนื่อง" if thai else "Progressive Deterioration",
        "Chronic High Risk": "เสี่ยงสูงเรื้อรัง" if thai else "Chronic High Risk",
        "Recovering": "ฟื้นตัว" if thai else "Recovering",
        "Fluctuating": "ผันผวน" if thai else "Fluctuating",
        "Insufficient Data": "ข้อมูลไม่เพียงพอ" if thai else "Insufficient Data",
    }
    colors = {"Stable Healthy": "#0f766e", "Emerging Risk": "#b7791f",
              "Progressive Deterioration": "#c2414b", "Chronic High Risk": "#922743",
              "Recovering": "#4d78d0", "Fluctuating": "#8558d1", "Insufficient Data": "#94a3b8"}
    total = sum(counts.values())
    rows = [dict(archetype=name, label=labels[name], count=counts[name], share=counts[name] / total,
                 color=colors[name],
                 cohort="บุคลากร" if thai else "Participants")
            for name in category_names if counts[name]]
    status_order = ["abnormal", "borderline", "normal", "unknown"]
    status_labels = {
        "normal": "ปกติ" if thai else "Normal",
        "borderline": "เฝ้าระวัง" if thai else "Borderline",
        "abnormal": "ผิดปกติ" if thai else "Abnormal",
        "unknown": "ไม่ทราบ" if thai else "Unknown",
    }
    status_colors = {"normal": "#0f766e", "borderline": "#b7791f",
                     "abnormal": "#c2414b", "unknown": "#94a3b8", "other": "#64748b"}
    depth_by_year = {report_year: depth for depth, report_year in enumerate(year_order)}
    transition_counts = Counter()
    transitions_by_archetype = defaultdict(Counter)
    for person_key, yearly in person_year_statuses.items():
        archetype = archetypes_by_person.get(person_key)
        if archetype is None:
            continue
        observed_years = sorted(yearly)
        for from_year, to_year in zip(observed_years, observed_years[1:]):
            if from_year not in depth_by_year or to_year not in depth_by_year:
                continue
            before, after = yearly[from_year], yearly[to_year]
            if before in status_order and after in status_order:
                key = (from_year, before, to_year, after)
                transition_counts[key] += 1
                transitions_by_archetype[archetype][key] += 1

    def make_distribution(archetype=None):
        yearly_values = defaultdict(list)
        for person_key, person_archetype in archetypes_by_person.items():
            if archetype is not None and person_archetype != archetype:
                continue
            for report_year, value in person_year_values[person_key].items():
                if value is not None and isfinite(value):
                    yearly_values[report_year].append(value)
        def percentile(values, fraction):
            position = (len(values) - 1) * fraction
            lower, upper = int(position), min(int(position) + 1, len(values) - 1)
            weight = position - lower
            return values[lower] * (1 - weight) + values[upper] * weight
        return {
            "years": year_order,
            "minimumCellSize": minimum_cell_size,
            "suppressedYears": [report_year for report_year in year_order
                                if 0 < len(yearly_values[report_year]) < minimum_cell_size],
            "data": [([min(values), percentile(values, .25), percentile(values, .5),
                       percentile(values, .75), max(values)]
                      if len(values := sorted(yearly_values[report_year])) >= minimum_cell_size else None)
                     for report_year in year_order],
            "indicatorLabel": localized_metric_label(indicator, locale=locale),
        }

    def make_sankey(counter, archetype=None):
        flows, privacy_limited = [], False
        by_year_pair = defaultdict(list)
        for (from_year, before, to_year, after), count in counter.items():
            by_year_pair[(from_year, to_year)].append((before, after, count))
        for (from_year, to_year), transitions in sorted(by_year_pair.items()):
            for before, after, count in transitions:
                if count >= minimum_cell_size:
                    flows.append(dict(source=f"{from_year}::{before}", target=f"{to_year}::{after}",
                                      source_label=status_labels[before], target_label=status_labels[after],
                                      source_year=from_year, target_year=to_year,
                                      source_status=before, target_status=after, value=count))
                else:
                    privacy_limited = True
            small = [(before, after, count) for before, after, count in transitions
                     if count < minimum_cell_size]
            small_total = sum(count for _, _, count in small)
            if len(small) >= 2 and small_total >= minimum_cell_size:
                flows.append(dict(source=f"{from_year}::other", target=f"{to_year}::other",
                                  source_label="อื่น ๆ" if thai else "Other",
                                  target_label="อื่น ๆ" if thai else "Other",
                                  source_year=from_year, target_year=to_year,
                                  source_status="other", target_status="other", value=small_total))
        node_statuses = {}
        for flow in flows:
            node_statuses[flow["source"]] = (flow["source_status"], flow["source_label"], flow["source_year"])
            node_statuses[flow["target"]] = (flow["target_status"], flow["target_label"], flow["target_year"])
        status_rank = {status: rank for rank, status in enumerate(status_order + ["other"])}
        chart = {"available": bool(flows), "years": year_order,
                 "nodes": [dict(name=name, depth=depth_by_year.get(node_year, 0),
                                sortOrder=status_rank.get(status, len(status_rank)), label=label,
                                itemStyle={"color": status_colors[status]})
                           for name, (status, label, node_year) in sorted(
                               node_statuses.items(),
                               key=lambda item: (item[1][2], status_rank.get(item[1][0], len(status_rank))))],
                 "links": [dict(source=flow["source"], target=flow["target"], value=flow["value"],
                                sourceLabel=f"{flow['source_year']} · {flow['source_label']}",
                                targetLabel=f"{flow['target_year']} · {flow['target_label']}")
                           for flow in flows]}
        chart["distribution"] = make_distribution(archetype)
        if privacy_limited:
            chart["message"] = ("การเปลี่ยนแปลงกลุ่มเล็กถูกรวมเป็น ‘อื่น ๆ’ หรือซ่อนไว้เพื่อความเป็นส่วนตัว" if thai
                                else "Some small transitions are grouped as ‘Other’ or omitted for privacy.")
        return chart

    sankey = make_sankey(transition_counts)
    sankey["by_archetype"] = {name: make_sankey(counter, archetype=name)
                              for name, counter in transitions_by_archetype.items()}
    if not groups:
        return {"available": False, "message": "", "sankey": sankey}
    if pie_suppressed:
        return {"available": False, "message": (
            "ซ่อนกราฟเนื่องจากบางกลุ่มมีจำนวนน้อยเกินไป" if thai
            else "The chart is hidden because one or more groups are too small to display."), "sankey": sankey}
    return {"available": True, "total": total, "rows": rows, "spec": {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "data": {"values": rows}, "width": "container", "height": 90,
        "mark": {"type": "bar", "cornerRadius": 5, "stroke": "#fff", "strokeWidth": 2},
        "encoding": {
            "x": {"field": "count", "type": "quantitative", "stack": "normalize",
                  "axis": {"format": ".0%", "title": "สัดส่วน" if thai else "Share"}},
            "y": {"field": "cohort", "type": "nominal", "axis": None, "title": None},
            "color": {"field": "label", "type": "nominal",
                      "legend": {"title": "เส้นทางสุขภาพ" if thai else "Health journey", "orient": "bottom", "columns": 2, "labelLimit": 220},
                      "scale": {"domain": [labels[name] for name in category_names], "range": [colors[name] for name in category_names]}},
            "tooltip": [{"field": "label", "title": "รูปแบบสุขภาพ" if thai else "Health archetype"},
                        {"field": "count", "type": "quantitative", "title": "คน" if thai else "Participants"},
                        {"field": "share", "type": "quantitative", "format": ".1%", "title": "%"}],
        },
        "config": {"view": {"stroke": None}, "font": "sans-serif", "background": "transparent"},
    }, "sankey": sankey}


@main_bp.route("/dashboard/health-profile")
def dashboard_health_profile():
    _, year, previous = dashboard_year_scope()
    return render_template("_health_profile_card.html", health_profile=health_profile_context(),
        selected_year=year, comparison_year=previous)


@main_bp.route("/dashboard/ncd-screening")
def dashboard_ncd_screening():
    _, year, previous = dashboard_year_scope()
    return redirect(url_for("main.dashboard", year=year, previous_year=previous,
        organization_id=selected_organization_key(), lang=get_current_locale(), _anchor="dashboard-ncd-screening"))


def build_ncd_screening_results(year, previous, organization_key):
    minimum = current_app.config.get("MIN_CELL_SIZE", 5)
    results = []
    for selected in (previous, year):
        if selected is None:
            continue
        snapshots = load_latest_snapshots(selected, organization_key)
        codes = ["Gluc", "Waistline"] if selected >= 2026 else ["Gluc"]
        measurements = load_latest_measurements(codes, selected, organization_key)
        glucose = []
        pressure = []
        pressure_at_risk = []
        bmi = []
        waist = 0
        overlap = Counter()
        for person, snapshot in snapshots.items():
            bmi_valid = snapshot.bmi is not None and isfinite(snapshot.bmi) and snapshot.bmi > 0
            if bmi_valid:
                bmi.append(snapshot.bmi)
            value = measurements.get((person, "Gluc"))
            glucose_valid = value is not None and isfinite(value) and value > 0
            if glucose_valid:
                glucose.append(value)
            systolic, diastolic = snapshot.systolic_bp, snapshot.diastolic_bp
            pressure_status = classify_screening_bp(systolic, diastolic)
            pressure_valid = pressure_status != "unknown"
            high_pressure = pressure_status == "abnormal"
            at_risk_pressure = pressure_status == "borderline"
            if pressure_valid:
                pressure.append(high_pressure)
                pressure_at_risk.append(at_risk_pressure)
            if bmi_valid and glucose_valid and pressure_valid:
                region = (100 <= value <= 125) + 2 * at_risk_pressure + 4 * (snapshot.bmi >= BMI_OVERWEIGHT_MIN)
                overlap[region] += 1
            value = measurements.get((person, "Waistline"))
            if value is not None and isfinite(value) and value > 0:
                waist += 1
        total = len(snapshots)
        indicators = {}
        for key, flags in (
            ("prediabetes", [100 <= value <= 125 for value in glucose]),
            ("glucose", [value >= 126 for value in glucose]),
            ("pressure_at_risk", pressure_at_risk),
            ("pressure", pressure),
            ("bmi", [BMI_OVERWEIGHT_MIN <= value < BMI_OBESITY_MIN for value in bmi]),
            ("bmi_obesity", [value >= BMI_OBESITY_MIN for value in bmi]),
        ):
            valid, flagged = len(flags), sum(flags)
            suppressed = any(0 < count < minimum for count in (valid, total - valid, flagged, valid - flagged))
            indicators[key] = None if suppressed else {"valid": valid, "flagged": flagged}
        overlap_total = sum(overlap.values())
        overlap_suppressed = any(0 < count < minimum for count in (*overlap.values(), total - overlap_total))
        results.append(dict(year=selected, total=total if total >= minimum or not total else None,
            indicators=indicators, waist_is_baseline=selected >= 2026,
            overlap_total=overlap_total,
            overlap_counts=None if overlap_suppressed else [overlap[region] for region in range(8)],
            risk_count_counts=None if overlap_suppressed else [
                sum(overlap[region] for region in range(1, 8) if region.bit_count() == risk_count)
                for risk_count in (1, 2, 3)
            ],
            overlap_set_totals=None if overlap_suppressed else [
                sum(count for region, count in overlap.items() if region & bit) for bit in (1, 2, 4)
            ],
            waist_count=None if any(0 < count < minimum for count in (waist, total - waist)) else waist))
    return results


def layout_ncd_venn(set_totals, scale_limit=None):
    """Scale set areas by their totals and position the exclusive region counts."""
    radii = [sqrt(total) for total in set_totals]
    if not any(radii):
        return [], {}, None
    overlap = min(radius for radius in radii if radius) * .5
    directions = ((-sqrt(3) / 2, -.5), (sqrt(3) / 2, -.5), (0, 1))
    circles = [
        (dx * (radius - overlap), dy * (radius - overlap), radius)
        for (dx, dy), radius in zip(directions, radii)
    ]
    visible = [(x, y, radius) for x, y, radius in circles if radius]
    left = min(x - radius for x, _, radius in visible)
    top = min(y - radius for _, y, radius in visible)
    width = max(x + radius for x, _, radius in visible) - left
    height = max(y + radius for _, y, radius in visible) - top
    scale = min(92 / max(width, height), scale_limit) if scale_limit is not None else 92 / max(width, height)
    x_offset = (100 - width * scale) / 2
    y_offset = (100 - height * scale) / 2
    scaled = [((x - left) * scale + x_offset, (y - top) * scale + y_offset, radius * scale)
              for x, y, radius in circles]

    positions = {}
    for x in range(4, 97):
        for y in range(4, 97):
            boundaries = [radius - hypot(x - cx, y - cy) for cx, cy, radius in scaled]
            mask = sum(bit for bit, distance in zip((1, 2, 4), boundaries) if distance > 0)
            gap = min(abs(distance) for distance in boundaries)
            if mask and (mask not in positions or gap > positions[mask][0]):
                positions[mask] = (gap, x, y)
    return scaled, positions, scale


@main_bp.route("/dashboard/visual-insight", methods=["GET", "POST"])
def dashboard_visual_insight():
    locale = get_current_locale()
    _, year, previous = dashboard_year_scope()
    yoy_brief = generate_yoy_brief(locale=locale, include_participation=False)
    summary = load_or_create_executive_brief(yoy_brief=yoy_brief, organization_id=executive_organization_id(),
        organization_key=selected_organization_key(), minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5),
        base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
        model=current_app.config.get("LOCAL_LLM_MODEL"),
        api_key=current_app.config.get("LOCAL_LLM_API_KEY"), locale=locale)
    candidates = build_summary_visual_candidates(summary=summary, year=year, previous_year=previous, locale=locale,
        organization_key=selected_organization_key(),
        minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5))
    if request.method == "POST":
        record = ExecutiveBrief.query.filter_by(data_signature=summary.get("data_signature"),
            locale=locale, organization_id=executive_organization_id(), brief_type="executive_dashboard").first() if summary.get("data_signature") else None
        cached = None
        if record and record.visual_recommendation_json:
            try:
                cached = json.loads(record.visual_recommendation_json)
            except (ValueError, TypeError):
                pass
        selected = next((item for item in candidates if isinstance(cached, dict)
            and item.get("ai_recommended", True)
            and cached.get("selection") in ("ai", "fallback") and item["candidate_id"] == cached.get("candidate_id")), None)
        if selected is not None:
            visual = dict(candidate=selected, selection=cached["selection"], model=cached.get("model"), provider=cached.get("provider"))
        else:
            visual = select_visual_insight(candidates, locale=locale,
                base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
                model=current_app.config.get("LOCAL_LLM_MODEL"),
                api_key=current_app.config.get("LOCAL_LLM_API_KEY"),
                summary_context=dict(headline=summary.get("headline"), executive_summary=summary.get("executive_summary")))
            if record and visual.get("candidate"):
                record.visual_recommendation_json = json.dumps(dict(candidate_id=visual["candidate"]["candidate_id"],
                    selection=visual["selection"], model=visual.get("model"), provider=visual.get("provider")))
                db.session.commit()
    else:
        selected = next((item for item in candidates if item["candidate_id"] == request.args.get("candidate_id")), None)
        if selected is None:
            abort(400, description="Choose an available visual insight.")
        visual = dict(candidate=selected, selection="manual", model=None)
    template = "_visual_insight_card.html" if request.headers.get("HX-Request") == "true" else "visual_insight.html"
    response = current_app.make_response(render_template(template, visual=visual, visual_candidates=candidates,
        selected_year=year, comparison_year=previous, persisted_executive_brief=summary))
    response.headers["Cache-Control"] = "no-store"
    return response

STATUS_ORDER = ["normal", "borderline", "abnormal", "unknown"]
RISK_MEASURE_CODES = ["Gluc", "LDL", "TG", "HDL"]
MOVEMENT_TRANSITIONS = [
    "normal_to_normal",
    "normal_to_borderline",
    "normal_to_abnormal",
    "borderline_to_normal",
    "borderline_to_borderline",
    "borderline_to_abnormal",
    "abnormal_to_normal",
    "abnormal_to_borderline",
    "abnormal_to_abnormal",
]


@main_bp.route("/")
def home():
    search_query = request.args.get("q", "").strip()
    results = []
    if search_query:
        pattern = "%" + search_query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        organizations = DimOrganization.query.filter(or_(
            DimOrganization.name.ilike(pattern, escape="\\"),
            DimOrganization.organization_code.ilike(pattern, escape="\\"),
        ))
        results = organizations.order_by(DimOrganization.name).limit(20).all()
    if request.headers.get("HX-Request") == "true":
        response = current_app.make_response(render_template(
            "_organization_results.html", search_query=search_query, organizations=results,
        ))
        response.vary.add("HX-Request")
        return response
    totals = {
        "persons": DimPerson.query.count(),
        "measurements": FactCheckupMeasurement.query.count(),
        "snapshots": FactPersonCheckupSnapshot.query.count(),
    }
    response = current_app.make_response(render_template("home.html", totals=totals, search_query=search_query, organizations=results))
    response.vary.add("HX-Request")
    return response


@main_bp.route("/ai-service/status")
def ai_service_status():
    global _AI_STATUS_CACHE, _AI_STATUS_CACHE_AT
    with _AI_STATUS_LOCK:
        if _AI_STATUS_CACHE is None or time.monotonic() - _AI_STATUS_CACHE_AT >= 30:
            _AI_STATUS_CACHE = check_ai_service_availability(
                base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
                model=current_app.config.get("LOCAL_LLM_MODEL"),
                api_key=current_app.config.get("LOCAL_LLM_API_KEY"),
            )
            _AI_STATUS_CACHE_AT = time.monotonic()
        status = dict(_AI_STATUS_CACHE)
    status["provider_label"] = "Typhoon AI" if status["provider"] == "typhoon" else "Local AI service"
    status["ollama_model_label"] = status.get("ollama_model") or "Ollama model"
    response = current_app.make_response(render_template("_ai_service_status.html", ai_status=status))
    response.headers["Cache-Control"] = "no-store"
    return response


@main_bp.route("/organizations/<int:organization_key>")
def organization_detail(organization_key):
    organization = db.session.get(DimOrganization, organization_key)
    if organization is None:
        abort(404)
    subtree = db.session.query(DimOrganization.organization_key).filter_by(
        organization_key=organization_key,
    ).cte(name="organization_subtree", recursive=True)
    subtree = subtree.union(db.session.query(DimOrganization.organization_key).filter(
        DimOrganization.parent_key == subtree.c.organization_key,
    ))
    snapshots = FactPersonCheckupSnapshot.query.filter(
        FactPersonCheckupSnapshot.organization_key.in_(db.select(subtree.c.organization_key)),
    )
    years = (
        snapshots.with_entities(DimDate.checkup_year,
            func.count(func.distinct(FactPersonCheckupSnapshot.person_key)),
            func.count(FactPersonCheckupSnapshot.snapshot_key))
        .join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
        .group_by(DimDate.checkup_year).order_by(DimDate.checkup_year.desc()).all()
    )
    return render_template("organization.html", organization=organization, years=years,
        minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5))


DASHBOARD_SECTION_TEMPLATES = {
    "demographics": "dashboard/_demographics.html", "executive": "dashboard/_executive.html", "journeys": "dashboard/_health_journeys.html", "profile": "_health_profile_card.html",
    "ncd-screening": "dashboard/_ncd_screening.html",
    "ncd-overlap": "dashboard/_ncd_overlap.html",
    "archetypes": "dashboard/_archetypes.html", "participation": "dashboard/_participation.html",
    "indicators": "dashboard/_indicators.html", "trends": "dashboard/_trends.html",
    "movement": "dashboard/_movement.html", "forecast": "dashboard/_forecast.html", "quality": "dashboard/_quality.html",
}


def dashboard_shell_context(evidence_only=False):
    years, year, previous = dashboard_year_scope()
    locale = get_current_locale()
    organization_key = selected_organization_key()
    copy = build_dashboard_copy(locale=locale)
    titles = dict(demographics="ข้อมูลบุคลากร" if locale == "th" else "Workforce demographics",
        executive=copy["brief"]["section_title"],
        profile="สุขภาพในภาพเดียว" if locale == "th" else "Health at a glance",
        journeys="เส้นทางสุขภาพ" if locale == "th" else "Health Journeys",
        archetypes="รูปแบบการเปลี่ยนแปลง" if locale == "th" else "Patterns of Change", participation=build_participation_copy(locale=locale)["section_title"],
        indicators="ตัวชี้วัดสุขภาพ" if locale == "th" else "Health Indicators",
        trends="แนวโน้มระหว่างปี" if locale == "th" else "Trend Charts", movement="Health Movement Analysis",
        forecast="การคาดการณ์" if locale == "th" else "Forecast", quality=copy["data_quality"]["title"])
    titles["ncd-screening"] = "ผลคัดกรองความเสี่ยงโรคไม่ติดต่อเรื้อรัง (NCDs)" if locale == "th" else "Noncommunicable disease screening results"
    titles["ncd-overlap"] = "ผลคัดกรองที่พบร่วมกัน" if locale == "th" else "Overlapping screening findings"
    keys = ("participation", "indicators", "trends", "movement", "forecast", "quality") if evidence_only else ("demographics", "profile", "ncd-screening", "journeys", "executive", "ncd-overlap", "archetypes")
    def section_url(key):
        return url_for("main.dashboard_section", section_key=key, year=year, previous_year=previous,
            organization_id=organization_key, department=request.args.get("department"), lang=locale,
            indicator=request.args.get("indicator") if key in ("profile", "journeys") else None,
            regenerate_brief=request.args.get("regenerate_brief") if key == "executive" else None)
    return dict(available_years=years, selected_year=year, comparison_year=previous,
        participation_department=request.args.get("department"), dashboard_copy=copy, evidence_only=evidence_only,
        dashboard_sections=[dict(key=key, title=titles[key], url=section_url(key),
            stream_url=url_for("main.dashboard_section", section_key="executive", year=year, previous_year=previous,
                organization_id=organization_key, department=request.args.get("department"), lang=locale, stream=1,
                regenerate_brief=request.args.get("regenerate_brief"))
                if key == "executive" else None,
            trigger="load" if key in ("demographics", "ncd-screening", "executive", "ncd-overlap", "profile", "journeys") else "revealed once") for key in keys],
        section_titles=titles, section_urls={key: section_url(key) for key in DASHBOARD_SECTION_TEMPLATES},
        section_stream_urls={"executive": url_for("main.dashboard_section", section_key="executive", year=year,
            previous_year=previous, organization_id=organization_key, department=request.args.get("department"),
            lang=locale, stream=1, regenerate_brief=request.args.get("regenerate_brief"))})


@main_bp.route("/dashboard")
def dashboard():
    # No analytic scans or LLM calls on the initial response.
    context = dashboard_shell_context()
    remember_dashboard_years(context["selected_year"], context["comparison_year"])
    return render_template("dashboard.html", **context)


@main_bp.route("/dashboard/evidence")
def dashboard_evidence():
    context = dashboard_shell_context(evidence_only=True)
    remember_dashboard_years(context["selected_year"], context["comparison_year"])
    return render_template("dashboard.html", **context)


@main_bp.route("/movement-analysis")
def movement_analysis():
    context = dashboard_shell_context(evidence_only=True)
    context.update(build_dashboard_context(sections={"movement"}))
    years = context["available_years"]
    start_year = request.args.get("start_year", type=int) or context["comparison_year"]
    end_year = request.args.get("end_year", type=int) or context["selected_year"]
    if start_year not in years or end_year not in years or start_year == end_year:
        start_year, end_year = context["comparison_year"], context["selected_year"]
    elif start_year > end_year:
        start_year, end_year = end_year, start_year
    if start_year is None or end_year is None:
        start_year = end_year = context["selected_year"]
    measure_options = [(code, name) for code, name in db.session.query(DimMeasure.measure_code, DimMeasure.measure_name)
        .filter(DimMeasure.measure_code.not_in(DASHBOARD_HIDDEN_MEASURES), DimMeasure.measure_code.in_(YOY_MEASURE_CODES))
        .order_by(DimMeasure.measure_name).all()]
    measure_codes = [code for code, _ in measure_options]
    selected_measure = request.args.get("measure", type=str)
    if selected_measure not in measure_codes:
        selected_measure = "BMI" if "BMI" in measure_codes else (measure_codes[0] if measure_codes else None)
    selected_measures = [selected_measure] if selected_measure else []
    interval_years = [year for year in years if start_year <= year <= end_year]
    movement_rows = build_movement_period_analysis(interval_years, selected_measures, selected_organization_key())
    organization_archetype_clusters = build_organization_archetype_clusters(
        selected_end_year=end_year, measure=selected_measure, organization_key=selected_organization_key(),
        minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5))
    context.update(selected_start_year=start_year, selected_end_year=end_year, movement_years=interval_years,
        movement_measure_options=measure_options, selected_movement_measures=selected_measures,
        selected_movement_measure=selected_measure, organization_archetype_clusters=organization_archetype_clusters,
        minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5),
        measure_movement_summary=summarize_measure_movement(movement_rows),
        has_trajectory_data=bool(movement_rows),
        movement_summary=summarize_population_movement(movement_rows) if movement_rows else [],
        movement_interpretations=interpret_movement_patterns(summarize_population_movement(movement_rows)) if movement_rows else [],
        department_movement_summary=summarize_department_movement(movement_rows) if movement_rows else [],
        priority_intervention_list=rank_priority_departments(summarize_department_movement(movement_rows)) if movement_rows else [])
    context.update(section_key="movement", section_title=("วิเคราะห์การเปลี่ยนแปลง" if get_current_locale() == "th" else "Movement Analysis"),
        section_template="dashboard/_movement.html", section_url=url_for("main.movement_analysis", lang=get_current_locale(),
            year=context["selected_year"], previous_year=context["comparison_year"], organization_id=selected_organization_key()),
        section_loaded=True)
    response = current_app.make_response(render_template("dashboard/section_page.html", **context))
    response.headers["Cache-Control"] = "no-store"
    return response


def build_movement_period_analysis(years: list[int], measures: list[str], organization_key: int | None):
    from analytics.risk_rules import classify_status
    from analytics.trajectory import classify_risk_direction, classify_trajectory_direction
    if len(years) < 2 or not measures:
        return []
    maps = {year: load_year_measure_maps(year, organization_key=organization_key) for year in years}
    names = dict(db.session.query(DimMeasure.measure_code, DimMeasure.measure_name).all())
    departments = {person.person_key: (person.department or "Unassigned") for person in DimPerson.query.all()}
    org_labels = visit_organization_labels(years[-1], organization_key) if organization_key is not None else {}
    rows = []
    for code in measures:
        year_maps = [maps[year].get(code, {}) for year in years]
        valid_people_by_year = [
            {person for person, value in values.items() if value is not None and isfinite(value)}
            for values in year_maps
        ]
        matched_people = set.intersection(*valid_people_by_year) if valid_people_by_year else set()
        if not matched_people:
            continue
        for person in matched_people:
            previous_value, current_value = year_maps[0][person], year_maps[-1][person]
            previous_status = classify_status(code, previous_value)
            current_status = classify_status(code, current_value)
            percent = ((current_value - previous_value) / previous_value * 100) if previous_value else None
            rows.append({"person_key": person, "measure_code": code, "measure_name": names.get(code, code),
                "department": org_labels.get(person, departments.get(person, "Unassigned")), "status_transition": f"{previous_status}_to_{current_status}",
                "trajectory_class": classify_trajectory_direction(code, percent),
                "risk_direction": classify_risk_direction(previous_status, current_status)})
    return rows


def build_organization_archetype_clusters(*, selected_end_year: int, measure: str | None,
        organization_key: int | None, minimum_cell_size: int) -> list[dict]:
    from analytics.trajectory_archetypes import classify_archetype
    category_map = {
        "Stable Healthy": "Stable Normal", "Emerging Risk": "Newly Abnormal",
        "Progressive Deterioration": "Newly Abnormal", "Chronic High Risk": "Persistent Abnormal",
        "Recovery": "Recovering", "Fluctuating": "Fluctuating",
    }
    categories = ["Stable Normal", "Newly Abnormal", "Persistent Abnormal", "Recovering", "Fluctuating"]
    if not measure:
        return []
    organization_rows = (db.session.query(FactPersonCheckupSnapshot.person_key,
            FactPersonCheckupSnapshot.organization_key, DimOrganization.name)
        .join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
        .join(DimOrganization, FactPersonCheckupSnapshot.organization_key == DimOrganization.organization_key)
        .filter(DimDate.checkup_year == selected_end_year, snapshot_scope(organization_key))
        .order_by(DimDate.checkup_date.desc(), FactPersonCheckupSnapshot.snapshot_key.desc()).all())
    org_by_person, org_names = {}, {}
    for person_key, org_key, org_name in organization_rows:
        org_by_person.setdefault(person_key, org_key)
        org_names[org_key] = org_name
    rows = (FactHealthTrajectory.query
        .join(DimDate, FactHealthTrajectory.to_date_key == DimDate.date_key)
        .join(DimMeasure, FactHealthTrajectory.measure_key == DimMeasure.measure_key)
        .filter(DimDate.checkup_year <= selected_end_year, DimMeasure.measure_code == measure,
            trajectory_scope(organization_key))
        .order_by(DimDate.checkup_date.asc(), FactHealthTrajectory.trajectory_key.asc()).all())
    histories = defaultdict(list)
    for row in rows:
        histories[(row.person_key, row.measure_key)].append(row)
    counts_by_org = defaultdict(Counter)
    for (person_key, _), history in histories.items():
        org_key = org_by_person.get(person_key)
        if org_key is None:
            continue
        archetype = category_map.get(classify_archetype(history)[0])
        if archetype:
            counts_by_org[org_key][archetype] += 1
    clusters = {"high": [], "middle": [], "low": []}
    for org_key, counts in counts_by_org.items():
        total = sum(counts.values())
        if total < minimum_cell_size:
            continue
        stable_recovering_share = 100 * (counts["Stable Normal"] + counts["Recovering"]) / total
        risk_group = "high" if stable_recovering_share >= 70 else "middle" if stable_recovering_share >= 60 else "low"
        clusters[risk_group].append({"name": org_names[org_key], "organization_key": org_key, "total": total,
            "counts": {name: counts[name] for name in categories},
            "shares": {name: counts[name] * 100 / total for name in categories},
            "stable_recovering_share": stable_recovering_share})
    results = []
    directions = [(cos(step * 3.141592653589793 / 12), sin(step * 3.141592653589793 / 12)) for step in range(24)]
    for cluster_index, (risk_group, members) in enumerate(clusters.items(), start=1):
        if not members:
            continue
        circles = []
        for org_index, organization in enumerate(sorted(members, key=lambda row: (-row["stable_recovering_share"], row["name"].casefold())), start=1):
            radius = 4 * sqrt(organization["total"])
            candidates = [(x + dx * (other_radius + radius + 4), y + dy * (other_radius + radius + 4))
                for _, _, x, y, other_radius in circles for dx, dy in directions] or [(0, 0)]
            x, y = min(((x, y) for x, y in candidates if all(
                hypot(x - px, y - py) >= other_radius + radius + 3 for _, _, px, py, other_radius in circles)),
                key=lambda point: hypot(*point))
            circles.append((org_index, organization, x, y, radius))
        center_x = (min(x - radius for _, _, x, _, radius in circles) + max(x + radius for _, _, x, _, radius in circles)) / 2
        center_y = (min(y - radius for _, _, _, y, radius in circles) + max(y + radius for _, _, _, y, radius in circles)) / 2
        diameter = 2 * (max(hypot(x - center_x, y - center_y) + radius for _, _, x, y, radius in circles) + 5)
        pooled_counts = {category: sum(org["counts"][category] for org in members) for category in categories}
        pooled_total = sum(pooled_counts.values())
        risk_share = 100 * (pooled_counts["Newly Abnormal"] + pooled_counts["Persistent Abnormal"] + pooled_counts["Fluctuating"]) / pooled_total
        risk_color = {"high": (37, 121, 85), "middle": (174, 132, 34), "low": (182, 83, 83)}[risk_group]
        tint = min(0.42, 0.12 + risk_share / 100 * 0.3)
        background_rgb = tuple(round(255 * (1 - tint) + channel * tint) for channel in risk_color)
        background_color = "#" + "".join(f"{channel:02x}" for channel in background_rgb)
        packed_members = []
        for org_index, organization, x, y, radius in circles:
            organization.update(x=round(50 + (x - center_x) * 50 / (diameter / 2 - 5), 4),
                y=round(50 + (y - center_y) * 50 / (diameter / 2 - 5), 4),
                size=round(radius * 100 / (diameter / 2 - 5), 4),
                anchor=f"archetype-org-{cluster_index}-{org_index}")
            packed_members.append(organization)
        results.append({"risk_group": risk_group, "cluster_id": f"archetype-cluster-{risk_group}",
            "organizations": packed_members, "diameter": diameter,
            "total": pooled_total, "counts": pooled_counts,
            "risk_share": risk_share, "background_color": background_color,
            "shares": {category: pooled_counts[category] * 100 / pooled_total for category in categories}})
    return results


def build_workforce_demographics(year, organization_key, locale, minimum):
    rows = (db.session.query(FactPersonCheckupSnapshot.person_key, FactPersonCheckupSnapshot.age,
            DimPerson.gender)
        .join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
        .join(DimPerson, DimPerson.person_key == FactPersonCheckupSnapshot.person_key)
        .filter(DimDate.checkup_year == year, snapshot_scope(organization_key))
        .order_by(DimDate.checkup_date.desc(), FactPersonCheckupSnapshot.snapshot_key.desc()).all())
    people = {}
    for person_key, age, gender in rows:
        people.setdefault(person_key, (age, gender))
    ages = [age for age, _ in people.values() if age is not None and age > 0]
    bands = (("<35", "ต่ำกว่า 35 ปี", lambda age: age < 35),
        ("35–44", "35–44 ปี", lambda age: 35 <= age < 45),
        ("45–54", "45–54 ปี", lambda age: 45 <= age < 55),
        ("55+", "55 ปีขึ้นไป", lambda age: age >= 55))
    age_rows = []
    for english, thai, matches in bands:
        count = sum(1 for age in ages if matches(age))
        age_rows.append(dict(label=thai if locale == "th" else english,
            count=count if count >= minimum else None,
            share=count / len(people) if people and count >= minimum else 0))
    missing_count = len(people) - len(ages)
    age_rows.append(dict(label="ไม่ระบุ" if locale == "th" else "Not recorded",
        count=missing_count if missing_count >= minimum else None,
        share=missing_count / len(people) if people and missing_count >= minimum else 0))
    gender_counts = Counter((gender or "").strip() or "unknown" for _, gender in people.values())
    gender_rows = []
    for code, count in sorted(gender_counts.items()):
        labels = {
            "1": "ชาย" if locale == "th" else "Male",
            "2": "หญิง" if locale == "th" else "Female",
            "unknown": "ไม่ระบุ" if locale == "th" else "Not recorded",
        }
        label = labels.get(code, ("รหัส " if locale == "th" else "Code ") + code)
        gender_rows.append(dict(label=label, count=count if count >= minimum else None,
            share=count / len(people) if people and count >= minimum else 0))
    sorted_ages = sorted(ages)
    midpoint = len(sorted_ages) // 2
    median_age = (sorted_ages[midpoint] if len(sorted_ages) % 2 else
        (sorted_ages[midpoint - 1] + sorted_ages[midpoint]) / 2) if sorted_ages else None
    return dict(total=len(people), age_count=len(ages),
        median_age=round(median_age, 1) if median_age is not None else None,
        age_rows=age_rows, gender_rows=gender_rows, year=year, minimum_cell_size=minimum)


def load_workforce_representation(year, previous, organization_key):
    rows = (
        db.session.query(DimDate.checkup_year, DimOrganization.organization_key, DimOrganization.name, DimCampus.name)
        .select_from(FactPersonCheckupSnapshot)
        .join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
        .outerjoin(DimOrganization, FactPersonCheckupSnapshot.organization_key == DimOrganization.organization_key)
        .outerjoin(DimCampus, FactPersonCheckupSnapshot.campus_key == DimCampus.campus_key)
        .filter(DimDate.checkup_year.in_([year, previous]), snapshot_scope(organization_key))
        .distinct().all()
    )
    mapped = defaultdict(set)
    missing_campus_keys = {key for _, key, _, campus in rows if key is not None and campus is None}
    if missing_campus_keys:
        for key, name in (
            db.session.query(OrganizationCampusMapping.organization_key, DimCampus.name)
            .join(DimCampus, OrganizationCampusMapping.campus_key == DimCampus.campus_key)
            .filter(OrganizationCampusMapping.organization_key.in_(missing_campus_keys))
        ):
            mapped[key].add(name)
    data = []
    for reporting_year in (previous, year):
        if reporting_year is None:
            continue
        year_rows = [(key, name, campus) for row_year, key, name, campus in rows if row_year == reporting_year]
        data.append(dict(year=reporting_year,
            organizations=sorted({name for _, name, _ in year_rows if name}),
            campuses=sorted({campus for _, _, campus in year_rows if campus}),
            mapped_campuses=sorted({name for key, _, campus in year_rows if campus is None for name in mapped[key]})))
    return data


@main_bp.route("/dashboard/sections/<section_key>", methods=["GET", "POST"])
def dashboard_section(section_key):
    if section_key not in DASHBOARD_SECTION_TEMPLATES:
        abort(404)
    if request.method == "POST" and section_key != "executive":
        abort(405)
    evidence_only = section_key in ("participation", "indicators", "trends", "movement", "forecast", "quality")
    context = dashboard_shell_context(evidence_only=evidence_only)
    year, previous = context["selected_year"], context["comparison_year"]
    organization_key, locale = selected_organization_key(), get_current_locale()
    if section_key == "executive":
        if request.args.get("stream") == "1" and request.method == "GET":
            def executive_events():
                def send(event_name, payload):
                    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

                yield send("status", {"message": "กำลังเตรียมข้อมูลและสร้างสรุปผู้บริหาร…" if locale == "th" else "Preparing the executive summary…"})
                try:
                    brief = generate_yoy_brief(locale=locale, include_participation=False)
                    messages = queue.Queue()
                    app_object = current_app._get_current_object()
                    generation_args = dict(
                        yoy_brief=brief,
                        organization_id=executive_organization_id(),
                        organization_key=organization_key,
                        minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5),
                        base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
                        model=current_app.config.get("LOCAL_LLM_MODEL"),
                        api_key=current_app.config.get("LOCAL_LLM_API_KEY"),
                        locale=locale,
                        force_regenerate=request.args.get("regenerate_brief") == "1",
                    )

                    def generate_in_background():
                        try:
                            with app_object.app_context():
                                result = load_or_create_executive_brief(
                                    **generation_args,
                                    on_token=lambda token: messages.put(("token", token)),
                                    on_preview=lambda summary: messages.put(("preview", summary)),
                                )
                            messages.put(("complete", result))
                        except Exception as exc:
                            app_object.logger.exception("Executive summary streaming failed")
                            messages.put(("error", str(exc)))
                        finally:
                            with app_object.app_context():
                                db.session.remove()

                    threading.Thread(target=generate_in_background, daemon=True).start()
                    while True:
                        try:
                            event_name, payload = messages.get(timeout=15)
                        except queue.Empty:
                            yield ": keep-alive\n\n"
                            continue
                        if event_name == "token":
                            yield send("progress", {"received": len(payload)})
                        elif event_name == "preview":
                            yield send("preview", payload)
                        elif event_name == "complete":
                            context.update(yoy_brief=brief, persisted_executive_brief=payload)
                            context.update(section_key="executive", section_title=context["section_titles"]["executive"],
                                section_template=DASHBOARD_SECTION_TEMPLATES["executive"],
                                section_url=context["section_urls"]["executive"],
                                section_stream_url=context["section_stream_urls"]["executive"], section_loaded=True)
                            html = render_template("dashboard/_section.html", **context)
                            yield send("complete", html)
                            break
                        else:
                            yield send("error", payload or "Executive summary generation failed.")
                            break
                except Exception as exc:
                    current_app.logger.exception("Executive summary stream setup failed")
                    yield send("error", str(exc))

            response = Response(stream_with_context(executive_events()), mimetype="text/event-stream")
            response.headers["Cache-Control"] = "no-cache, no-transform"
            response.headers["X-Accel-Buffering"] = "no"
            return response
        brief = generate_yoy_brief(locale=locale, include_participation=False)
        persisted_brief = load_or_create_executive_brief(
            yoy_brief=brief, organization_id=executive_organization_id(),
            organization_key=organization_key, minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5),
            base_url=current_app.config.get("LOCAL_LLM_BASE_URL"), model=current_app.config.get("LOCAL_LLM_MODEL"),
            api_key=current_app.config.get("LOCAL_LLM_API_KEY"), locale=locale,
            force_regenerate=request.method == "POST" or request.args.get("regenerate_brief") == "1")
        context.update(yoy_brief=brief, persisted_executive_brief=persisted_brief)
    elif section_key == "demographics":
        minimum = current_app.config.get("MIN_CELL_SIZE", 5)
        context["yoy_brief"] = generate_yoy_brief(locale=locale, include_participation=False)
        context["workforce_representation"] = load_workforce_representation(year, previous, organization_key)
        context["demographics_by_year"] = [
            build_workforce_demographics(report_year, organization_key, locale, minimum)
            for report_year in (previous, year) if report_year is not None
        ]
    elif section_key == "profile":
        context["health_profile"] = health_profile_context()
    elif section_key == "journeys":
        context["health_profile"] = health_profile_context()
    elif section_key in ("ncd-screening", "ncd-overlap"):
        results = build_ncd_screening_results(year, previous, organization_key)
        layouts = [layout_ncd_venn(row["overlap_set_totals"]) if row["overlap_set_totals"] is not None else ([], {}, None)
                   for row in results]
        common_scale = min((scale for _, _, scale in layouts if scale is not None), default=None)
        for row, (circles, positions, scale) in zip(results, layouts):
            if scale is not None and scale != common_scale:
                circles, positions, _ = layout_ncd_venn(row["overlap_set_totals"], common_scale)
            row.update(venn_circles=circles, venn_positions=positions)
        risk_chart_available = len(results) == 2 and all(
            row["risk_count_counts"] is not None and row["overlap_total"] > 0 for row in results
        )
        risk_count_chart = {
            "available": risk_chart_available,
            "series": ([{"name": str(row["year"]),
                "data": [count * 100 / row["overlap_total"] for count in row["risk_count_counts"]]}
                for row in results]
                if risk_chart_available else []),
        }
        context.update(results=results,
            risk_count_chart=risk_count_chart,
            bmi_screening_threshold=BMI_OVERWEIGHT_MIN, bmi_obesity_threshold=BMI_OBESITY_MIN)
    elif section_key == "archetypes":
        from analytics.yoy_brief import load_snapshot_population
        context["archetype_summary"] = build_archetype_qa_summary(year=year,
            participant_ids=load_snapshot_population(year, organization_key=organization_key), organization_key=organization_key)
    elif section_key == "participation":
        analysis = build_participation_analysis(previous_year=previous, current_year=year,
            department=context["participation_department"], organization_key=organization_key,
            locale=locale, minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5)) if previous else None
        context.update(participation_analysis=analysis,
            participation_comparison=next((row for row in analysis["measure_comparisons"] if row["measure"] == "BMI"), None) if analysis else None)
    elif section_key == "trends":
        context["yoy_brief"] = generate_yoy_brief(locale=locale, include_participation=False)
    elif section_key in ("indicators", "movement"):
        context.update(build_dashboard_context(sections={section_key}))
    elif section_key == "forecast":
        context["forecast_summary"] = build_forecast_qa_summary(year=year, organization_key=organization_key)
    elif section_key == "quality":
        context["data_quality_summary"] = build_data_quality_qa_summary(organization_key=organization_key)
    context.update(section_key=section_key, section_title=context["section_titles"][section_key],
        section_template=DASHBOARD_SECTION_TEMPLATES[section_key], section_url=context["section_urls"][section_key], section_loaded=True)
    template = "dashboard/_section.html" if request.headers.get("HX-Request") == "true" else "dashboard/section_page.html"
    response = current_app.make_response(render_template(template, **context))
    response.headers["Cache-Control"] = "no-store"
    response.vary.add("HX-Request")
    return response


@main_bp.route("/dashboard/executive-brief/regenerate", methods=["POST"])
def dashboard_regenerate_executive_brief():
    locale = get_current_locale()
    yoy_brief = generate_yoy_brief(locale=locale)
    persisted_executive_brief = load_or_create_executive_brief(
        yoy_brief=yoy_brief,
        organization_id=executive_organization_id(),
        organization_key=selected_organization_key(),
        minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5),
        base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
        model=current_app.config.get("LOCAL_LLM_MODEL"),
        api_key=current_app.config.get("LOCAL_LLM_API_KEY"),
        locale=locale,
        force_regenerate=True,
    )
    return jsonify(
        {
            "success": persisted_executive_brief.get("available", False),
            "brief": persisted_executive_brief,
        }
    )


@main_bp.route("/dashboard/explore")
def dashboard_explore():
    locale = get_current_locale()
    organization_key = selected_organization_key()
    year = request.args.get("year", type=int)
    previous = request.args.get("previous_year", type=int)
    if "year" not in request.args and "previous_year" not in request.args and session.get("dashboard_years"):
        _, year, previous = dashboard_year_scope()
    exploration = build_exploration_context(
        year=year,
        previous_year=previous,
        organization_key=organization_key,
        metric=request.args.get("metric", type=str),
        dimension=request.args.get("dimension", type=str),
        pattern=request.args.get("pattern", type=str),
        locale=locale,
        minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5),
    )
    load_brief = request.args.get("brief") == "1"
    if exploration["available"] and not load_brief:
        remember_dashboard_years(exploration["year"], exploration["previous_year"])
    exploration_brief = None
    if load_brief:
        exploration_brief = {"available": False}
        if exploration["available"]:
            exploration_brief = load_or_create_exploration_brief(
                exploration=exploration,
                base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
                model=current_app.config.get("LOCAL_LLM_MODEL"),
                api_key=current_app.config.get("LOCAL_LLM_API_KEY"),
                locale=locale,
                force_regenerate=request.args.get("regenerate_brief") == "1",
            )
    scope = {
        key: request.args.get(key)
        for key in ("organization_id", "metric", "dimension", "pattern", "regenerate_brief")
    }
    template = (
        "dashboard/_exploration_brief.html"
        if load_brief and request.headers.get("HX-Request") == "true"
        else "dashboard_explore.html"
    )
    explore_years = load_available_years(organization_key=organization_key) if template == "dashboard_explore.html" else []
    reporting_years = explore_years[1:]
    form_year = exploration.get("year", year)
    if reporting_years and form_year not in reporting_years:
        form_year = reporting_years[-1]
    comparison_years = [option for option in explore_years if form_year is not None and option < form_year]
    form_previous = exploration.get("previous_year", previous)
    if comparison_years and form_previous not in comparison_years:
        form_previous = comparison_years[-1]
    return render_template(
        template,
        exploration=exploration,
        exploration_brief=exploration_brief,
        screening_metrics=EXPLORE_SCREENING_METRICS,
        explore_years=reporting_years,
        explore_comparison_options=explore_years[:-1],
        explore_year=form_year,
        explore_previous_year=form_previous,
        exploration_brief_url=url_for("main.dashboard_explore", brief=1, lang=locale, year=year, previous_year=previous, **scope),
        explore_copy=build_explore_copy(locale=locale),
    ), {"Cache-Control": "no-store", "Vary": "HX-Request"}


@main_bp.route("/dashboard/explore/people")
def dashboard_explore_people():
    locale = get_current_locale()
    organization_key = selected_organization_key()
    year = request.args.get("year", type=int)
    previous = request.args.get("previous_year", type=int)
    group_metric = request.args.get("group_metric", type=str) or request.args.get("metric", type=str)
    chart_metric = request.args.get("chart_metric", type=str) or group_metric
    display_metric = request.args.get("display_metric", type=str) or "BP"
    selected_state = request.args.get("state", type=str) or "persistent_abnormal_pct"
    risk_group = request.args.get("risk_group", type=str)
    if risk_group not in {"low", "middle", "high"}:
        abort(400, description="Invalid risk group.")
    if chart_metric not in EXPLORE_SCREENING_METRICS or display_metric not in EXPLORE_SCREENING_METRICS:
        abort(400, description="Invalid screening parameter.")
    state_keys = (
        "persistent_normal_pct", "returned_normal_pct", "improving_pct",
        "deteriorating_pct", "persistent_borderline_pct", "persistent_abnormal_pct",
    )
    if selected_state not in state_keys:
        abort(400, description="Invalid screening state.")
    exploration = build_exploration_context(
        year=year, previous_year=previous, metric=group_metric, dimension="department", pattern=None,
        locale=locale, organization_key=organization_key,
        minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5),
    )
    if not exploration.get("available"):
        abort(404, description="No matched screening data is available for this group.")
    departments = {row["group"] for row in exploration["results"] if row.get("risk_group") == risk_group}
    if not departments:
        abort(404, description="No organizations are in this group.")
    if chart_metric == "BP":
        movements = load_bp_exploration_movements(previous, year, organization_key)
    elif chart_metric == TG_HDL_RATIO:
        movements = load_tg_hdl_exploration_movements(previous, year, organization_key)
    else:
        movements = [
            row for row in load_selected_year_movements(previous, year, organization_key=organization_key)
            if row["measure_code"] == chart_metric
        ]

    if display_metric == "BP":
        current_rows = (
            db.session.query(FactPersonCheckupSnapshot.person_key,
                             FactPersonCheckupSnapshot.systolic_bp,
                             FactPersonCheckupSnapshot.diastolic_bp)
            .join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
            .filter(DimDate.checkup_year == year, snapshot_scope(organization_key))
            .order_by(DimDate.checkup_date.desc(), FactPersonCheckupSnapshot.snapshot_key.desc())
            .all()
        )
        display_statuses = {}
        for person_key, systolic, diastolic in current_rows:
            status = classify_screening_bp(systolic, diastolic)
            if status != "unknown":
                display_statuses.setdefault(person_key, status)
    elif display_metric == TG_HDL_RATIO:
        participants = load_snapshot_population(year, organization_key=organization_key)
        ratios = load_tg_hdl_ratios(year, participants, organization_key)
        display_statuses = {
            person_key: "abnormal" if value >= TG_HDL_RESEARCH_CUTOFF else "normal"
            for person_key, value in ratios.items()
        }
    else:
        display_values = load_year_measure_maps(year, organization_key=organization_key).get(display_metric, {})
        display_statuses = {
            person_key: classify_status(display_metric, value)
            for person_key, value in display_values.items()
        }

    state_people = defaultdict(set)
    seen_primary = set()
    for row in movements:
        department = (row.get("department") or "").strip() or ("ยังไม่ได้จัดสรร" if locale == "th" else "Unassigned")
        if department not in departments:
            continue
        person_key = row["person_key"]
        if (department, person_key) in seen_primary:
            continue
        before, after = row["status_transition"].split("_to_")
        if before not in {"normal", "borderline", "abnormal"} or after not in {"normal", "borderline", "abnormal"}:
            continue
        if before == after == "normal":
            outcome = "persistent_normal_pct"
        elif after == "normal":
            outcome = "returned_normal_pct"
        elif row.get("risk_direction") == "higher_risk":
            outcome = "deteriorating_pct"
        elif row.get("risk_direction") == "lower_risk":
            outcome = "improving_pct"
        elif before == after == "borderline":
            outcome = "persistent_borderline_pct"
        elif before == after == "abnormal":
            outcome = "persistent_abnormal_pct"
        else:
            continue
        seen_primary.add((department, person_key))
        if outcome == selected_state:
            state_people[department].add(person_key)

    minimum_cell_size = current_app.config.get("MIN_CELL_SIZE", 5)
    chart_rows = []
    statuses = ("normal", "borderline", "abnormal")
    for department in sorted(departments, key=str.casefold):
        status_counts = Counter(
            display_statuses[person_key]
            for person_key in state_people[department]
            if display_statuses.get(person_key) in statuses
        )
        denominator = sum(status_counts.values())
        small_cell = any(0 < status_counts[status] < minimum_cell_size for status in statuses)
        suppressed = denominator < minimum_cell_size or small_cell
        row = {"organization": department, "denominator": None if suppressed else denominator}
        percentages = {status: None for status in statuses}
        if not suppressed:
            raw_tenths = {status: 1000 * status_counts[status] / denominator for status in statuses}
            rounded_tenths = {status: int(raw_tenths[status]) for status in statuses}
            remainder = 1000 - sum(rounded_tenths.values())
            for status in sorted(statuses, key=lambda key: raw_tenths[key] - rounded_tenths[key], reverse=True)[:remainder]:
                rounded_tenths[status] += 1
            percentages = {status: rounded_tenths[status] / 10 for status in statuses}
        for status in statuses:
            count = status_counts[status]
            row[f"{status}_count"] = None if suppressed else count
            row[f"{status}_percentage"] = percentages[status]
        chart_rows.append(row)
    chart_state_labels = {
        "normal": "อยู่ในเกณฑ์ปกติ" if locale == "th" else "Normal",
        "borderline": "อยู่ในกลุ่มเฝ้าระวัง" if locale == "th" else "Borderline",
        "abnormal": "อยู่ในกลุ่มผิดปกติ" if locale == "th" else "Abnormal",
    }
    if display_metric == "BMI":
        chart_criteria = {
            "normal": "18.5 ≤ BMI < 23 kg/m²" if locale == "th" else "18.5 ≤ BMI < 23 kg/m²",
            "borderline": "23 ≤ BMI < 25 kg/m²" if locale == "th" else "23 ≤ BMI < 25 kg/m²",
            "abnormal": "BMI < 18.5 หรือ BMI ≥ 25 kg/m²" if locale == "th" else "BMI < 18.5 or BMI ≥ 25 kg/m²",
        }
    elif display_metric == "BP":
        chart_criteria = {
            "normal": "ตัวบน < 130 และตัวล่าง < 80 mmHg" if locale == "th" else "Systolic <130 and diastolic <80 mmHg",
            "borderline": "ตัวบน 130–139 หรือตัวล่าง 80–89 mmHg โดยไม่มีค่าผิดปกติ" if locale == "th" else "Systolic 130–139 or diastolic 80–89 mmHg, with neither in the abnormal range",
            "abnormal": "ตัวบน ≥ 140 หรือตัวล่าง ≥ 90 mmHg" if locale == "th" else "Systolic ≥140 or diastolic ≥90 mmHg",
        }
    elif display_metric == TG_HDL_RATIO:
        chart_criteria = {
            "normal": f"TG/HDL-C < {TG_HDL_RESEARCH_CUTOFF:g}" if locale == "th" else f"TG/HDL-C < {TG_HDL_RESEARCH_CUTOFF:g}",
            "borderline": "ไม่มีเกณฑ์กลุ่มเฝ้าระวัง" if locale == "th" else "Not applicable; this indicator uses two categories",
            "abnormal": f"TG/HDL-C ≥ {TG_HDL_RESEARCH_CUTOFF:g}" if locale == "th" else f"TG/HDL-C ≥ {TG_HDL_RESEARCH_CUTOFF:g}",
        }
    else:
        rules = THRESHOLD_RULES[display_metric]
        unit = "mg/dL"
        normal_max = rules["normal_max"]
        borderline_max = rules["borderline_max"]
        chart_criteria = {
            "normal": f"≤ {normal_max:g} {unit}",
            "borderline": f"> {normal_max:g} to ≤ {borderline_max:g} {unit}",
            "abnormal": f"> {borderline_max:g} {unit}",
        }
    chart_copy = build_explore_copy(locale=locale)
    return render_template(
        "dashboard_explore_people.html", exploration=exploration, risk_group=risk_group,
        group_metric=group_metric, chart_metric=chart_metric, display_metric=display_metric,
        selected_state=selected_state, state_keys=state_keys,
        chart_rows=chart_rows, chart_json=chart_rows,
        chart_state_labels=chart_state_labels,
        chart_criteria=chart_criteria,
        chart_transition_label=chart_copy["risk_stages"][selected_state],
        screening_metrics=EXPLORE_SCREENING_METRICS,
        explore_copy=chart_copy, minimum_cell_size=minimum_cell_size, locale=locale,
    ), {"Cache-Control": "no-store"}


@main_bp.route("/dashboard/explore/people/summary", methods=["POST"])
def dashboard_explore_people_summary():
    locale = get_current_locale()
    minimum_cell_size = current_app.config.get("MIN_CELL_SIZE", 5)
    try:
        rows = json.loads(request.form.get("chart_json", ""))
    except (TypeError, ValueError):
        rows = None
    group_metric = request.form.get("group_metric", "")
    chart_metric = request.form.get("chart_metric", "")
    display_metric = request.form.get("display_metric", "")
    selected_state = request.form.get("state", "")
    risk_group = request.form.get("risk_group", "")
    year = request.form.get("year", type=int)
    previous_year = request.form.get("previous_year", type=int)
    state_keys = {"persistent_normal_pct", "returned_normal_pct", "improving_pct", "deteriorating_pct",
                  "persistent_borderline_pct", "persistent_abnormal_pct"}
    if (not isinstance(rows, list) or len(rows) > 300
            or group_metric not in EXPLORE_SCREENING_METRICS
            or chart_metric not in EXPLORE_SCREENING_METRICS
            or display_metric not in EXPLORE_SCREENING_METRICS
            or selected_state not in state_keys or risk_group not in {"low", "middle", "high"}
            or year is None or previous_year is None or previous_year >= year):
        return render_template("dashboard/_people_ai_summary_result.html", error=translate("explore.no_data", locale=locale))

    verified_rows = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        organization = row.get("organization")
        denominator = row.get("denominator")
        counts = [row.get(f"{status}_count") for status in ("normal", "borderline", "abnormal")]
        percentages = [row.get(f"{status}_percentage") for status in ("normal", "borderline", "abnormal")]
        if (not isinstance(organization, str) or not organization.strip()
                or not isinstance(denominator, int) or denominator < minimum_cell_size
                or any(not isinstance(count, int) or isinstance(count, bool) or count < 0 for count in counts)
                or sum(counts) != denominator
                or any(not isinstance(value, (int, float)) or not isfinite(value) or value < 0 or value > 100 for value in percentages)
                or any(0 < count < minimum_cell_size for count in counts)
                or abs(sum(percentages) - 100) > 0.11):
            continue
        verified_rows.append({
            "organization": organization.strip()[:180],
            "people_in_cohort_with_chart_value": denominator,
            **{status: {"people": count, "percent": percentage}
               for status, count, percentage in zip(("normal", "borderline", "abnormal"), counts, percentages)},
        })
    if not verified_rows:
        return render_template("dashboard/_people_ai_summary_result.html", error=translate("explore.no_data", locale=locale))

    explore_copy = build_explore_copy(locale=locale)
    cohort_state_label = explore_copy["risk_stages"][selected_state]
    if locale == "th":
        thai_state_descriptions = {
            "persistent_normal_pct": "มีผลอยู่ในเกณฑ์ปกติทั้งสองปี",
            "returned_normal_pct": "กลับมาอยู่ในเกณฑ์ปกติในปีที่สอง",
            "improving_pct": "ผลตรวจดีขึ้นแต่ยังไม่ปกติ",
            "deteriorating_pct": "ผลตรวจแย่ลง",
            "persistent_borderline_pct": "มีผลอยู่ในกลุ่มเฝ้าระวังทั้งสองปี",
            "persistent_abnormal_pct": "มีผลอยู่ในกลุ่มผิดปกติทั้งสองปี",
        }
        cohort_description = (
            f"กลุ่มพนักงานที่ประเมินจากค่า {chart_metric} และ{thai_state_descriptions[selected_state]}"
        )
    else:
        cohort_description = f"Employees assessed by {chart_metric} whose result {cohort_state_label}"
    state_guidance = {
        "persistent_normal_pct": (
            "The cohort parameter was normal in both years; describe this as a stable normal pattern." if locale != "th"
            else "ตัวชี้วัดที่ใช้กำหนดกลุ่มอยู่ในเกณฑ์ปกติทั้งสองปี ให้อธิบายว่าเป็นรูปแบบปกติที่คงที่"
        ),
        "returned_normal_pct": (
            "The cohort parameter moved from a non-normal category to normal in the reporting year." if locale != "th"
            else "ตัวชี้วัดที่ใช้กำหนดกลุ่มเปลี่ยนจากเกณฑ์ที่ไม่ปกติมาอยู่ในเกณฑ์ปกติในปีรายงาน"
        ),
        "improving_pct": (
            "The cohort parameter improved to a less concerning category but remained non-normal in the reporting year." if locale != "th"
            else "ตัวชี้วัดที่ใช้กำหนดกลุ่มดีขึ้นไปอยู่ในเกณฑ์ที่น่ากังวลน้อยลง แต่ยังไม่ปกติในปีรายงาน"
        ),
        "deteriorating_pct": (
            "The cohort parameter moved to a more concerning category in the reporting year." if locale != "th"
            else "ตัวชี้วัดที่ใช้กำหนดกลุ่มเปลี่ยนไปสู่เกณฑ์ที่น่ากังวลมากขึ้นในปีรายงาน"
        ),
        "persistent_borderline_pct": (
            "The cohort parameter remained borderline in both years; describe this as persistent monitoring status." if locale != "th"
            else "ตัวชี้วัดที่ใช้กำหนดกลุ่มอยู่ในกลุ่มเฝ้าระวังทั้งสองปี ให้อธิบายว่าเป็นสถานะเฝ้าระวังที่ต่อเนื่อง"
        ),
        "persistent_abnormal_pct": (
            "The cohort parameter remained abnormal in both years; describe this as a persistent abnormal screening pattern." if locale != "th"
            else "ตัวชี้วัดที่ใช้กำหนดกลุ่มอยู่ในกลุ่มผิดปกติทั้งสองปี ให้อธิบายว่าเป็นรูปแบบผลคัดกรองผิดปกติที่ต่อเนื่อง"
        ),
    }
    aggregated_context = {
        "risk_group_basis": group_metric,
        "cohort_parameter": chart_metric,
        "cohort_transition_state": cohort_state_label,
        "cohort_description": cohort_description,
        "cohort_membership_constraint": state_guidance[selected_state],
        "selected_state_interpretation_guidance": state_guidance[selected_state],
        "organization_risk_group": risk_group,
        "chart_parameter": display_metric,
        "reporting_year": year,
        "comparison_year": previous_year,
        "chart_parameter_period": (
            "reporting year only; these categories do not describe its year-to-year transition" if locale != "th"
            else "จำแนกสถานะของตัวชี้วัดในแผนภูมิจากปีรายงานเท่านั้น ไม่ใช่การเปลี่ยนแปลงระหว่างสองปี"
        ),
        "classification_statuses": ["normal", "borderline", "abnormal"],
        "privacy_minimum": minimum_cell_size,
        "organization_summaries": verified_rows,
    }
    try:
        answer, model = generate_exploration_brief(
            aggregated_context,
            base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
            model=current_app.config.get("LOCAL_LLM_MODEL"),
            api_key=current_app.config.get("LOCAL_LLM_API_KEY"),
            locale=locale,
        )
        invalid_thai_claim = False
        if locale == "th":
            answer_lower = answer.casefold()
            invalid_thai_claim = (
                "มีแนวโน้ม" in answer
                or "มีความสัมพันธ์" in answer
                or "สัมพันธ์กับ" in answer
                or (selected_state == "persistent_abnormal_pct" and cohort_description not in answer)
                or (chart_metric == "BMI" and selected_state == "persistent_abnormal_pct"
                    and ("bmi อยู่ในเกณฑ์เสี่ยง" in answer_lower or "ค่า bmi เสี่ยง" in answer_lower))
            )
        if invalid_thai_claim:
            top_organizations = sorted(
                verified_rows,
                key=lambda row: (-row["abnormal"]["percent"], row["organization"].casefold()),
            )[:3]
            organization_facts = " และ ".join(
                f"{row['organization']} ({row['abnormal']['percent']:.1f}%, n={row['people_in_cohort_with_chart_value']})"
                for row in top_organizations
            )
            answer = (
                f"Key Finding: {cohort_description} โดยในปี {year} สัดส่วนผู้มีค่า {display_metric} ผิดปกติสูงสุดในข้อมูลที่แสดง ได้แก่ {organization_facts}\n\n"
                f"Interpretation: ตัวเลขนี้เป็นสัดส่วนผลตรวจ {display_metric} ในปีรายงาน เฉพาะพนักงานในกลุ่มที่เลือกและมีผลตรวจที่จำแนกได้ ไม่ได้แสดงแนวโน้มหรือความสัมพันธ์เชิงสาเหตุ\n\n"
                f"Suggested Next Investigation: เปรียบเทียบจำนวนและสัดส่วนของแต่ละหน่วยงานกับกลุ่มสถานะอื่น โดยใช้เกณฑ์เดียวกัน"
            )
            model = f"{model} (validated summary)"
        heading_map = {
            "key finding": "ข้อค้นพบสำคัญ" if locale == "th" else "Key finding",
            "headline": "ข้อค้นพบสำคัญ" if locale == "th" else "Key finding",
            "interpretation": "การตีความ" if locale == "th" else "Interpretation",
            "suggested next investigation": "สิ่งที่ควรตรวจสอบต่อ" if locale == "th" else "Suggested next investigation",
        }
        sections = []
        active_section = None
        for line in answer.splitlines():
            stripped = line.strip().strip("*# ")
            normalized = stripped.lower()
            heading = next((key for key in heading_map if normalized == key or normalized.startswith(f"{key}:")), None)
            if heading:
                active_section = {"title": heading_map[heading], "paragraphs": [], "bullets": []}
                sections.append(active_section)
                remainder = stripped[len(heading):].lstrip(": ").strip()
                if remainder:
                    active_section["paragraphs"].append(remainder)
            elif active_section and stripped:
                if stripped.startswith(("- ", "• ", "* ")):
                    active_section["bullets"].append(stripped[2:].strip())
                else:
                    active_section["paragraphs"].append(stripped)
        if not any(section["paragraphs"] or section["bullets"] for section in sections):
            sections = []
        return render_template("dashboard/_people_ai_summary_result.html", answer=answer,
                               summary_sections=sections, model=model)
    except LocalLLMError:
        current_app.logger.exception("Local LLM people chart summary generation failed")
        error = translate("dashboard.status.llm_unavailable", locale=locale)
    except Exception:
        current_app.logger.exception("Unexpected error during people chart AI summary generation")
        error = translate("dashboard.status.llm_unavailable", locale=locale)
    return render_template("dashboard/_people_ai_summary_result.html", error=error)


@main_bp.route("/dashboard/participation")
def dashboard_participation():
    locale = get_current_locale()
    available_years, year, previous = dashboard_year_scope()
    remember_dashboard_years(year, previous)
    yoy_brief = generate_yoy_brief(locale=locale)
    participation_department = request.args.get("department", type=str)
    if not yoy_brief.get("previous_year"):
        return render_template("dashboard_participation.html", yoy_brief=yoy_brief,
            available_years=available_years, selected_year=yoy_brief.get("latest_year"),
            comparison_year=None, participation=None, selected_comparison=None,
            participation_copy=build_participation_copy(locale=locale),
            participation_department=participation_department)
    participation = yoy_brief.get("participation")
    if participation_department or participation is None:
        participation = build_participation_analysis(
            previous_year=yoy_brief.get("previous_year") or 0,
            current_year=yoy_brief.get("latest_year") or 0,
            department=participation_department,
            organization_key=selected_organization_key(),
            locale=locale,
            minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5),
        )

    selected_measure = request.args.get("measure", type=str) or "BMI"
    selected_comparison = next(
        (comparison for comparison in participation["measure_comparisons"] if comparison["measure"] == selected_measure),
        participation["measure_comparisons"][0] if participation["measure_comparisons"] else None,
    )
    if selected_comparison is None:
        selected_comparison = {
            "measure": selected_measure,
            "measure_label": selected_measure,
            "group_rows": [],
            "summary": "",
            "cautions": [],
            "cross_sectional_change": 0.0,
            "paired_returner_change": 0.0,
            "participant_composition_difference": 0.0,
        }

    return render_template(
        "dashboard_participation.html",
        available_years=available_years,
        selected_year=yoy_brief.get("latest_year"),
        comparison_year=yoy_brief.get("previous_year"),
        yoy_brief=yoy_brief,
        participation=participation,
        selected_measure=selected_measure,
        selected_comparison=selected_comparison,
        participation_copy=build_participation_copy(locale=locale),
        participation_department=participation_department,
    )


@main_bp.route("/api/analytics/participation")
def api_participation():
    locale = get_current_locale()
    previous_year = request.args.get("previous_year", type=int)
    current_year = request.args.get("current_year", type=int)
    indicator = (request.args.get("indicator") or "").strip()
    department = request.args.get("department", type=str)

    if previous_year is None or current_year is None:
        return jsonify({"success": False, "error": "previous_year and current_year are required."}), 400
    if previous_year >= current_year:
        return jsonify({"success": False, "error": "previous_year must be less than current_year."}), 400
    if not indicator:
        return jsonify({"success": False, "error": "indicator is required."}), 400
    if indicator not in PARTICIPATION_MEASURES:
        return jsonify({"success": False, "error": f"Unsupported indicator: {indicator}"}), 400

    payload = build_participation_api_response(
        previous_year=previous_year,
        current_year=current_year,
        indicator=indicator,
        department=department,
        organization_key=selected_organization_key(),
        locale=locale,
        minimum_cell_size=current_app.config.get("MIN_CELL_SIZE", 5),
    )
    return jsonify(payload)


@main_bp.route("/dashboard/ai-summary")
def dashboard_ai_summary():
    locale = get_current_locale()
    dashboard_context = build_dashboard_context()
    yoy_brief = generate_yoy_brief(locale=locale)
    verified_insights = select_top_priority_insights(
        build_verified_insight_packets(
            matched_cohort_comparison=yoy_brief.get("matched_cohort_comparison", []),
            trajectory_measure_summary=yoy_brief.get("trajectory_measure_summary", []),
        ),
        limit=3,
    )
    verified_payload = build_verified_insight_payload(
        verified_insights,
        latest_year=yoy_brief.get("latest_year"),
        previous_year=yoy_brief.get("previous_year"),
    )

    try:
        summary, model = generate_dashboard_summary(
            verified_payload,
            base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
            model=current_app.config.get("LOCAL_LLM_MODEL"),
            api_key=current_app.config.get("LOCAL_LLM_API_KEY"),
            locale=locale,
        )
    except LocalLLMError:
        current_app.logger.exception("Local LLM dashboard summary generation failed")
        return jsonify(
            {
                "success": False,
                "error": translate("dashboard.status.llm_unavailable", locale=locale),
            }
        )
    except Exception:
        current_app.logger.exception("Unexpected error during dashboard AI summary generation")
        return jsonify(
            {
                "success": False,
                "error": translate("dashboard.status.llm_unavailable", locale=locale),
            }
        )

    return jsonify(
        {
            "success": True,
            "summary": summary,
            "model": model,
            "generated_at": datetime.now(UTC).isoformat(),
        }
    )


@main_bp.route("/dashboard/ask-ai", methods=["POST"])
def dashboard_ask_ai():
    locale = get_current_locale()
    payload = request.get_json(silent=True) or {}
    question = (payload.get("question") or "").strip()

    if not question:
        return jsonify({"success": False, "error": translate("dashboard.status.question_required", locale=locale)}), 400

    if is_sql_style_question(question):
        return jsonify(
            {
                "success": False,
                "error": translate("dashboard.ask_ai.sql_not_supported", locale=locale),
            }
        ), 400

    dashboard_context = build_dashboard_context()
    aggregated_context = build_dashboard_qa_payload(dashboard_context)

    try:
        answer, model = answer_dashboard_question(
            question,
            aggregated_context,
            base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
            model=current_app.config.get("LOCAL_LLM_MODEL"),
            api_key=current_app.config.get("LOCAL_LLM_API_KEY"),
            locale=locale,
        )
    except LocalLLMError:
        current_app.logger.exception("Local LLM dashboard question answering failed")
        return jsonify(
            {
                "success": False,
                "error": translate("dashboard.status.llm_unavailable", locale=locale),
            }
        )
    except Exception:
        current_app.logger.exception("Unexpected error during dashboard AI question answering")
        return jsonify(
            {
                "success": False,
                "error": translate("dashboard.status.llm_unavailable", locale=locale),
            }
        )

    return jsonify(
        {
            "success": True,
            "answer": answer,
            "model": model,
            "generated_at": datetime.now(UTC).isoformat(),
        }
    )


@main_bp.route("/explore/query", methods=["POST"])
def explore_query():
    locale = get_current_locale()
    payload = request.get_json(silent=True) or {}
    question = (payload.get("question") or "").strip()
    intent = (payload.get("intent") or "").strip()

    if not question or not intent:
        return jsonify(
            {
                "answer": translate("explore.no_data", locale=locale),
                "chart_spec": None,
                "table_data": None,
                "evidence": [],
                "suggested_next_questions": [],
            }
        ), 400

    yoy_brief = generate_yoy_brief(locale=locale)
    dashboard_context = build_dashboard_context()
    aggregated_context = build_dashboard_qa_payload(dashboard_context)
    aggregated_context["year_over_year_brief"] = yoy_brief

    rule_based_response = build_rule_based_exploration_response(intent, question, yoy_brief)
    if rule_based_response is None:
        return jsonify(
            {
                "answer": translate("explore.no_data", locale=locale),
                "chart_spec": None,
                "table_data": None,
                "evidence": [],
                "suggested_next_questions": [],
            }
        ), 400

    try:
        llm_answer, model = answer_dashboard_question(
            question,
            aggregated_context,
            base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
            model=current_app.config.get("LOCAL_LLM_MODEL"),
            api_key=current_app.config.get("LOCAL_LLM_API_KEY"),
            locale=locale,
        )
        current_app.logger.info(
            "Exploration query LLM call succeeded for intent=%s with response_length=%s",
            intent,
            len(llm_answer),
        )
        response_payload = {
            **rule_based_response,
            "answer": llm_answer,
            "model": model,
            "generated_at": datetime.now(UTC).isoformat(),
        }
    except LocalLLMError as exc:
        current_app.logger.warning(
            "Exploration query LLM enhancement failed for intent=%s: %s",
            intent,
            exc,
        )
        response_payload = {
            **rule_based_response,
            "answer": translate("dashboard.status.llm_unavailable", locale=locale),
            "warning": str(exc),
        }
    except Exception:
        current_app.logger.exception("Unexpected exploration query failure")
        response_payload = {
            **rule_based_response,
            "answer": translate("dashboard.status.llm_unavailable", locale=locale),
            "warning": translate("dashboard.status.llm_unavailable", locale=locale),
        }

    return jsonify(response_payload)


@main_bp.route("/persons")
def persons():
    search_query = request.args.get("q", "").strip()
    people_query = DimPerson.query
    organization_key = selected_organization_key()
    if organization_key is not None:
        _, year, _ = dashboard_year_scope()
        people_query = people_query.filter(DimPerson.person_key.in_(
            db.session.query(FactPersonCheckupSnapshot.person_key).join(DimDate).filter(
                DimDate.checkup_year == year, snapshot_scope(organization_key))))

    if search_query:
        like_pattern = f"%{search_query}%"
        people_query = people_query.filter(
            or_(
                DimPerson.full_name.ilike(like_pattern),
                DimPerson.employee_id.ilike(like_pattern),
                DimPerson.cms_code.ilike(like_pattern),
            )
        )

    people = people_query.order_by(DimPerson.full_name.asc()).all()
    return render_template("persons.html", people=people, search_query=search_query)


def _load_forecast_rows(organization):
    if organization is None:
        return (
            FactPopulationForecast.query.join(DimMeasure, FactPopulationForecast.measure_key == DimMeasure.measure_key)
            .join(DimDate, FactPopulationForecast.base_date_key == DimDate.date_key)
            .order_by(DimMeasure.measure_name.asc(), DimDate.checkup_date.desc())
            .all()
        )
    trajectory_rows = (
        FactHealthTrajectory.query.join(DimDate, FactHealthTrajectory.to_date_key == DimDate.date_key)
        .filter(trajectory_scope(organization.organization_key))
        .order_by(DimDate.checkup_date.asc(), FactHealthTrajectory.trajectory_key.asc())
        .all()
    )
    trajectories_by_measure = defaultdict(list)
    for row in trajectory_rows:
        trajectories_by_measure[row.measure_key].append(row)

    forecast_rows = []
    for measure_key, rows in trajectories_by_measure.items():
        probabilities = build_transition_probabilities(rows)
        current_state = load_current_state_counts(rows)
        if probabilities is None or current_state is None:
            continue
        base_date_key, current_normal, current_borderline, current_abnormal = current_state
        current_counts = (current_normal, current_borderline, current_abnormal)
        if sum(current_counts) == 0:
            continue
        forecast_counts = forecast_next_state(current_counts, probabilities)
        measure = db.session.get(DimMeasure, measure_key)
        base_date = db.session.get(DimDate, base_date_key)
        if measure is None or base_date is None:
            continue
        forecast_rows.append(SimpleNamespace(
            measure_key=measure_key,
            measure=measure,
            base_date=base_date,
            forecast_horizon_years=1,
            current_normal_count=current_normal,
            current_borderline_count=current_borderline,
            current_abnormal_count=current_abnormal,
            forecast_normal_count=round(forecast_counts[0], 2),
            forecast_borderline_count=round(forecast_counts[1], 2),
            forecast_abnormal_count=round(forecast_counts[2], 2),
            **{name: round(value, 4) for name, value in probabilities.items()},
            interpretation=build_forecast_interpretation(
                measure.measure_name, current_counts, forecast_counts, probabilities, None
            ),
        ))
    forecast_rows.sort(key=lambda row: row.measure.measure_name.casefold())
    return forecast_rows


def _rule_based_forecast_interpretation(forecast, copy, locale):
    if locale != "th":
        return forecast.interpretation
    transition_candidates = [
        ("normal", "abnormal", forecast.normal_to_abnormal_prob),
        ("borderline", "abnormal", forecast.borderline_to_abnormal_prob),
        ("abnormal", "abnormal", forecast.abnormal_to_abnormal_prob),
    ]
    from_state, to_state, _ = max(transition_candidates, key=lambda item: item[2])
    direction_key = (
        "interpretation_increase"
        if forecast.forecast_abnormal_count > forecast.current_abnormal_count
        else "interpretation_decrease"
    )
    return copy[direction_key].format(
        measure=forecast.measure.measure_name,
        transition=f"{copy['states'][from_state]} → {copy['states'][to_state]}",
    )


@main_bp.route("/forecast")
def forecast():
    organization = selected_organization()
    locale = get_current_locale()
    forecast_copy = build_forecast_copy(locale=locale)
    forecast_rows = _load_forecast_rows(organization)

    if not forecast_rows:
        return render_template(
            "forecast.html", forecast_rows=[], selected_forecast=None, selected_measure_key=None,
            forecast_organization=organization, forecast_copy=forecast_copy,
        )

    latest_by_measure: dict[int, object] = {}
    for row in forecast_rows:
        latest_by_measure.setdefault(row.measure_key, row)

    available_forecasts = list(latest_by_measure.values())
    selected_measure_key = request.args.get("measure_key", type=int)
    if selected_measure_key is None or selected_measure_key not in latest_by_measure:
        selected_forecast = available_forecasts[0]
        selected_measure_key = selected_forecast.measure_key
    else:
        selected_forecast = latest_by_measure[selected_measure_key]

    forecast_interpretation = _rule_based_forecast_interpretation(selected_forecast, forecast_copy, locale)

    return render_template(
        "forecast.html",
        forecast_rows=available_forecasts,
        selected_forecast=selected_forecast,
        selected_measure_key=selected_measure_key,
        forecast_organization=organization,
        forecast_copy=forecast_copy,
        forecast_interpretation=forecast_interpretation,
    )


@main_bp.route("/forecast/interpretation", methods=["POST"])
def forecast_interpretation():
    organization = selected_organization()
    measure_key = request.args.get("measure_key", type=int)
    forecast = next(
        (row for row in _load_forecast_rows(organization) if row.measure_key == measure_key),
        None,
    )
    if forecast is None:
        abort(404)

    locale = get_current_locale()
    forecast_copy = build_forecast_copy(locale=locale)
    interpretation = _rule_based_forecast_interpretation(forecast, forecast_copy, locale)
    source_label = forecast_copy["rule_source"]
    states = ("normal", "borderline", "abnormal")
    matrix = {
        source: {
            target: getattr(forecast, f"{source}_to_{target}_prob")
            for target in states
        }
        for source in states
    }
    try:
        interpretation, model_name = generate_forecast_interpretation(
            forecast.measure.measure_name,
            matrix,
            base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
            model=current_app.config.get("LOCAL_LLM_MODEL"),
            api_key=current_app.config.get("LOCAL_LLM_API_KEY"),
            locale=locale,
        )
        source_label = forecast_copy["llm_source"].format(model=model_name)
    except Exception:
        current_app.logger.exception(
            "LLM forecast interpretation failed for measure_key=%s; using rule-based interpretation",
            measure_key,
        )

    return render_template(
        "_forecast_interpretation_content.html",
        interpretation=interpretation,
        source_label=source_label,
    )


@main_bp.route("/executive-summary")
def executive_summary():
    if selected_organization_key() is not None:
        return redirect(url_for("main.dashboard", organization_id=selected_organization_key(),
            year=request.args.get("year"), previous_year=request.args.get("previous_year"), lang=get_current_locale()))
    summary = generate_executive_summary()
    return render_template("executive_summary.html", summary=summary)


@main_bp.route("/data-quality")
def data_quality():
    if selected_organization_key() is not None:
        return render_template("data_quality.html", summary=None, missingness_rows=[], invalid_rows=[], trajectory_rows=[], forecast_rows=[])
    quality_rows = FactDataQuality.query.join(
        DimMeasure,
        FactDataQuality.measure_key == DimMeasure.measure_key,
        isouter=True,
    ).order_by(FactDataQuality.check_type.asc(), DimMeasure.measure_name.asc()).all()

    if not quality_rows:
        return render_template(
            "data_quality.html",
            summary=None,
            missingness_rows=[],
            invalid_rows=[],
            trajectory_rows=[],
            forecast_rows=[],
        )

    summary = {
        "total_checks": len(quality_rows),
        "ok_count": len([row for row in quality_rows if row.warning_level == "ok"]),
        "caution_count": len([row for row in quality_rows if row.warning_level == "caution"]),
        "high_risk_count": len([row for row in quality_rows if row.warning_level == "high_risk"]),
    }
    missingness_rows = [row for row in quality_rows if row.check_type == "missing_values_by_measure"]
    invalid_rows = [
        row
        for row in quality_rows
        if row.check_type in {
            "invalid_numeric_values",
            "implausible_bmi_values",
            "implausible_blood_pressure_values",
            "missing_person_identifiers",
            "duplicate_person_year_checkups",
        }
    ]
    trajectory_rows = [row for row in quality_rows if row.check_type == "trajectory_readiness"]
    forecast_rows = [row for row in quality_rows if row.check_type == "forecast_readiness"]

    return render_template(
        "data_quality.html",
        summary=summary,
        missingness_rows=missingness_rows,
        invalid_rows=invalid_rows,
        trajectory_rows=trajectory_rows,
        forecast_rows=forecast_rows,
    )


@main_bp.route("/person/<int:person_id>")
def person_detail(person_id: int):
    person = DimPerson.query.get_or_404(person_id)
    organization_key = selected_organization_key()
    through_year = request.args.get("year", type=int)
    if organization_key is not None and not FactPersonCheckupSnapshot.query.filter(
        FactPersonCheckupSnapshot.person_key == person_id, snapshot_scope(organization_key)).first():
        abort(404)

    latest_snapshot = (
        FactPersonCheckupSnapshot.query.join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
        .filter(FactPersonCheckupSnapshot.person_key == person.person_key)
        .filter(snapshot_scope(organization_key))
        .filter(DimDate.checkup_year <= through_year if through_year is not None else True)
        .order_by(desc(DimDate.checkup_date), desc(FactPersonCheckupSnapshot.snapshot_key))
        .first()
    )

    measurements = (
        FactCheckupMeasurement.query.join(DimDate, FactCheckupMeasurement.date_key == DimDate.date_key)
        .filter(FactCheckupMeasurement.person_key == person.person_key)
        .filter(measurement_scope(organization_key))
        .filter(DimDate.checkup_year <= through_year if through_year is not None else True)
        .order_by(
            desc(DimDate.checkup_date),
            FactCheckupMeasurement.measure_key.asc(),
            FactCheckupMeasurement.fact_key.asc(),
        )
        .all()
    )
    trajectories = (
        FactHealthTrajectory.query.join(
            DimDate,
            FactHealthTrajectory.to_date_key == DimDate.date_key,
        )
        .filter(FactHealthTrajectory.person_key == person.person_key)
        .filter(trajectory_scope(organization_key))
        .filter(DimDate.checkup_year <= through_year if through_year is not None else True)
        .order_by(desc(DimDate.checkup_date), FactHealthTrajectory.measure_key.asc())
        .all()
    )
    latest_checkup_date, top_health_concerns = build_latest_health_concerns(latest_snapshot, measurements)
    longitudinal_concerns = build_longitudinal_health_concerns(trajectories)
    transition_chart = build_transition_chart_data(
        trajectories,
        concern_codes={row["code"] for row in longitudinal_concerns},
    )
    latest_health_summary = None
    if latest_checkup_date and top_health_concerns:
        latest_health_summary = load_or_create_person_health_summary(
            person_key=person.person_key,
            checkup_date=latest_checkup_date,
            concerns=top_health_concerns,
            base_url=current_app.config.get("LOCAL_LLM_BASE_URL"),
            model=current_app.config.get("LOCAL_LLM_MODEL"),
            api_key=current_app.config.get("LOCAL_LLM_API_KEY"),
            locale=get_current_locale(),
        )

    return render_template(
        "person_detail.html",
        person=person,
        latest_snapshot=latest_snapshot,
        measurements=measurements,
        latest_checkup_date=latest_checkup_date,
        top_health_concerns=top_health_concerns,
        latest_health_summary=latest_health_summary,
        longitudinal_concerns=longitudinal_concerns,
        transition_chart=transition_chart,
    )


def build_latest_health_concerns(
    latest_snapshot: FactPersonCheckupSnapshot | None,
    measurements: list[FactCheckupMeasurement],
) -> tuple[object | None, list[dict]]:
    dated_measurements = [row for row in measurements if row.date and row.date.checkup_date]
    available_dates = [row.date.checkup_date for row in dated_measurements]
    if latest_snapshot and latest_snapshot.date and latest_snapshot.date.checkup_date:
        available_dates.append(latest_snapshot.date.checkup_date)
    if not available_dates:
        return None, []

    latest_date = max(available_dates)
    candidates: list[dict] = []
    seen_codes: set[str] = set()

    for row in dated_measurements:
        if row.date.checkup_date != latest_date or row.measure.measure_code in seen_codes:
            continue
        code = row.measure.measure_code
        status = classify_status(code, row.value_numeric)
        if status not in {"abnormal", "borderline"}:
            continue
        seen_codes.add(code)
        candidates.append(
            {
                "code": code,
                "name": row.measure.measure_name,
                "value": row.value_numeric,
                "unit": row.measure.unit,
                "status": status,
                "severity_score": health_concern_severity(code, row.value_numeric, status),
            }
        )

    if latest_snapshot and latest_snapshot.date and latest_snapshot.date.checkup_date == latest_date:
        bmi_status = classify_status("BMI", latest_snapshot.bmi)
        if bmi_status in {"abnormal", "borderline"} and "BMI" not in seen_codes:
            candidates.append(
                {
                    "code": "BMI",
                    "name": "Body Mass Index",
                    "value": latest_snapshot.bmi,
                    "unit": "kg/m²",
                    "status": bmi_status,
                    "severity_score": health_concern_severity("BMI", latest_snapshot.bmi, bmi_status),
                }
            )

    candidates.sort(
        key=lambda row: (
            0 if row["status"] == "abnormal" else 1,
            -row["severity_score"],
            row["name"].lower(),
        )
    )
    return latest_date, candidates[:3]


def health_concern_severity(measure_code: str, value: float | None, status: str) -> float:
    if value is None:
        return 0.0
    rules = THRESHOLD_RULES[measure_code]
    if measure_code == "BMI" and value < BMI_NORMAL_MIN:
        return (BMI_NORMAL_MIN - value) / BMI_NORMAL_MIN
    if measure_code in HIGHER_IS_BETTER:
        boundary = rules["borderline_min"] if status == "abnormal" else rules["normal_min"]
        return max((boundary - value) / boundary, 0.0)
    boundary = rules["borderline_max"] if status == "abnormal" else rules["normal_max"]
    return max((value - boundary) / boundary, 0.0)


def build_longitudinal_health_concerns(trajectories: list[FactHealthTrajectory]) -> list[dict]:
    rows_by_measure: dict[int, list[FactHealthTrajectory]] = defaultdict(list)
    for row in trajectories:
        rows_by_measure[row.measure_key].append(row)

    concerns = []
    for rows in rows_by_measure.values():
        dated_rows = [row for row in rows if row.to_date and row.to_date.checkup_date]
        if not dated_rows:
            continue
        latest = max(dated_rows, key=lambda row: row.to_date.checkup_date)
        persistent_count = sum(row.status_transition == "abnormal_to_abnormal" for row in rows)
        higher_risk_count = sum(row.risk_direction == "higher_risk" for row in rows)
        latest_is_worsening = latest.risk_direction == "higher_risk"

        if latest.current_status not in {"abnormal", "borderline"}:
            continue
        if not persistent_count and not higher_risk_count:
            continue

        if latest_is_worsening:
            signal_key = "person.longitudinal.worsened"
        elif persistent_count:
            signal_key = "person.longitudinal.persistent"
        else:
            signal_key = "person.longitudinal.previously_worsened"

        concerns.append(
            {
                "name": latest.measure.measure_name,
                "code": latest.measure.measure_code,
                "status": latest.current_status,
                "previous_status": latest.previous_status,
                "signal_key": signal_key,
                "transition": latest.status_transition,
                "transition_tag_class": transition_tag_class(latest.status_transition),
                "from_date": latest.from_date.checkup_date,
                "to_date": latest.to_date.checkup_date,
                "previous_value": latest.previous_value,
                "current_value": latest.current_value,
                "unit": latest.measure.unit,
                "latest_is_worsening": latest_is_worsening,
                "persistent_count": persistent_count,
                "higher_risk_count": higher_risk_count,
            }
        )

    return sorted(
        concerns,
        key=lambda row: (
            not row["latest_is_worsening"],
            -row["persistent_count"],
            -row["higher_risk_count"],
            row["name"].lower(),
        ),
    )


def transition_tag_class(status_transition: str) -> str:
    if status_transition in {"normal_to_abnormal", "abnormal_to_abnormal"}:
        return "is-danger"
    if status_transition in {"borderline_to_abnormal", "normal_to_borderline"}:
        return "is-warning"
    if status_transition == "borderline_to_borderline":
        return "is-warning is-light"
    if status_transition in {
        "normal_to_normal",
        "abnormal_to_normal",
        "abnormal_to_borderline",
        "borderline_to_normal",
    }:
        return "is-success"
    return "is-info is-light"


def build_transition_chart_data(
    trajectories: list[FactHealthTrajectory], *, concern_codes: set[str]
) -> dict:
    rows_by_measure: dict[int, list[FactHealthTrajectory]] = defaultdict(list)
    all_dates: set[str] = set()
    for row in trajectories:
        if row.measure.measure_code not in concern_codes or not row.from_date or not row.to_date:
            continue
        rows_by_measure[row.measure_key].append(row)
        all_dates.add(row.from_date.checkup_date.isoformat())
        all_dates.add(row.to_date.checkup_date.isoformat())

    series = []
    for rows in rows_by_measure.values():
        ordered = sorted(rows, key=lambda row: row.to_date.checkup_date)
        statuses_by_date = {ordered[0].from_date.checkup_date.isoformat(): ordered[0].previous_status}
        statuses_by_date.update(
            {row.to_date.checkup_date.isoformat(): row.current_status for row in ordered}
        )
        series.append(
            {
                "code": ordered[0].measure.measure_code,
                "name": ordered[0].measure.measure_name,
                "data": [[checkup_date, status] for checkup_date, status in sorted(statuses_by_date.items())],
            }
        )

    series.sort(key=lambda row: row["name"].lower())
    return {"dates": sorted(all_dates), "series": series}


def load_latest_snapshots(year=None, organization_key=None) -> dict[int, FactPersonCheckupSnapshot]:
    rows = (
        FactPersonCheckupSnapshot.query.join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
        .filter(DimDate.checkup_year == year if year is not None else True, snapshot_scope(organization_key))
        .order_by(
            FactPersonCheckupSnapshot.person_key.asc(),
            desc(DimDate.checkup_date),
            desc(FactPersonCheckupSnapshot.snapshot_key),
        )
        .all()
    )
    latest: dict[int, FactPersonCheckupSnapshot] = {}
    for row in rows:
        latest.setdefault(row.person_key, row)
    return latest


def load_latest_measurements(measure_codes: list[str], year=None, organization_key=None) -> dict[tuple[int, str], float]:
    rows = (
        db.session.query(
            FactCheckupMeasurement.person_key,
            DimMeasure.measure_code,
            FactCheckupMeasurement.value_numeric,
        )
        .join(DimMeasure, FactCheckupMeasurement.measure_key == DimMeasure.measure_key)
        .join(DimDate, FactCheckupMeasurement.date_key == DimDate.date_key)
        .filter(
            DimMeasure.measure_code.in_(measure_codes),
            measurement_scope(organization_key),
            DimDate.checkup_year == year if year is not None else FactCheckupMeasurement.value_numeric.isnot(None),
        )
        .order_by(
            FactCheckupMeasurement.person_key.asc(),
            DimMeasure.measure_code.asc(),
            desc(DimDate.checkup_date),
            desc(FactCheckupMeasurement.fact_key),
        )
        .all()
    )
    latest: dict[tuple[int, str], float] = {}
    for person_key, measure_code, value_numeric in rows:
        latest.setdefault((person_key, measure_code), value_numeric)
    return latest


def build_population_profiles(
    latest_snapshots: dict[int, FactPersonCheckupSnapshot],
    latest_measurements: dict[tuple[int, str], float],
    participant_ids=None,
) -> list[dict]:
    profiles: list[dict] = []

    people = DimPerson.query
    if participant_ids is not None:
        people = people.filter(DimPerson.person_key.in_(participant_ids))
    for person in people.order_by(DimPerson.full_name.asc()).all():
        snapshot = latest_snapshots.get(person.person_key)
        bmi = snapshot.bmi if snapshot else None
        glucose = latest_measurements.get((person.person_key, "Gluc"))
        ldl = latest_measurements.get((person.person_key, "LDL"))
        tg = latest_measurements.get((person.person_key, "TG"))
        hdl = latest_measurements.get((person.person_key, "HDL"))

        profile = {
            "person": person,
            "age": snapshot.age if snapshot else None,
            "bmi": bmi,
            "glucose": glucose,
            "ldl": ldl,
            "tg": tg,
            "hdl": hdl,
            "bmi_status": classify_status("BMI", bmi),
            "glucose_status": classify_status("Gluc", glucose),
            "ldl_status": classify_status("LDL", ldl),
            "tg_status": classify_status("TG", tg),
            "hdl_status": classify_status("HDL", hdl),
        }
        profile["abnormal_marker_count"] = sum(
            profile[status_key] == "abnormal"
            for status_key in ["bmi_status", "glucose_status", "ldl_status", "tg_status", "hdl_status"]
        )
        profiles.append(profile)

    return profiles


def percentage_for_status(profiles: list[dict], status_key: str, target_status: str) -> float:
    known_profiles = [profile for profile in profiles if profile[status_key] != "unknown"]
    if not known_profiles:
        return 0.0
    numerator = len([profile for profile in known_profiles if profile[status_key] == target_status])
    return (numerator / len(known_profiles)) * 100.0


def count_for_status(profiles: list[dict], status_key: str, target_status: str) -> int:
    return len([profile for profile in profiles if profile[status_key] == target_status])


def percentage_with_minimum_abnormal_markers(profiles: list[dict], minimum_count: int) -> float:
    if not profiles:
        return 0.0
    numerator = len([profile for profile in profiles if profile["abnormal_marker_count"] >= minimum_count])
    return (numerator / len(profiles)) * 100.0


def summarize_ncd_risk_burden(profiles: list[dict]) -> list[dict[str, int | float | str]]:
    buckets = {
        "0 abnormal markers": 0,
        "1 abnormal marker": 0,
        "2 abnormal markers": 0,
        "3 or more abnormal markers": 0,
    }

    for profile in profiles:
        abnormal_count = profile["abnormal_marker_count"]
        if abnormal_count == 0:
            buckets["0 abnormal markers"] += 1
        elif abnormal_count == 1:
            buckets["1 abnormal marker"] += 1
        elif abnormal_count == 2:
            buckets["2 abnormal markers"] += 1
        else:
            buckets["3 or more abnormal markers"] += 1

    total_people = len(profiles) or 1
    return [
        {
            "group": label,
            "count": count,
            "percentage": (count / total_people) * 100.0,
        }
        for label, count in buckets.items()
    ]


def load_trajectory_rows() -> list[dict]:
    rows = (
        db.session.query(
            FactHealthTrajectory.person_key,
            FactHealthTrajectory.status_transition,
            FactHealthTrajectory.trajectory_class,
            FactHealthTrajectory.risk_direction,
            DimPerson.department,
            DimMeasure.measure_code,
            DimMeasure.measure_name,
        )
        .join(DimPerson, FactHealthTrajectory.person_key == DimPerson.person_key)
        .join(DimMeasure, FactHealthTrajectory.measure_key == DimMeasure.measure_key)
        .filter(DimMeasure.measure_code.not_in(DASHBOARD_HIDDEN_MEASURES))
        .all()
    )
    return [
        {
            "person_key": row.person_key,
            "status_transition": row.status_transition,
            "trajectory_class": row.trajectory_class,
            "risk_direction": row.risk_direction,
            "department": row.department or "Unassigned",
            "measure_code": row.measure_code,
            "measure_name": row.measure_name,
        }
        for row in rows
    ]


def summarize_population_movement(rows: list[dict]) -> list[dict[str, float | int | str]]:
    counter = Counter(row["status_transition"] for row in rows)
    total = len(rows) or 1
    return [
        {
            "transition": transition,
            "count": counter.get(transition, 0),
            "percentage": (counter.get(transition, 0) / total) * 100.0,
        }
        for transition in MOVEMENT_TRANSITIONS
    ]


def interpret_movement_patterns(movement_summary: list[dict[str, float | int | str]]) -> list[str]:
    counts = {row["transition"]: row["count"] for row in movement_summary}
    total = sum(int(row["count"]) for row in movement_summary) or 1
    messages: list[str] = []

    deterioration_count = int(counts.get("normal_to_borderline", 0)) + int(counts.get("normal_to_abnormal", 0))
    recovery_count = int(counts.get("abnormal_to_normal", 0)) + int(counts.get("abnormal_to_borderline", 0))
    persistent_count = int(counts.get("abnormal_to_abnormal", 0))

    if deterioration_count / total >= 0.15:
        messages.append("Early deterioration signal: people are moving from normal to higher-risk states.")
    if recovery_count / total >= 0.15:
        messages.append("Recovery signal: some high-risk individuals are improving.")
    if persistent_count / total >= 0.15:
        messages.append("Persistent risk signal: abnormal results remain abnormal across years.")

    if not messages:
        messages.append("Movement is mixed across the population; no single transition pattern is currently dominant.")

    return messages


def summarize_department_movement(rows: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[row["department"]].append(row)

    summary: list[dict] = []
    for department, department_rows in grouped.items():
        total = len(department_rows) or 1
        person_count = len({row["person_key"] for row in department_rows})
        summary.append(
            {
                "department": department,
                "person_count": person_count,
                "improving_pct": percentage_from_rows(department_rows, "trajectory_class", "improving"),
                "stable_pct": percentage_from_rows(department_rows, "trajectory_class", "stable"),
                "worsening_pct": percentage_from_rows(department_rows, "trajectory_class", "worsening"),
                "higher_risk_pct": percentage_from_rows(department_rows, "risk_direction", "higher_risk"),
                "remaining_abnormal_pct": (
                    len([row for row in department_rows if row["status_transition"] == "abnormal_to_abnormal"]) / total
                ) * 100.0,
            }
        )

    return sorted(summary, key=lambda row: (-row["worsening_pct"], -row["higher_risk_pct"], row["department"].lower()))


def summarize_measure_movement(rows: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[row["measure_name"]].append(row)

    summary: list[dict] = []
    for measure_name, measure_rows in grouped.items():
        transitions = Counter(row["status_transition"] for row in measure_rows)
        summary.append(
            {
                "measure_name": measure_name,
                "normal_to_borderline": transitions.get("normal_to_borderline", 0),
                "normal_to_abnormal": transitions.get("normal_to_abnormal", 0),
                "borderline_to_abnormal": transitions.get("borderline_to_abnormal", 0),
                "abnormal_to_abnormal": transitions.get("abnormal_to_abnormal", 0),
                "abnormal_to_normal": transitions.get("abnormal_to_normal", 0),
            }
        )

    return sorted(summary, key=lambda row: row["measure_name"].lower())


def rank_priority_departments(department_summary: list[dict]) -> list[dict]:
    return sorted(
        department_summary,
        key=lambda row: (-row["worsening_pct"], -row["higher_risk_pct"], -row["remaining_abnormal_pct"], row["department"].lower()),
    )


def percentage_from_rows(rows: list[dict], field_name: str, target_value: str) -> float:
    if not rows:
        return 0.0
    numerator = len([row for row in rows if row[field_name] == target_value])
    return (numerator / len(rows)) * 100.0


def coalesce_numeric(value: float | None) -> float:
    return value if value is not None else -1.0


def build_dashboard_context(sections=None) -> dict:
    sections = {"indicators", "movement", "archetypes", "forecast", "quality"} if sections is None else set(sections)
    years, year, previous = dashboard_year_scope() if has_request_context() else ([], None, None)
    organization_key = selected_organization_key()
    latest_snapshots = load_latest_snapshots(year, organization_key) if "indicators" in sections else {}
    latest_measurements = load_latest_measurements(RISK_MEASURE_CODES, year, organization_key) if "indicators" in sections else {}
    participant_ids = set(latest_snapshots) | {key[0] for key in latest_measurements}
    population_profiles = build_population_profiles(latest_snapshots, latest_measurements,
        participant_ids=participant_ids if year is not None else None) if "indicators" in sections else []
    snapshot_query = FactPersonCheckupSnapshot.query.join(DimDate).filter(snapshot_scope(organization_key))
    measurement_query = FactCheckupMeasurement.query.join(DimDate).filter(measurement_scope(organization_key))
    if year is not None:
        snapshot_query = snapshot_query.filter(DimDate.checkup_year == year)
        measurement_query = measurement_query.filter(DimDate.checkup_year == year)
    trajectory_rows = (load_selected_year_movements(previous, year, organization_key=organization_key) if previous is not None
                       else ([] if year is not None else load_trajectory_rows())) if "movement" in sections else []
    totals = dict(persons=len(population_profiles), snapshots=snapshot_query.count() if "indicators" in sections else 0,
        measurements=measurement_query.count() if "indicators" in sections else 0,
        trajectories=len(trajectory_rows) if "movement" in sections else None)

    key_risk_signals = [
        {
            "label": "Abnormal Glucose",
            "percentage": percentage_for_status(population_profiles, "glucose_status", "abnormal"),
            "numerator": count_for_status(population_profiles, "glucose_status", "abnormal"),
        },
        {
            "label": "Abnormal BMI",
            "percentage": percentage_for_status(population_profiles, "bmi_status", "abnormal"),
            "numerator": count_for_status(population_profiles, "bmi_status", "abnormal"),
        },
        {
            "label": "Abnormal LDL",
            "percentage": percentage_for_status(population_profiles, "ldl_status", "abnormal"),
            "numerator": count_for_status(population_profiles, "ldl_status", "abnormal"),
        },
        {
            "label": "Abnormal Triglyceride",
            "percentage": percentage_for_status(population_profiles, "tg_status", "abnormal"),
            "numerator": count_for_status(population_profiles, "tg_status", "abnormal"),
        },
        {
            "label": "Multiple Abnormal Markers",
            "percentage": percentage_with_minimum_abnormal_markers(population_profiles, 2),
            "numerator": len([profile for profile in population_profiles if profile["abnormal_marker_count"] >= 2]),
        },
    ]

    ncd_risk_burden = summarize_ncd_risk_burden(population_profiles)
    high_risk_persons = sorted(
        population_profiles,
        key=lambda profile: (
            -profile["abnormal_marker_count"],
            -coalesce_numeric(profile["bmi"]),
            profile["person"].cms_code.lower(),
        ),
    )[:20]
    has_trajectory_data = bool(trajectory_rows)

    movement_summary = summarize_population_movement(trajectory_rows) if has_trajectory_data else []
    movement_interpretations = interpret_movement_patterns(movement_summary) if has_trajectory_data else []
    department_movement_summary = summarize_department_movement(trajectory_rows) if has_trajectory_data else []
    measure_movement_summary = summarize_measure_movement(trajectory_rows) if has_trajectory_data else []
    priority_intervention_list = rank_priority_departments(department_movement_summary) if has_trajectory_data else []
    archetype_summary = build_archetype_qa_summary(year=year, participant_ids=participant_ids, organization_key=organization_key) if "archetypes" in sections else {"available": False}
    forecast_summary = build_forecast_qa_summary(year=year, organization_key=organization_key) if "forecast" in sections else {"available": False}
    data_quality_summary = build_data_quality_qa_summary(organization_key=organization_key) if "quality" in sections else {"available": False}

    return {
        "organization_key": organization_key,
        "available_years": years,
        "selected_year": year,
        "comparison_year": previous,
        "totals": totals,
        "key_risk_signals": key_risk_signals,
        "ncd_risk_burden": ncd_risk_burden,
        "high_risk_persons": high_risk_persons,
        "has_trajectory_data": has_trajectory_data,
        "movement_summary": movement_summary,
        "movement_interpretations": movement_interpretations,
        "department_movement_summary": department_movement_summary,
        "measure_movement_summary": measure_movement_summary,
        "priority_intervention_list": priority_intervention_list,
        "archetype_summary": archetype_summary,
        "forecast_summary": forecast_summary,
        "data_quality_summary": data_quality_summary,
    }


def build_executive_brief_summary(yoy_brief: dict) -> dict:
    if not yoy_brief.get("available"):
        return {
            "available": False,
            "overall_assessment": "Year-over-year population movement cannot be assessed yet.",
            "main_findings": [],
            "positive_signals": [],
            "priority_areas": [],
            "recommended_next_exploration": [],
        }

    matched_rows = yoy_brief["matched_cohort_comparison"]
    trajectory = yoy_brief["trajectory_movement"]
    top_increase = next((row for row in matched_rows if row["delta_percentage_points_matched"] > 0.1), None)
    top_decrease = next((row for row in matched_rows if row["delta_percentage_points_matched"] < -0.1), None)
    worsening_gap = trajectory["worsening_count"] - trajectory["improving_count"]
    total_movement = (
        trajectory["improving_count"] +
        trajectory["stable_count"] +
        trajectory["worsening_count"]
    ) or 1
    persistent_ratio = trajectory["persistent_abnormal_count"] / total_movement

    if worsening_gap > 150 or (top_increase and top_increase["delta_percentage_points_matched"] >= 3 and persistent_ratio >= 0.07):
        overall_assessment = "Population health deteriorated significantly."
    elif worsening_gap > 0 or (top_increase and top_increase["delta_percentage_points_matched"] >= 1):
        overall_assessment = "Population health deteriorated slightly."
    elif trajectory["improving_count"] > trajectory["worsening_count"] and top_decrease and abs(top_decrease["delta_percentage_points_matched"]) >= 1:
        overall_assessment = "Population health improved."
    else:
        overall_assessment = "Population health remained stable."

    main_findings: list[str] = []
    if top_increase:
        main_findings.append(
            f"{top_increase['measure']} increased by {top_increase['delta_percentage_points_matched']:.2f} percentage points in the matched population."
        )
    if top_decrease:
        main_findings.append(
            f"{top_decrease['measure']} decreased by {abs(top_decrease['delta_percentage_points_matched']):.2f} percentage points in the matched population."
        )
    if trajectory["persistent_abnormal_count"] > 0:
        main_findings.append(
            f"{trajectory['persistent_abnormal_count']} matched trajectories remained abnormal across both years."
        )

    priority_areas = list(yoy_brief["concern_signals"][:3])
    if yoy_brief["department_attention"]:
        top_department = yoy_brief["department_attention"][0]
        priority_areas.append(
            f"{top_department['department']} requires attention for worsening and higher-risk movement."
        )

    return {
        "available": True,
        "overall_assessment": overall_assessment,
        "main_findings": main_findings[:3],
        "positive_signals": yoy_brief["positive_signals"][:3],
        "priority_areas": priority_areas[:4],
        "recommended_next_exploration": yoy_brief["suggested_explorations"][:4],
    }


def build_dashboard_llm_payload(dashboard_context: dict) -> dict:
    payload = {
        "organization_id": dashboard_context.get("organization_key"),
        "reporting_year": dashboard_context.get("selected_year"),
        "comparison_year": dashboard_context.get("comparison_year"),
        "totals": dashboard_context["totals"],
        "key_risk_signals": [
            {
                "label": item["label"],
                "percentage": round(item["percentage"], 2),
                "count": item["numerator"],
            }
            for item in dashboard_context["key_risk_signals"]
        ],
        "ncd_risk_burden": [
            {
                "group": row["group"],
                "count": row["count"],
                "percentage": round(row["percentage"], 2),
            }
            for row in dashboard_context["ncd_risk_burden"]
        ],
    }

    if dashboard_context["has_trajectory_data"]:
        payload["movement_summary"] = [
            {
                "transition": row["transition"],
                "count": row["count"],
                "percentage": round(row["percentage"], 2),
            }
            for row in dashboard_context["movement_summary"][:9]
        ]
        payload["movement_interpretations"] = dashboard_context["movement_interpretations"]
        payload["priority_intervention_departments"] = [
            {
                "department": row["department"],
                "worsening_pct": round(row["worsening_pct"], 2),
                "higher_risk_pct": round(row["higher_risk_pct"], 2),
                "persistent_abnormal_pct": round(row["remaining_abnormal_pct"], 2),
            }
            for row in dashboard_context["priority_intervention_list"][:5]
        ]
    else:
        payload["movement_summary"] = []
        payload["movement_interpretations"] = ["No trajectory records are available yet."]
        payload["priority_intervention_departments"] = []

    return payload


def build_dashboard_qa_payload(dashboard_context: dict) -> dict:
    return {
        "population_risk_summary": build_dashboard_llm_payload(dashboard_context),
        "department_risk_summary": build_department_risk_summary(year=dashboard_context.get("selected_year"), organization_key=dashboard_context.get("organization_key")),
        "trajectory_movement_summary": build_trajectory_qa_summary(dashboard_context),
        "archetype_distribution": dashboard_context["archetype_summary"],
        "forecast_summary": dashboard_context["forecast_summary"],
        "data_quality_warnings": dashboard_context["data_quality_summary"],
    }


def build_rule_based_exploration_response(intent: str, question: str, yoy_brief: dict) -> dict | None:
    if not yoy_brief.get("available"):
        return {
            "answer": yoy_brief["reason"],
            "chart_spec": None,
            "table_data": None,
            "evidence": [],
            "suggested_next_questions": [],
        }

    handlers = {
        "marker_trends": build_marker_trends_exploration,
        "department_deterioration": build_department_deterioration_exploration,
        "persistent_abnormal": build_persistent_abnormal_exploration,
        "data_quality": build_data_quality_exploration,
    }
    handler = handlers.get(intent)
    if handler is None:
        return None
    return handler(question, yoy_brief)


def build_marker_trends_exploration(question: str, yoy_brief: dict) -> dict:
    glucose_cross = next((row for row in yoy_brief["cross_sectional_comparison"] if row["measure"] == "Gluc"), None)
    glucose_matched = next((row for row in yoy_brief["matched_cohort_comparison"] if row["measure"] == "Gluc"), None)
    if glucose_cross is None or glucose_matched is None:
        answer = "The dashboard does not contain enough information to assess year-over-year glucose deterioration."
        table_data = None
        evidence = []
    else:
        if glucose_matched["delta_percentage_points_matched"] > 0:
            direction_text = "increased"
        elif glucose_matched["delta_percentage_points_matched"] < 0:
            direction_text = "decreased"
        else:
            direction_text = "remained stable"
        answer = (
            f"In the matched glucose cohort, abnormal percentage {direction_text} from "
            f"{glucose_matched['abnormal_percent_previous_matched']:.2f}% in {yoy_brief['previous_year']} to "
            f"{glucose_matched['abnormal_percent_latest_matched']:.2f}% in {yoy_brief['latest_year']}, a change of "
            f"{glucose_matched['delta_percentage_points_matched']:+.2f} percentage points. "
            "The cross-sectional comparison is shown separately and should not be interpreted as matched-person movement."
        )
        table_data = {
            "columns": [
                "Comparison",
                "Measure",
                "Previous Abnormal %",
                "Latest Abnormal %",
                "Delta (percentage points)",
                "Denominator",
            ],
            "rows": [
                [
                    "Cross-sectional",
                    "Gluc",
                    glucose_cross["abnormal_percent_previous"],
                    glucose_cross["abnormal_percent_latest"],
                    glucose_cross["delta_percentage_points"],
                    f"{glucose_cross['denominator_previous']} vs {glucose_cross['denominator_latest']}",
                ],
                [
                    "Matched cohort",
                    "Gluc",
                    glucose_matched["abnormal_percent_previous_matched"],
                    glucose_matched["abnormal_percent_latest_matched"],
                    glucose_matched["delta_percentage_points_matched"],
                    glucose_matched["denominator_matched"],
                ],
            ],
        }
        evidence = [
            f"Cross-sectional glucose abnormal percentage: {glucose_cross['abnormal_percent_previous']:.2f}% to {glucose_cross['abnormal_percent_latest']:.2f}%.",
            f"Matched-cohort glucose abnormal percentage: {glucose_matched['abnormal_percent_previous_matched']:.2f}% to {glucose_matched['abnormal_percent_latest_matched']:.2f}%.",
        ]

    return {
        "answer": answer,
        "chart_spec": None,
        "table_data": table_data,
        "evidence": evidence,
        "suggested_next_questions": [
            "How does glucose compare with BMI deterioration?",
            "Which other markers worsened in the same period?",
        ],
    }


def build_department_deterioration_exploration(question: str, yoy_brief: dict) -> dict:
    departments = yoy_brief["department_attention"]
    if not departments:
        answer = "Department-level year-over-year deterioration cannot be summarized because department data is not populated in the current comparison set."
        table_data = None
        evidence = []
    else:
        top_department = departments[0]
        answer = (
            f"The highest-priority department is {top_department['department']}, with "
            f"{top_department['worsening_percent']:.2f}% worsening trajectories, "
            f"{top_department['higher_risk_transition_percent']:.2f}% higher-risk transitions, and "
            f"{top_department['persistent_abnormal_percent']:.2f}% persistent abnormal status. "
            "This highlights where management attention may be most urgent."
        )
        table_data = {
            "columns": ["Department", "Worsening %", "Higher-Risk Transition %", "Persistent Abnormal %"],
            "rows": [
                [
                    row["department"],
                    row["worsening_percent"],
                    row["higher_risk_transition_percent"],
                    row["persistent_abnormal_percent"],
                ]
                for row in departments[:5]
            ],
        }
        evidence = [
            f"{row['department']}: {row['worsening_percent']:.2f}% worsening trajectories."
            for row in departments[:3]
        ]

    return {
        "answer": answer,
        "chart_spec": None,
        "table_data": table_data,
        "evidence": evidence,
        "suggested_next_questions": [
            "Which markers are driving the worst department pattern?",
            "How large is the year-over-year matched population for these departments?",
        ],
    }


def build_persistent_abnormal_exploration(question: str, yoy_brief: dict) -> dict:
    persistent_count = yoy_brief["trajectory_movement"]["persistent_abnormal_count"]
    ldl_cross = next((row for row in yoy_brief["cross_sectional_comparison"] if row["measure"] == "LDL"), None)
    ldl_matched = next((row for row in yoy_brief["matched_cohort_comparison"] if row["measure"] == "LDL"), None)

    if ldl_cross is None or ldl_matched is None:
        answer = "The dashboard does not contain enough information to review persistent abnormal LDL patterns."
        table_data = None
        evidence = []
    else:
        answer = (
            f"Persistent abnormal status appears in {persistent_count} year-pair trajectory records overall. "
            f"For LDL, the matched cohort abnormal percentage moved from {ldl_matched['abnormal_percent_previous_matched']:.2f}% "
            f"to {ldl_matched['abnormal_percent_latest_matched']:.2f}% year over year. "
            "This matched-cohort percentage should be interpreted separately from trajectory persistence counts."
        )
        table_data = {
            "columns": [
                "Comparison",
                "Measure",
                "Previous Abnormal %",
                "Latest Abnormal %",
                "Delta (percentage points)",
                "Persistent Abnormal Count",
            ],
            "rows": [
                [
                    "Cross-sectional",
                    "LDL",
                    ldl_cross["abnormal_percent_previous"],
                    ldl_cross["abnormal_percent_latest"],
                    ldl_cross["delta_percentage_points"],
                    persistent_count,
                ],
                [
                    "Matched cohort",
                    "LDL",
                    ldl_matched["abnormal_percent_previous_matched"],
                    ldl_matched["abnormal_percent_latest_matched"],
                    ldl_matched["delta_percentage_points_matched"],
                    persistent_count,
                ],
            ],
        }
        evidence = [
            f"Persistent abnormal trajectory count: {persistent_count}.",
            f"Matched-cohort LDL abnormal percentage changed by {ldl_matched['delta_percentage_points_matched']:+.2f} percentage points.",
        ]

    return {
        "answer": answer,
        "chart_spec": None,
        "table_data": table_data,
        "evidence": evidence,
        "suggested_next_questions": [
            "Which departments show the highest persistent abnormal burden?",
            "How does persistent abnormal LDL compare with glucose persistence?",
        ],
    }


def build_data_quality_exploration(question: str, yoy_brief: dict) -> dict:
    caveats = yoy_brief.get("data_caveats", [])
    if not caveats:
        answer = "No material data quality caveats were surfaced in the current year-over-year briefing."
        evidence = []
    else:
        answer = (
            "The year-over-year briefing is affected by data quality caveats that may limit comparability or readiness for downstream analysis. "
            "Review the listed issues before drawing strong conclusions from smaller differences."
        )
        evidence = caveats[:5]

    return {
        "answer": answer,
        "chart_spec": None,
        "table_data": {
            "columns": ["Data Quality Caveat"],
            "rows": [[item] for item in caveats],
        } if caveats else None,
        "evidence": evidence,
        "suggested_next_questions": [
            "Which measures have limited trajectory readiness?",
            "How much matched-population coverage is available year over year?",
        ],
    }


def build_department_risk_summary(year=None, organization_key=None) -> list[dict]:
    latest_snapshots = load_latest_snapshots(year, organization_key)
    latest_measurements = load_latest_measurements(RISK_MEASURE_CODES, year, organization_key)
    profiles = build_population_profiles(latest_snapshots, latest_measurements, participant_ids=set(latest_snapshots) | {key[0] for key in latest_measurements} if year is not None else None)

    grouped: dict[str, list[dict]] = defaultdict(list)
    labels = visit_organization_labels(year, organization_key) if organization_key is not None else {}
    for profile in profiles:
        department = (labels.get(profile["person"].person_key, "") if organization_key is not None else profile["person"].department or "").strip()
        if department:
            grouped[department].append(profile)

    summary: list[dict] = []
    for department, members in grouped.items():
        known_bmi = [profile["bmi"] for profile in members if profile["bmi"] is not None]
        total = len(members) or 1
        summary.append(
            {
                "department": department,
                "person_count": len(members),
                "average_bmi": round(sum(known_bmi) / len(known_bmi), 2) if known_bmi else None,
                "abnormal_glucose_pct": round(
                    (len([profile for profile in members if profile["glucose_status"] == "abnormal"]) / total) * 100.0,
                    2,
                ),
                "abnormal_ldl_pct": round(
                    (len([profile for profile in members if profile["ldl_status"] == "abnormal"]) / total) * 100.0,
                    2,
                ),
                "abnormal_tg_pct": round(
                    (len([profile for profile in members if profile["tg_status"] == "abnormal"]) / total) * 100.0,
                    2,
                ),
                "three_plus_abnormal_pct": round(
                    (len([profile for profile in members if profile["abnormal_marker_count"] >= 3]) / total) * 100.0,
                    2,
                ),
            }
        )

    return sorted(summary, key=lambda row: (-row["three_plus_abnormal_pct"], row["department"].lower()))[:10]


def build_trajectory_qa_summary(dashboard_context: dict) -> dict:
    if not dashboard_context["has_trajectory_data"]:
        return {
            "available": False,
            "message": "No trajectory records are available yet.",
        }

    return {
        "available": True,
        "population_movement": [
            {
                "transition": row["transition"],
                "count": row["count"],
                "percentage": round(row["percentage"], 2),
            }
            for row in dashboard_context["movement_summary"]
        ],
        "movement_interpretations": dashboard_context["movement_interpretations"],
        "department_movement_summary": [
            {
                "department": row["department"],
                "person_count": row["person_count"],
                "improving_pct": round(row["improving_pct"], 2),
                "stable_pct": round(row["stable_pct"], 2),
                "worsening_pct": round(row["worsening_pct"], 2),
                "higher_risk_pct": round(row["higher_risk_pct"], 2),
                "remaining_abnormal_pct": round(row["remaining_abnormal_pct"], 2),
            }
            for row in dashboard_context["department_movement_summary"][:10]
        ],
    }


def build_archetype_qa_summary(year=None, participant_ids=None, organization_key=None) -> dict:
    if year is not None:
        from analytics.trajectory_archetypes import classify_archetype
        groups = defaultdict(list)
        query = FactHealthTrajectory.query.join(DimDate, FactHealthTrajectory.to_date_key == DimDate.date_key).join(
            DimMeasure, FactHealthTrajectory.measure_key == DimMeasure.measure_key
        ).filter(
            DimMeasure.measure_code.not_in(DASHBOARD_HIDDEN_MEASURES),
            DimDate.checkup_year <= year,
            trajectory_scope(organization_key),
            FactHealthTrajectory.person_key.in_(participant_ids or set()),
        ).order_by(DimDate.checkup_date, FactHealthTrajectory.trajectory_key)
        for row in query:
            groups[(row.person_key, row.measure_key)].append(row)
        if not groups:
            return {"available": False, "message": f"No longitudinal observations are available through {year}."}
        distribution, progressive, chronic = Counter(), Counter(), Counter()
        measure_archetypes = defaultdict(Counter)
        names = dict(db.session.query(DimMeasure.measure_key, DimMeasure.measure_name).all())
        codes = dict(db.session.query(DimMeasure.measure_key, DimMeasure.measure_code).all())
        for (_, measure_key), rows in groups.items():
            name = classify_archetype(rows)[0]
            distribution[name] += 1
            measure_archetypes[codes[measure_key]][name] += 1
            if name == "Progressive Deterioration":
                progressive[names[measure_key]] += 1
            if name == "Chronic High Risk":
                chronic[names[measure_key]] += 1
        return dict(available=True,
            distribution=[dict(archetype=name, count=count) for name, count in distribution.most_common()],
            measure_archetypes={code: dict(counts) for code, counts in measure_archetypes.items()},
            progressive_deterioration_measures=[dict(measure=name, count=count) for name, count in progressive.most_common(5)],
            chronic_high_risk_measures=[dict(measure=name, count=count) for name, count in chronic.most_common(5)])
    archetypes = FactHealthArchetype.query.join(
        DimMeasure, FactHealthArchetype.measure_key == DimMeasure.measure_key
    ).filter(DimMeasure.measure_code.not_in(DASHBOARD_HIDDEN_MEASURES))

    distribution_rows = (
        archetypes.with_entities(FactHealthArchetype.archetype_name, func.count(FactHealthArchetype.archetype_key))
        .group_by(FactHealthArchetype.archetype_name)
        .order_by(func.count(FactHealthArchetype.archetype_key).desc())
        .all()
    )
    if not distribution_rows:
        return {"available": False, "message": "No archetype records are available yet."}
    progressive_rows = (
        archetypes.with_entities(DimMeasure.measure_name, func.count(FactHealthArchetype.archetype_key))
        .filter(FactHealthArchetype.archetype_name == "Progressive Deterioration")
        .group_by(DimMeasure.measure_name)
        .order_by(func.count(FactHealthArchetype.archetype_key).desc())
        .all()
    )
    chronic_rows = (
        archetypes.with_entities(DimMeasure.measure_name, func.count(FactHealthArchetype.archetype_key))
        .filter(FactHealthArchetype.archetype_name == "Chronic High Risk")
        .group_by(DimMeasure.measure_name)
        .order_by(func.count(FactHealthArchetype.archetype_key).desc())
        .all()
    )

    return {
        "available": True,
        "distribution": [{"archetype": name, "count": count} for name, count in distribution_rows],
        "progressive_deterioration_measures": [{"measure": name, "count": count} for name, count in progressive_rows[:5]],
        "chronic_high_risk_measures": [{"measure": name, "count": count} for name, count in chronic_rows[:5]],
    }


def build_forecast_qa_summary(year=None, organization_key=None) -> dict:
    if organization_key is not None:
        return {"available": False, "message": "Organization-specific forecasts have not been computed."}
    forecast_rows = (
        FactPopulationForecast.query.join(DimMeasure, FactPopulationForecast.measure_key == DimMeasure.measure_key)
        .filter(DimMeasure.measure_code.not_in(DASHBOARD_HIDDEN_MEASURES))
        .filter(FactPopulationForecast.base_date_key.in_(db.session.query(DimDate.date_key).filter(DimDate.checkup_year == year)) if year is not None else True)
        .order_by(DimMeasure.measure_name.asc(), FactPopulationForecast.base_date_key.desc())
        .all()
    )
    if not forecast_rows:
        return {"available": False, "message": f"No forecast is stored for reporting year {year}." if year is not None else "No forecast records are available yet."}

    latest_by_measure: dict[int, FactPopulationForecast] = {}
    for row in forecast_rows:
        latest_by_measure.setdefault(row.measure_key, row)

    summary: list[dict] = []
    for row in latest_by_measure.values():
        summary.append(
            {
                "measure": row.measure.measure_name,
                "current_normal_count": row.current_normal_count,
                "current_borderline_count": row.current_borderline_count,
                "current_abnormal_count": row.current_abnormal_count,
                "forecast_normal_count": round(row.forecast_normal_count, 2),
                "forecast_borderline_count": round(row.forecast_borderline_count, 2),
                "forecast_abnormal_count": round(row.forecast_abnormal_count, 2),
                "abnormal_delta": round(row.forecast_abnormal_count - row.current_abnormal_count, 2),
                "interpretation": row.interpretation,
            }
        )

    return {
        "available": True,
        "measures": sorted(summary, key=lambda row: row["measure"].lower()),
    }


def build_data_quality_qa_summary(organization_key=None) -> dict:
    if organization_key is not None:
        return {"available": False, "message": "Organization-specific data quality checks have not been computed."}
    quality_rows = FactDataQuality.query.order_by(FactDataQuality.warning_level.desc()).all()
    if not quality_rows:
        return {"available": False, "message": "No data quality checks are available yet."}

    warning_rows = [row for row in quality_rows if row.warning_level in {"caution", "high_risk"}]
    return {
        "available": True,
        "summary": {
            "total_checks": len(quality_rows),
            "warning_checks": len(warning_rows),
            "high_risk_checks": len([row for row in quality_rows if row.warning_level == "high_risk"]),
        },
        "warnings": [
            {
                "check_type": row.check_type,
                "target_table": row.target_table,
                "target_field": row.target_field,
                "measure": row.measure.measure_name if row.measure else None,
                "missing_percent": round(row.missing_percent or 0.0, 2),
                "invalid_percent": round(row.invalid_percent or 0.0, 2),
                "warning_level": row.warning_level,
                "interpretation": row.interpretation,
            }
            for row in warning_rows[:10]
        ],
    }


def is_sql_style_question(question: str) -> bool:
    normalized = question.strip().lower()
    sql_patterns = [
        r"\bselect\b",
        r"\binsert\b",
        r"\bupdate\b",
        r"\bdelete\b",
        r"\bdrop\b",
        r"\balter\b",
        r"\bjoin\b",
        r"\bfrom\b.+\bwhere\b",
        r"\bwrite sql\b",
        r"\bsql query\b",
        r"\bdatabase query\b",
    ]
    return any(re.search(pattern, normalized) for pattern in sql_patterns)
