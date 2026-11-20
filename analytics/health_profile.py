"""Aggregate-only health profile cards and Vega-Lite specifications."""
import math
from collections import Counter

from analytics.risk_rules import HIGHER_IS_BETTER, THRESHOLD_RULES, classify_status
from analytics.yoy_brief import load_snapshot_population, load_year_measure_maps
from app.health_dynamics.localization import localized_metric_label

PROFILE_INDICATORS = ("BMI", "Gluc", "LDL", "TG", "HDL")


def reference_criteria(indicator, locale):
    rules = THRESHOLD_RULES[indicator]
    labels = ("ปกติ", "เฝ้าระวัง", "ผิดปกติ") if locale == "th" else ("Normal", "Borderline", "Abnormal")
    if indicator in HIGHER_IS_BETTER:
        low, high = rules["borderline_min"], rules["normal_min"]
        ranges = (f"≥ {high:g}", f"{low:g} ≤ x < {high:g}", f"< {low:g}")
    else:
        low, high = rules["normal_max"], rules["borderline_max"]
        ranges = (f"≤ {low:g}", f"{low:g} < x ≤ {high:g}", f"> {high:g}")
    return [dict(label=label, range=interval) for label, interval in zip(labels, ranges)]


def build_health_profile(*, year, indicator="BMI", locale="en", minimum_cell_size=5,
                         participant_ids=None, measure_values=None, organization_key=None):
    if indicator not in PROFILE_INDICATORS:
        raise ValueError("Unsupported health profile indicator")
    thai = locale == "th"
    participants = load_snapshot_population(year, organization_key=organization_key) if participant_ids is None else participant_ids
    values = load_year_measure_maps(year, organization_key=organization_key)[indicator] if measure_values is None else measure_values
    counts = Counter(normal=0, borderline=0, abnormal=0, missing=0)
    for person_key in participants:
        value = values.get(person_key)
        status = classify_status(indicator, value) if value is not None and math.isfinite(value) else "unknown"
        counts[status if status in ("normal", "borderline", "abnormal") else "missing"] += 1
    total = len(participants)
    known = total - counts["missing"]
    suppressed = any(0 < count < minimum_cell_size for count in [total, known, *counts.values()])
    result = dict(year=year, indicator=indicator,
        reference_criteria=reference_criteria(indicator, locale),
        indicator_label=localized_metric_label(indicator, locale=locale),
        indicators=[dict(code=code, label=localized_metric_label(code, locale=locale)) for code in PROFILE_INDICATORS],
        empty=total == 0, suppressed=suppressed, rows=[], spec=None)
    if not total or suppressed:
        return result
    labels = ("ปกติ", "เฝ้าระวัง", "ผิดปกติ", "ไม่มีผลที่ใช้ได้") if thai else ("Normal", "Borderline", "Abnormal", "No valid result")
    rows = [dict(status=label, count=counts[key], share=counts[key] / total, order=index)
            for index, (key, label) in enumerate(zip(("normal", "borderline", "abnormal", "missing"), labels))]
    abnormal_percent = counts["abnormal"] / known * 100 if known else None
    result.update(total=total, known=known, missing=counts["missing"], abnormal=counts["abnormal"],
        abnormal_percent=abnormal_percent, rows=rows)
    result["spec"] = {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "description": "Health status distribution among screened participants in the selected reporting year.",
        "data": {"values": rows}, "width": "container", "height": 180,
        "mark": {"type": "bar", "cornerRadiusEnd": 5, "height": 24},
        "encoding": {
            "y": {"field": "status", "type": "nominal", "sort": labels, "title": None,
                  "axis": {"labelLimit": 180, "labelFontSize": 13}},
            "x": {"field": "share", "type": "quantitative", "scale": {"domain": [0, 1]},
                  "title": "สัดส่วนของผู้เข้ารับการตรวจทั้งหมด" if thai else "Share of all screened participants",
                  "axis": {"format": ".0%", "tickCount": 5}},
            "color": {"field": "status", "type": "nominal", "legend": None,
                      "scale": {"domain": labels, "range": ["#0f766e", "#b7791f", "#c2414b", "#94a3b8"]}},
            "tooltip": [{"field": "status", "title": "สถานะ" if thai else "Status"},
                        {"field": "count", "type": "quantitative", "title": "จำนวนคน" if thai else "Participants"},
                        {"field": "share", "type": "quantitative", "format": ".1%", "title": "%"}],
        },
        "config": {"view": {"stroke": None}, "font": "sans-serif", "background": "transparent"},
    }
    return result
