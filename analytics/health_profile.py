"""Aggregate-only health profile cards and Vega-Lite specifications."""
import math
from collections import Counter
from statistics import median, quantiles

from analytics.organization_scope import measurement_scope
from analytics.risk_rules import (
    BMI_ABNORMAL_CATEGORIES, BMI_CATEGORIES, HIGHER_IS_BETTER, THRESHOLD_RULES,
    classify_bmi_category, classify_status,
)
from analytics.yoy_brief import load_snapshot_population, load_year_measure_maps
from app import db
from app.health_dynamics.localization import localized_metric_label
from app.models import DimDate, DimMeasure, FactCheckupMeasurement

TG_HDL_RATIO = "TG_HDL_RATIO"
TG_HDL_RESEARCH_CUTOFF = 3
STATUS_PROFILE_INDICATORS = ("BMI", "Gluc", "LDL", "TG", "HDL", "AST", "ALT")
PROFILE_INDICATORS = (*STATUS_PROFILE_INDICATORS, TG_HDL_RATIO)


def load_tg_hdl_ratios(year, participants, organization_key=None):
    """Use each participant's latest visit with two valid lipid results."""
    rows = (
        db.session.query(
            FactCheckupMeasurement.person_key, DimDate.date_key,
            DimMeasure.measure_code, DimMeasure.unit, FactCheckupMeasurement.value_numeric,
        )
        .join(DimMeasure, FactCheckupMeasurement.measure_key == DimMeasure.measure_key)
        .join(DimDate, FactCheckupMeasurement.date_key == DimDate.date_key)
        .filter(DimDate.checkup_year == year, DimMeasure.measure_code.in_(("TG", "HDL")),
                measurement_scope(organization_key))
        .order_by(DimDate.checkup_date.desc(), DimDate.date_key.desc(), FactCheckupMeasurement.fact_key.desc())
    )
    visits = {}
    for person_key, date_key, code, unit, value in rows:
        if person_key in participants:
            visits.setdefault((person_key, date_key), {}).setdefault(code, ((unit or "").strip().lower(), value))

    ratios = {}
    for (person_key, _), labs in visits.items():
        if person_key in ratios or labs.keys() != {"TG", "HDL"}:
            continue
        tg_unit, tg = labs["TG"]
        hdl_unit, hdl = labs["HDL"]
        # Legacy imports lack unit metadata for both measures and use the
        # platform's mg/dL lipid scale. Skip mixed or unsupported unit metadata.
        if (tg_unit, hdl_unit) not in {("", ""), ("mg/dl", "mg/dl")}:
            continue
        if any(value is None or not math.isfinite(value) or value <= 0 for value in (tg, hdl)):
            continue
        ratio = tg / hdl
        if math.isfinite(ratio):
            ratios[person_key] = ratio
    return ratios


def reference_criteria(indicator, locale):
    if indicator == "BMI":
        return [dict(label=thai if locale == "th" else english, range=interval)
                for _, english, thai, interval in BMI_CATEGORIES]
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
    result = dict(year=year, indicator=indicator,
        indicator_label=localized_metric_label(indicator, locale=locale),
        indicators=[dict(code=code, label=localized_metric_label(code, locale=locale)) for code in PROFILE_INDICATORS],
        empty=not participants, suppressed=False, rows=[], spec=None)
    if indicator == TG_HDL_RATIO:
        ratios = load_tg_hdl_ratios(year, participants, organization_key) if measure_values is None else measure_values
        values = [ratios[key] for key in participants if key in ratios]
        total, known = len(participants), len(values)
        result.update(is_ratio=True, research_cutoff=TG_HDL_RESEARCH_CUTOFF,
                      suppressed=any(0 < count < minimum_cell_size for count in (total, known, total - known)))
        if not result["suppressed"]:
            result.update(total=total, known=known)
            if known:
                lower, _, upper = quantiles(values, n=4, method="inclusive") if known > 1 else (values[0],) * 3
                result.update(median=median(values), lower_quartile=lower, upper_quartile=upper)
                counts = Counter(min(int(value), 6) for value in values)
                if all(count >= minimum_cell_size for count in counts.values()):
                    bands = [f"{start}–<{start + 1}" for start in range(6)] + ["6+"]
                    rows = [dict(band=band, count=counts[index], share=counts[index] / known,
                                 at_or_above_cutoff=index >= TG_HDL_RESEARCH_CUTOFF)
                            for index, band in enumerate(bands)]
                    result["spec"] = {
                        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                        "data": {"values": rows},
                        "width": "container",
                        "height": 180,
                        "mark": {"type": "bar", "cornerRadiusEnd": 4},
                        "encoding": {
                            "x": {"field": "band", "type": "ordinal", "sort": bands, "title": "TG/HDL-C"},
                            "y": {"field": "share", "type": "quantitative", "axis": {"format": ".0%"},
                                  "title": "สัดส่วนผู้มีผลตรวจครบคู่" if thai else "Share of valid pairs"},
                            "color": {
                                "condition": {"test": "datum.at_or_above_cutoff", "value": "#a05a18"},
                                "value": "#0f766e",
                            },
                            "tooltip": [
                                {"field": "band", "title": "TG/HDL-C"},
                                {"field": "count", "type": "quantitative", "title": "จำนวนคน" if thai else "Participants"},
                                {"field": "share", "type": "quantitative", "format": ".1%", "title": "%"},
                            ],
                        },
                    }
        return result

    values = load_year_measure_maps(year, organization_key=organization_key)[indicator] if measure_values is None else measure_values
    if indicator == "BMI":
        categories = [(key, label_th if thai else label_en) for key, label_en, label_th, _ in BMI_CATEGORIES]
        abnormal_categories = BMI_ABNORMAL_CATEGORIES
        colors = ["#596e91", "#0f766e", "#b7791f", "#c2414b", "#922743", "#94a3b8"]
    else:
        status_labels = ("ปกติ", "เฝ้าระวัง", "ผิดปกติ") if thai else ("Normal", "Borderline", "Abnormal")
        categories = list(zip(("normal", "borderline", "abnormal"), status_labels))
        abnormal_categories = {"abnormal"}
        colors = ["#0f766e", "#b7791f", "#c2414b", "#94a3b8"]
    categories.append(("missing", "ไม่มีผลที่ใช้ได้" if thai else "No valid result"))
    counts = Counter(dict.fromkeys((key for key, _ in categories), 0))
    for person_key in participants:
        value = values.get(person_key)
        status = "unknown"
        if value is not None and math.isfinite(value):
            status = classify_bmi_category(value) if indicator == "BMI" else classify_status(indicator, value)
        counts[status if status in counts else "missing"] += 1
    total = len(participants)
    known = total - counts["missing"]
    suppressed = any(0 < count < minimum_cell_size for count in [total, known, *counts.values()])
    result.update(reference_criteria=reference_criteria(indicator, locale), suppressed=suppressed)
    if not total or suppressed:
        return result
    labels = [label for _, label in categories]
    rows = [dict(status=label, count=counts[key], share=counts[key] / total, order=index)
            for index, (key, label) in enumerate(categories)]
    abnormal = sum(counts[key] for key in abnormal_categories)
    abnormal_percent = abnormal / known * 100 if known else None
    result.update(total=total, known=known, missing=counts["missing"], abnormal=abnormal,
        abnormal_percent=abnormal_percent, rows=rows)
    result["spec"] = {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "description": "Health status distribution among screened participants in the selected reporting year.",
        "data": {"values": rows}, "width": "container", "height": 42 * len(rows),
        "mark": {"type": "bar", "cornerRadiusEnd": 5, "height": 24},
        "encoding": {
            "y": {"field": "status", "type": "nominal", "sort": labels, "title": None,
                  "axis": {"labelLimit": 180, "labelFontSize": 13}},
            "x": {"field": "share", "type": "quantitative", "scale": {"domain": [0, 1]},
                  "title": "สัดส่วนของผู้เข้ารับการตรวจทั้งหมด" if thai else "Share of all screened participants",
                  "axis": {"format": ".0%", "tickCount": 5}},
            "color": {"field": "status", "type": "nominal", "legend": None,
                      "scale": {"domain": labels, "range": colors}},
            "tooltip": [{"field": "status", "title": "สถานะ" if thai else "Status"},
                        {"field": "count", "type": "quantitative", "title": "จำนวนคน" if thai else "Participants"},
                        {"field": "share", "type": "quantitative", "format": ".1%", "title": "%"}],
        },
        "config": {"view": {"stroke": None}, "font": "sans-serif", "background": "transparent"},
    }
    return result
