from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy import desc

from app import db
from app.health_dynamics.localization import (
    DEFAULT_LOCALE,
    localized_metric_label,
    localized_text,
    normalize_locale,
)
from app.models import DimDate, DimMeasure, DimPerson, FactCheckupMeasurement, FactPersonCheckupSnapshot
from analytics.risk_rules import classify_status
from analytics.organization_scope import snapshot_scope, measurement_scope

DEFAULT_MIN_CELL_SIZE = 5
PARTICIPATION_MEASURES = ("BMI", "Gluc", "LDL", "TG", "HDL")
STATUS_ORDER = ("normal", "borderline", "abnormal")


def load_participant_ids(year: int, *, department: str | None = None, organization_key=None) -> set[int]:
    query = (
        db.session.query(FactPersonCheckupSnapshot.person_key)
        .join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
        .join(DimPerson, FactPersonCheckupSnapshot.person_key == DimPerson.person_key)
        .filter(DimDate.checkup_year == year, snapshot_scope(organization_key))
    )
    if department:
        query = query.filter(DimPerson.department == department)
    rows = query.distinct().all()
    return {person_key for (person_key,) in rows if person_key is not None}


def classify_participation_sets(previous_ids: set[int], current_ids: set[int]) -> dict[str, set[int]]:
    return {
        "returners": previous_ids & current_ids,
        "new_participants": current_ids - previous_ids,
        "non_returners": previous_ids - current_ids,
    }


def load_latest_measure_values(
    year: int,
    measure_code: str,
    *,
    participant_ids: set[int] | None = None,
    department: str | None = None,
    organization_key: int | None = None,
) -> dict[int, float]:
    if measure_code == "BMI":
        query = (
            db.session.query(
                FactPersonCheckupSnapshot.person_key,
                FactPersonCheckupSnapshot.bmi,
            )
            .join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
            .join(DimPerson, FactPersonCheckupSnapshot.person_key == DimPerson.person_key)
            .filter(
                DimDate.checkup_year == year,
                FactPersonCheckupSnapshot.bmi.isnot(None),
                snapshot_scope(organization_key),
            )
            .order_by(
                FactPersonCheckupSnapshot.person_key.asc(),
                desc(DimDate.checkup_date),
                desc(FactPersonCheckupSnapshot.snapshot_key),
            )
        )
        if department:
            query = query.filter(DimPerson.department == department)
        if participant_ids is not None:
            query = query.filter(FactPersonCheckupSnapshot.person_key.in_(participant_ids))

        rows = query.all()
        latest: dict[int, float] = {}
        for person_key, bmi in rows:
            latest.setdefault(person_key, float(bmi))
        return latest

    query = (
        db.session.query(
            FactCheckupMeasurement.person_key,
            FactCheckupMeasurement.value_numeric,
        )
        .join(DimMeasure, FactCheckupMeasurement.measure_key == DimMeasure.measure_key)
        .join(DimDate, FactCheckupMeasurement.date_key == DimDate.date_key)
        .join(DimPerson, FactCheckupMeasurement.person_key == DimPerson.person_key)
        .filter(
            DimDate.checkup_year == year,
            DimMeasure.measure_code == measure_code,
            FactCheckupMeasurement.value_numeric.isnot(None),
            measurement_scope(organization_key),
        )
        .order_by(
            FactCheckupMeasurement.person_key.asc(),
            desc(DimDate.checkup_date),
            desc(FactCheckupMeasurement.fact_key),
        )
    )
    if department:
        query = query.filter(DimPerson.department == department)
    if participant_ids is not None:
        query = query.filter(FactCheckupMeasurement.person_key.in_(participant_ids))

    rows = query.all()
    latest: dict[int, float] = {}
    for person_key, value_numeric in rows:
        latest.setdefault(person_key, float(value_numeric))
    return latest


def summarize_status_distribution(
    *,
    measure_code: str,
    participant_ids: set[int],
    value_map: dict[int, float],
) -> dict[str, Any]:
    total_cohort_size = len(participant_ids)
    available_result_count = len(value_map)
    missing_result_count = max(total_cohort_size - available_result_count, 0)
    statuses = Counter({status: 0 for status in STATUS_ORDER})

    for value in value_map.values():
        status = classify_status(measure_code, value)
        if status in statuses:
            statuses[status] += 1
        else:
            missing_result_count += 1

    percentages = {
        status: round(((statuses[status] / available_result_count) * 100.0), 2) if available_result_count else 0.0
        for status in STATUS_ORDER
    }
    missing_percent = round((missing_result_count / total_cohort_size) * 100.0, 2) if total_cohort_size else 0.0
    abnormal_percent = percentages["abnormal"]

    return {
        "denominator": total_cohort_size,
        "total_cohort_size": total_cohort_size,
        "available_result_count": available_result_count,
        "missing_result_count": missing_result_count,
        "known_count": available_result_count,
        "status_counts": dict(statuses),
        "status_percentages": percentages,
        "missing_count": missing_result_count,
        "missing_percent": missing_percent,
        "abnormal_percent": abnormal_percent,
    }


def _format_count(value: int, *, denominator: int, minimum_cell_size: int) -> str:
    if denominator == 0:
        return "0"
    if 0 < denominator < minimum_cell_size:
        return "Suppressed"
    return str(value)


def _format_percent(value: float, *, denominator: int, minimum_cell_size: int) -> str:
    if denominator == 0:
        return "0.0%"
    if 0 < denominator < minimum_cell_size:
        return "Suppressed"
    return f"{value:.1f}%"


def _group_display(stats: dict[str, Any], *, minimum_cell_size: int) -> dict[str, Any]:
    total_cohort_size = int(stats["total_cohort_size"])
    available_result_count = int(stats["available_result_count"])
    missing_result_count = int(stats["missing_result_count"])
    suppressed = (0 < total_cohort_size < minimum_cell_size) or (0 < available_result_count < minimum_cell_size)
    if suppressed:
        return {
            "total_cohort_size": "Suppressed",
            "available_result_count": "Suppressed",
            "missing_result_count": "Suppressed",
            "normal_count": "Suppressed",
            "borderline_count": "Suppressed",
            "abnormal_count": "Suppressed",
            "normal_percent": "Suppressed",
            "borderline_percent": "Suppressed",
            "abnormal_percent": "Suppressed",
            "missing_percent": "Suppressed",
        }

    return {
        "total_cohort_size": _format_count(
            total_cohort_size,
            denominator=total_cohort_size,
            minimum_cell_size=minimum_cell_size,
        ),
        "available_result_count": _format_count(
            available_result_count,
            denominator=available_result_count,
            minimum_cell_size=minimum_cell_size,
        ),
        "missing_result_count": _format_count(
            missing_result_count,
            denominator=total_cohort_size,
            minimum_cell_size=minimum_cell_size,
        ),
        "normal_count": _format_count(
            stats["status_counts"]["normal"],
            denominator=available_result_count,
            minimum_cell_size=minimum_cell_size,
        ),
        "borderline_count": _format_count(
            stats["status_counts"]["borderline"],
            denominator=available_result_count,
            minimum_cell_size=minimum_cell_size,
        ),
        "abnormal_count": _format_count(
            stats["status_counts"]["abnormal"],
            denominator=available_result_count,
            minimum_cell_size=minimum_cell_size,
        ),
        "normal_percent": _format_percent(
            stats["status_percentages"]["normal"],
            denominator=available_result_count,
            minimum_cell_size=minimum_cell_size,
        ),
        "borderline_percent": _format_percent(
            stats["status_percentages"]["borderline"],
            denominator=available_result_count,
            minimum_cell_size=minimum_cell_size,
        ),
        "abnormal_percent": _format_percent(
            stats["status_percentages"]["abnormal"],
            denominator=available_result_count,
            minimum_cell_size=minimum_cell_size,
        ),
        "missing_percent": _format_percent(
            stats["missing_percent"],
            denominator=total_cohort_size,
            minimum_cell_size=minimum_cell_size,
        ),
    }


def build_participation_cohort(
    previous_year: int,
    current_year: int,
    *,
    department: str | None = None,
    organization_key: int | None = None,
) -> dict[str, Any]:
    previous_ids = load_participant_ids(previous_year, department=department, organization_key=organization_key)
    current_ids = load_participant_ids(current_year, department=department, organization_key=organization_key)
    sets = classify_participation_sets(previous_ids, current_ids)

    returners = sets["returners"]
    new_participants = sets["new_participants"]
    non_returners = sets["non_returners"]
    previous_total = len(previous_ids)
    current_total = len(current_ids)

    return {
        "available": True,
        "previous_year": previous_year,
        "current_year": current_year,
        "department": department,
        "organization_key": organization_key,
        "previous_ids": previous_ids,
        "current_ids": current_ids,
        "returner_ids": returners,
        "new_participant_ids": new_participants,
        "non_returner_ids": non_returners,
        "previous_total_participants": previous_total,
        "current_total_participants": current_total,
        "returner_count": len(returners),
        "new_participant_count": len(new_participants),
        "non_returner_count": len(non_returners),
        "return_rate": round((len(returners) / previous_total) * 100.0, 2) if previous_total else 0.0,
        "new_participant_proportion": round((len(new_participants) / current_total) * 100.0, 2) if current_total else 0.0,
        "non_returner_proportion": round((len(non_returners) / previous_total) * 100.0, 2) if previous_total else 0.0,
    }


def build_participation_cohort_display(
    cohort: dict[str, Any],
    *,
    minimum_cell_size: int = DEFAULT_MIN_CELL_SIZE,
) -> dict[str, str]:
    return {
        "previous_total_participants": _format_count(
            cohort["previous_total_participants"],
            denominator=cohort["previous_total_participants"],
            minimum_cell_size=minimum_cell_size,
        ),
        "current_total_participants": _format_count(
            cohort["current_total_participants"],
            denominator=cohort["current_total_participants"],
            minimum_cell_size=minimum_cell_size,
        ),
        "returner_count": _format_count(
            cohort["returner_count"],
            denominator=cohort["returner_count"],
            minimum_cell_size=minimum_cell_size,
        ),
        "new_participant_count": _format_count(
            cohort["new_participant_count"],
            denominator=cohort["new_participant_count"],
            minimum_cell_size=minimum_cell_size,
        ),
        "non_returner_count": _format_count(
            cohort["non_returner_count"],
            denominator=cohort["non_returner_count"],
            minimum_cell_size=minimum_cell_size,
        ),
        "return_rate": _format_percent(
            cohort["return_rate"],
            denominator=cohort["previous_total_participants"],
            minimum_cell_size=minimum_cell_size,
        ),
        "new_participant_proportion": _format_percent(
            cohort["new_participant_proportion"],
            denominator=cohort["current_total_participants"],
            minimum_cell_size=minimum_cell_size,
        ),
        "non_returner_proportion": _format_percent(
            cohort["non_returner_proportion"],
            denominator=cohort["previous_total_participants"],
            minimum_cell_size=minimum_cell_size,
        ),
    }


def _build_group_row(
    *,
    label: str,
    cohort_name: str,
    year: int,
    participant_ids: set[int],
    value_map: dict[int, float],
    measure_code: str,
    minimum_cell_size: int,
) -> dict[str, Any]:
    filtered_value_map = {person_key: value for person_key, value in value_map.items() if person_key in participant_ids}
    stats = summarize_status_distribution(
        measure_code=measure_code,
        participant_ids=participant_ids,
        value_map=filtered_value_map,
    )
    total_cohort_size = int(stats["total_cohort_size"])
    available_result_count = int(stats["available_result_count"])
    return {
        "label": label,
        "cohort_name": cohort_name,
        "year": year,
        "raw": stats,
        "display": _group_display(stats, minimum_cell_size=minimum_cell_size),
        "suppressed": (0 < total_cohort_size < minimum_cell_size) or (0 < available_result_count < minimum_cell_size),
    }


def build_participation_measure_comparison(
    *,
    previous_year: int,
    current_year: int,
    cohort: dict[str, Any],
    measure_code: str,
    locale: str | None = None,
    minimum_cell_size: int = DEFAULT_MIN_CELL_SIZE,
) -> dict[str, Any]:
    active_locale = normalize_locale(locale or DEFAULT_LOCALE)
    measure_label = localized_metric_label(measure_code, locale=active_locale)
    previous_ids = cohort["previous_ids"]
    current_ids = cohort["current_ids"]
    returners = cohort["returner_ids"]
    new_participants = cohort["new_participant_ids"]
    non_returners = cohort["non_returner_ids"]

    previous_values = load_latest_measure_values(previous_year, measure_code, participant_ids=previous_ids, department=cohort["department"], organization_key=cohort.get("organization_key"))
    current_values = load_latest_measure_values(current_year, measure_code, participant_ids=current_ids, department=cohort["department"], organization_key=cohort.get("organization_key"))

    rows = [
        _build_group_row(
            label=localized_text("Previous-year overall participants", "ผู้เข้าร่วมทั้งหมดของปีก่อน", locale=active_locale),
            cohort_name=localized_text("Cross-sectional previous-year population", "บุคลากรภาพรวมของปีก่อน", locale=active_locale),
            year=previous_year,
            participant_ids=previous_ids,
            value_map=previous_values,
            measure_code=measure_code,
            minimum_cell_size=minimum_cell_size,
        ),
        _build_group_row(
            label=localized_text("Current-year overall participants", "ผู้เข้าร่วมทั้งหมดของปีปัจจุบัน", locale=active_locale),
            cohort_name=localized_text("Cross-sectional current-year population", "บุคลากรภาพรวมของปีปัจจุบัน", locale=active_locale),
            year=current_year,
            participant_ids=current_ids,
            value_map=current_values,
            measure_code=measure_code,
            minimum_cell_size=minimum_cell_size,
        ),
        _build_group_row(
            label=localized_text("Returners in the previous year", "ผู้กลับมาตรวจในปีก่อน", locale=active_locale),
            cohort_name=localized_text("Paired returner cohort", "กลุ่มผู้กลับมาตรวจที่จับคู่ได้", locale=active_locale),
            year=previous_year,
            participant_ids=returners,
            value_map=previous_values,
            measure_code=measure_code,
            minimum_cell_size=minimum_cell_size,
        ),
        _build_group_row(
            label=localized_text("Same returners in the current year", "ผู้กลับมาตรวจกลุ่มเดิมในปีปัจจุบัน", locale=active_locale),
            cohort_name=localized_text("Paired returner cohort", "กลุ่มผู้กลับมาตรวจที่จับคู่ได้", locale=active_locale),
            year=current_year,
            participant_ids=returners,
            value_map=current_values,
            measure_code=measure_code,
            minimum_cell_size=minimum_cell_size,
        ),
        _build_group_row(
            label=localized_text("Non-returners in the previous year", "ผู้ไม่กลับมาตรวจในปีปัจจุบัน", locale=active_locale),
            cohort_name=localized_text("Previous-year non-returners", "กลุ่มที่ไม่กลับมาตรวจจากปีก่อน", locale=active_locale),
            year=previous_year,
            participant_ids=non_returners,
            value_map=previous_values,
            measure_code=measure_code,
            minimum_cell_size=minimum_cell_size,
        ),
        _build_group_row(
            label=localized_text("New participants in the current year", "ผู้เข้าร่วมใหม่ในปีปัจจุบัน", locale=active_locale),
            cohort_name=localized_text("Current-year new participants", "กลุ่มผู้เข้าร่วมใหม่ในปีปัจจุบัน", locale=active_locale),
            year=current_year,
            participant_ids=new_participants,
            value_map=current_values,
            measure_code=measure_code,
            minimum_cell_size=minimum_cell_size,
        ),
    ]

    previous_overall = rows[0]["raw"]
    current_overall = rows[1]["raw"]
    returner_previous = rows[2]["raw"]
    returner_current = rows[3]["raw"]

    cross_sectional_change = round(current_overall["abnormal_percent"] - previous_overall["abnormal_percent"], 2)
    paired_returner_change = round(returner_current["abnormal_percent"] - returner_previous["abnormal_percent"], 2)
    participant_composition_difference = round(cross_sectional_change - paired_returner_change, 2)

    summary = build_participation_executive_summary(
        measure_label=measure_label,
        previous_year=previous_year,
        current_year=current_year,
        summary_context={
            "previous_overall": previous_overall,
            "current_overall": current_overall,
            "returner_previous": returner_previous,
            "returner_current": returner_current,
            "returner_count": cohort["returner_count"],
            "previous_total": cohort["previous_total_participants"],
            "current_total": cohort["current_total_participants"],
            "cross_sectional_change": cross_sectional_change,
            "paired_returner_change": paired_returner_change,
            "participant_composition_difference": participant_composition_difference,
        },
        locale=active_locale,
        minimum_cell_size=minimum_cell_size,
        missing_rate=max(
            previous_overall["missing_percent"],
            current_overall["missing_percent"],
            returner_previous["missing_percent"],
            returner_current["missing_percent"],
        ),
    )

    cautions = build_participation_cautions(
        cohort=cohort,
        measure_rows=rows,
        minimum_cell_size=minimum_cell_size,
        locale=active_locale,
    )

    return {
        "measure": measure_code,
        "measure_label": measure_label,
        "group_rows": rows,
        "previous_overall": previous_overall,
        "current_overall": current_overall,
        "returner_previous": returner_previous,
        "returner_current": returner_current,
        "cross_sectional_change": cross_sectional_change,
        "paired_returner_change": paired_returner_change,
        "participant_composition_difference": participant_composition_difference,
        "summary_context": {
            "previous_overall": previous_overall,
            "current_overall": current_overall,
            "returner_previous": returner_previous,
            "returner_current": returner_current,
            "returner_count": cohort["returner_count"],
            "previous_total": cohort["previous_total_participants"],
            "current_total": cohort["current_total_participants"],
            "cross_sectional_change": cross_sectional_change,
            "paired_returner_change": paired_returner_change,
            "participant_composition_difference": participant_composition_difference,
        },
        "summary": summary,
        "cautions": cautions,
        "minimum_cell_size": minimum_cell_size,
    }


def build_participation_cautions(
    *,
    cohort: dict[str, Any],
    measure_rows: list[dict[str, Any]],
    minimum_cell_size: int,
    locale: str,
) -> list[str]:
    cautions: list[str] = []
    returners = cohort["returner_count"]
    previous_total = cohort["previous_total_participants"]
    current_total = cohort["current_total_participants"]

    if previous_total == 0 or current_total == 0:
        cautions.append(
            localized_text(
                "One of the annual populations has no participants, so percentage changes are not interpretable.",
                "ปีใดปีหนึ่งไม่มีผู้เข้าร่วม จึงไม่สามารถตีความการเปลี่ยนแปลงเป็นเปอร์เซ็นต์ได้",
                locale=locale,
            )
        )
        return cautions

    return_rate = cohort["return_rate"]
    if return_rate < 60:
        cautions.append(
            localized_text(
                "Return rate is low, so crude annual prevalence is less reliable as a standalone signal.",
                "อัตราการกลับมาตรวจต่ำ ดังนั้นความชุกภาพรวมรายปีจึงเชื่อถือได้น้อยลงเมื่อใช้เพียงลำพัง",
                locale=locale,
            )
        )

    if returners < minimum_cell_size or returners < 0.7 * min(previous_total, current_total):
        cautions.append(
            localized_text(
                "The returner cohort is much smaller than either annual population, so paired changes should be read cautiously.",
                "กลุ่มผู้กลับมาตรวจมีขนาดเล็กกว่าบุคลากรรายปีอย่างมาก จึงควรตีความการเปลี่ยนแปลงแบบจับคู่ด้วยความระมัดระวัง",
                locale=locale,
            )
        )

    if any(row["raw"]["missing_percent"] >= 15.0 for row in measure_rows):
        cautions.append(
            localized_text(
                "Missing results are substantial for this indicator, so denominator differences matter.",
                "ผลลัพธ์ที่หายไปมีสัดส่วนสูงสำหรับตัวชี้วัดนี้ ดังนั้นความแตกต่างของตัวหารจึงมีความสำคัญ",
                locale=locale,
            )
        )

    if cohort["non_returner_count"] > 0:
        cautions.append(
            localized_text(
                "Do not infer why non-returners were absent after their last observed check-up.",
                "อย่าสรุปเหตุผลการไม่กลับมาตรวจของกลุ่มที่ไม่กลับมาตรวจหลังการตรวจครั้งล่าสุด",
                locale=locale,
            )
        )

    return cautions


def build_participation_executive_summary(
    *,
    measure_label: str,
    previous_year: int,
    current_year: int,
    summary_context: dict[str, Any],
    locale: str,
    minimum_cell_size: int,
    missing_rate: float,
) -> str:
    previous_overall = summary_context["previous_overall"]
    current_overall = summary_context["current_overall"]
    returner_previous = summary_context["returner_previous"]
    returner_current = summary_context["returner_current"]
    returner_count = summary_context["returner_count"]
    previous_total = summary_context["previous_total"]
    current_total = summary_context["current_total"]
    cross_sectional_change = summary_context["cross_sectional_change"]
    paired_returner_change = summary_context["paired_returner_change"]
    participant_composition_difference = summary_context["participant_composition_difference"]
    previous_percent = previous_overall["abnormal_percent"]
    current_percent = current_overall["abnormal_percent"]
    returner_previous_percent = returner_previous["abnormal_percent"]
    returner_current_percent = returner_current["abnormal_percent"]
    previous_available = previous_overall["available_result_count"]
    current_available = current_overall["available_result_count"]
    returner_previous_available = returner_previous["available_result_count"]
    returner_current_available = returner_current["available_result_count"]

    if previous_total == 0 or current_total == 0:
        return " ".join(
            [
                localized_text(
                    "One of the years has no participants, so a participation-aware comparison cannot be produced.",
                    "ปีใดปีหนึ่งไม่มีผู้เข้าร่วม จึงไม่สามารถสร้างการเปรียบเทียบแบบคำนึงถึงการมีส่วนร่วมได้",
                    locale=locale,
                ),
                localized_text(
                    "Caution flags: one of the annual cohorts is empty.",
                    "ธงเตือน: กลุ่มรายปีกลุ่มหนึ่งไม่มีผู้เข้าร่วม",
                    locale=locale,
                ),
            ]
        )

    if abs(cross_sectional_change) < 0.5 and abs(paired_returner_change) < 0.5:
        change_phrase = localized_text(
            "no meaningful change",
            "ไม่มีการเปลี่ยนแปลงที่มีนัยสำคัญ",
            locale=locale,
        )
    elif cross_sectional_change > 0:
        change_phrase = localized_text("increased", "เพิ่มขึ้น", locale=locale)
    else:
        change_phrase = localized_text("decreased", "ลดลง", locale=locale)

    if abs(cross_sectional_change) < 0.5:
        main_sentence = localized_text(
            f"Observed {measure_label} prevalence remained broadly stable at {previous_percent:.1f}% and {current_percent:.1f}%, a change of {abs(cross_sectional_change):.1f} percentage points.",
            f"ความชุกของ {measure_label} ที่สังเกตได้คงที่โดยรวมที่ {previous_percent:.1f}% และ {current_percent:.1f}% หรือเปลี่ยนไป {abs(cross_sectional_change):.1f} จุดเปอร์เซ็นต์",
            locale=locale,
        )
    else:
        main_sentence = localized_text(
            f"Observed {measure_label} prevalence {change_phrase} from {previous_percent:.1f}% to {current_percent:.1f}%, a change of {abs(cross_sectional_change):.1f} percentage points.",
            f"ความชุกของ {measure_label} ที่สังเกตได้{change_phrase}จาก {previous_percent:.1f}% เป็น {current_percent:.1f}% หรือเปลี่ยนไป {abs(cross_sectional_change):.1f} จุดเปอร์เซ็นต์",
            locale=locale,
        )

    cohort_sentence = localized_text(
        f"The comparison uses {previous_total} previous-year participants ({previous_available} with results), {current_total} current-year participants ({current_available} with results), and {returner_count} returners ({returner_previous_available} previous-year results and {returner_current_available} current-year results).",
        f"การเปรียบเทียบนี้ใช้ผู้เข้าร่วมปีก่อน {previous_total} คน (มีผลลัพธ์ {previous_available} คน) ผู้เข้าร่วมปีปัจจุบัน {current_total} คน (มีผลลัพธ์ {current_available} คน) และผู้กลับมาตรวจ {returner_count} คน (มีผลลัพธ์ปีก่อน {returner_previous_available} คน และมีผลลัพธ์ปีปัจจุบัน {returner_current_available} คน)",
        locale=locale,
    )

    if returner_count == 0:
        paired_sentence = localized_text(
            "No returners were available, so the paired returner comparison could not be calculated.",
            "ไม่มีกลุ่มผู้กลับมาตรวจ จึงไม่สามารถคำนวณการเปรียบเทียบแบบจับคู่ได้",
            locale=locale,
        )
        composition_sentence = localized_text(
            "The difference between the crude annual comparison and the paired returner comparison is associated with changes in participant composition.",
            "ความแตกต่างระหว่างการเปรียบเทียบรายปีแบบหยาบกับการเปรียบเทียบแบบจับคู่ผู้กลับมาตรวจมีความเกี่ยวข้องกับการเปลี่ยนแปลงองค์ประกอบของผู้เข้าร่วม",
            locale=locale,
        )
        caution_sentence = _build_participation_caution_sentence(
            previous_total=previous_total,
            current_total=current_total,
            returner_count=returner_count,
            locale=locale,
            minimum_cell_size=minimum_cell_size,
            missing_rate=missing_rate,
        )
        return " ".join([cohort_sentence, main_sentence, paired_sentence, composition_sentence, caution_sentence])

    if abs(paired_returner_change) < 0.5:
        paired_sentence = localized_text(
            f"Among {returner_count} people who participated in both years, {measure_label} remained broadly stable at {returner_previous_percent:.1f}% and {returner_current_percent:.1f}%, a change of {abs(paired_returner_change):.1f} percentage points.",
            f"ในกลุ่ม {returner_count} คนที่เข้าร่วมทั้งสองปี {measure_label}คงที่โดยรวมที่ {returner_previous_percent:.1f}% และ {returner_current_percent:.1f}% หรือเปลี่ยนไป {abs(paired_returner_change):.1f} จุดเปอร์เซ็นต์",
            locale=locale,
        )
    else:
        paired_phrase = localized_text("increased", "เพิ่มขึ้น", locale=locale) if paired_returner_change > 0 else localized_text("decreased", "ลดลง", locale=locale)
        paired_sentence = localized_text(
            f"Among {returner_count} people who participated in both years, {measure_label} {paired_phrase} from {returner_previous_percent:.1f}% to {returner_current_percent:.1f}%, a change of {abs(paired_returner_change):.1f} percentage point{'s' if abs(paired_returner_change) != 1 else ''}.",
            f"ในกลุ่ม {returner_count} คนที่เข้าร่วมทั้งสองปี {measure_label}{paired_phrase}จาก {returner_previous_percent:.1f}% เป็น {returner_current_percent:.1f}% หรือเปลี่ยนไป {abs(paired_returner_change):.1f} จุดเปอร์เซ็นต์",
            locale=locale,
        )

    composition_sentence = localized_text(
        f"The difference between the crude annual comparison and the paired returner comparison is associated with participant composition ({participant_composition_difference:+.1f} percentage points).",
        f"ความแตกต่างระหว่างการเปรียบเทียบรายปีแบบหยาบกับการเปรียบเทียบแบบจับคู่ผู้กลับมาตรวจมีความเกี่ยวข้องกับองค์ประกอบของผู้เข้าร่วม ({participant_composition_difference:+.1f} จุดเปอร์เซ็นต์)",
        locale=locale,
    )

    caution_sentence = _build_participation_caution_sentence(
        previous_total=previous_total,
        current_total=current_total,
        returner_count=returner_count,
        locale=locale,
        minimum_cell_size=minimum_cell_size,
        missing_rate=missing_rate,
    )

    return " ".join([cohort_sentence, main_sentence, paired_sentence, composition_sentence, caution_sentence])


def _build_participation_caution_sentence(
    *,
    previous_total: int,
    current_total: int,
    returner_count: int,
    locale: str,
    minimum_cell_size: int,
    missing_rate: float,
) -> str:
    caution_parts = []
    if returner_count < minimum_cell_size or returner_count < 0.7 * min(previous_total, current_total):
        caution_parts.append(
            localized_text(
                "The returner cohort is small relative to the annual populations, so the paired comparison should be interpreted cautiously.",
                "กลุ่มผู้กลับมาตรวจมีขนาดเล็กเมื่อเทียบกับบุคลากรรายปี จึงควรตีความการเปรียบเทียบแบบจับคู่ด้วยความระมัดระวัง",
                locale=locale,
            )
        )
    if missing_rate >= 15.0:
        caution_parts.append(
            localized_text(
                "Missing results are substantial, so denominator differences may materially affect the indicator.",
                "ผลลัพธ์ที่หายไปมีสัดส่วนสูง ดังนั้นความแตกต่างของตัวหารอาจส่งผลอย่างมีนัยสำคัญต่อตัวชี้วัด",
                locale=locale,
            )
        )

    if not caution_parts:
        return localized_text("Caution flags: none.", "ไม่มีธงเตือน", locale=locale)
    return localized_text(
        "Caution flags: " + " ".join(caution_parts),
        "ธงเตือน: " + " ".join(caution_parts),
        locale=locale,
    )


def build_participation_analysis(
    previous_year: int,
    current_year: int,
    *,
    department: str | None = None,
    organization_key: int | None = None,
    locale: str | None = None,
    measure_codes: tuple[str, ...] | list[str] | None = None,
    minimum_cell_size: int = DEFAULT_MIN_CELL_SIZE,
) -> dict[str, Any]:
    active_locale = normalize_locale(locale or DEFAULT_LOCALE)
    selected_measures = tuple(measure_codes or PARTICIPATION_MEASURES)
    cohort = build_participation_cohort(previous_year, current_year, department=department, organization_key=organization_key)
    measure_comparisons = [
        build_participation_measure_comparison(
            previous_year=previous_year,
            current_year=current_year,
            cohort=cohort,
            measure_code=measure_code,
            locale=active_locale,
            minimum_cell_size=minimum_cell_size,
        )
        for measure_code in selected_measures
    ]
    primary_measure = next((item for item in measure_comparisons if item["measure"] == "BMI"), measure_comparisons[0] if measure_comparisons else None)

    if primary_measure is None:
        summary = localized_text(
            "No selected indicators are available for participation analysis.",
            "ไม่มีตัวชี้วัดที่เลือกไว้สำหรับการวิเคราะห์การมีส่วนร่วม",
            locale=active_locale,
        )
        cautions = []
    else:
        summary = primary_measure["summary"]
        cautions = primary_measure["cautions"]

    return {
        "available": True,
        "previous_year": previous_year,
        "current_year": current_year,
        "department": department,
        "organization_key": organization_key,
        "selected_measures": selected_measures,
        "cohort": cohort,
        "cohort_display": build_participation_cohort_display(cohort, minimum_cell_size=minimum_cell_size),
        "measure_comparisons": measure_comparisons,
        "summary": summary,
        "cautions": cautions,
        "minimum_cell_size": minimum_cell_size,
    }


def _is_suppressed(total_count: int, available_count: int, minimum_cell_size: int) -> bool:
    return (0 < total_count < minimum_cell_size) or (0 < available_count < minimum_cell_size)


def _serialize_group_summary(
    *,
    summary: dict[str, Any],
    minimum_cell_size: int,
) -> dict[str, Any]:
    total_cohort_size = int(summary["total_cohort_size"])
    available_result_count = int(summary["available_result_count"])
    missing_result_count = int(summary["missing_result_count"])
    suppressed = _is_suppressed(total_cohort_size, available_result_count, minimum_cell_size)

    if suppressed:
        return {
            "suppressed": True,
            "total_cohort_size": None,
            "available_result_count": None,
            "missing_result_count": None,
            "status_counts": {status: None for status in STATUS_ORDER},
            "status_percentages": {status: None for status in STATUS_ORDER},
            "missing_percent": None,
            "abnormal_percent": None,
        }

    status_percentages = dict(summary["status_percentages"])
    if available_result_count == 0:
        status_percentages = {status: None for status in STATUS_ORDER}
    return {
        "suppressed": False,
        "total_cohort_size": total_cohort_size,
        "available_result_count": available_result_count,
        "missing_result_count": missing_result_count,
        "status_counts": dict(summary["status_counts"]),
        "status_percentages": status_percentages,
        "missing_percent": round(summary["missing_percent"], 2) if total_cohort_size else None,
        "abnormal_percent": round(summary["abnormal_percent"], 2) if available_result_count else None,
    }


def build_participation_api_response(
    *,
    previous_year: int,
    current_year: int,
    indicator: str,
    department: str | None = None,
    organization_key: int | None = None,
    locale: str | None = None,
    minimum_cell_size: int = DEFAULT_MIN_CELL_SIZE,
) -> dict[str, Any]:
    active_locale = normalize_locale(locale or DEFAULT_LOCALE)
    indicator_code = indicator.strip()
    analysis = build_participation_analysis(
        previous_year=previous_year,
        current_year=current_year,
        department=department,
        organization_key=organization_key,
        locale=active_locale,
        measure_codes=(indicator_code,),
        minimum_cell_size=minimum_cell_size,
    )
    comparison = analysis["measure_comparisons"][0] if analysis["measure_comparisons"] else None
    if comparison is None:
        return {
            "schema_version": "1.0",
            "previous_year": previous_year,
            "current_year": current_year,
            "indicator": indicator_code,
            "applied_filters": {"department": department, **({"organization_id": organization_key} if organization_key is not None else {})},
            "cohort_definitions": {
                "previous_year": "Participants observed in the previous year",
                "current_year": "Participants observed in the current year",
                "returners": "Participants observed in both years",
                "new_participants": "Participants observed only in the current year",
                "non_returners": "Participants observed only in the previous year",
            },
            "cohort_counts": {
                "previous_year_participants": 0,
                "current_year_participants": 0,
                "returners": 0,
                "new_participants": 0,
                "non_returners": 0,
                "return_rate": None,
            },
            "previous_year_overall_summary": _serialize_group_summary(
                summary={
                    "total_cohort_size": 0,
                    "available_result_count": 0,
                    "missing_result_count": 0,
                    "status_counts": {status: 0 for status in STATUS_ORDER},
                    "status_percentages": {status: 0.0 for status in STATUS_ORDER},
                    "missing_percent": 0.0,
                    "abnormal_percent": 0.0,
                },
                minimum_cell_size=minimum_cell_size,
            ),
            "current_year_overall_summary": _serialize_group_summary(
                summary={
                    "total_cohort_size": 0,
                    "available_result_count": 0,
                    "missing_result_count": 0,
                    "status_counts": {status: 0 for status in STATUS_ORDER},
                    "status_percentages": {status: 0.0 for status in STATUS_ORDER},
                    "missing_percent": 0.0,
                    "abnormal_percent": 0.0,
                },
                minimum_cell_size=minimum_cell_size,
            ),
            "previous_year_returner_summary": _serialize_group_summary(
                summary={
                    "total_cohort_size": 0,
                    "available_result_count": 0,
                    "missing_result_count": 0,
                    "status_counts": {status: 0 for status in STATUS_ORDER},
                    "status_percentages": {status: 0.0 for status in STATUS_ORDER},
                    "missing_percent": 0.0,
                    "abnormal_percent": 0.0,
                },
                minimum_cell_size=minimum_cell_size,
            ),
            "current_year_returner_summary": _serialize_group_summary(
                summary={
                    "total_cohort_size": 0,
                    "available_result_count": 0,
                    "missing_result_count": 0,
                    "status_counts": {status: 0 for status in STATUS_ORDER},
                    "status_percentages": {status: 0.0 for status in STATUS_ORDER},
                    "missing_percent": 0.0,
                    "abnormal_percent": 0.0,
                },
                minimum_cell_size=minimum_cell_size,
            ),
            "previous_year_non_returner_summary": _serialize_group_summary(
                summary={
                    "total_cohort_size": 0,
                    "available_result_count": 0,
                    "missing_result_count": 0,
                    "status_counts": {status: 0 for status in STATUS_ORDER},
                    "status_percentages": {status: 0.0 for status in STATUS_ORDER},
                    "missing_percent": 0.0,
                    "abnormal_percent": 0.0,
                },
                minimum_cell_size=minimum_cell_size,
            ),
            "current_year_new_participant_summary": _serialize_group_summary(
                summary={
                    "total_cohort_size": 0,
                    "available_result_count": 0,
                    "missing_result_count": 0,
                    "status_counts": {status: 0 for status in STATUS_ORDER},
                    "status_percentages": {status: 0.0 for status in STATUS_ORDER},
                    "missing_percent": 0.0,
                    "abnormal_percent": 0.0,
                },
                minimum_cell_size=minimum_cell_size,
            ),
            "cross_sectional_change_percentage_points": None,
            "paired_returner_change_percentage_points": None,
            "difference_between_crude_and_paired_estimates_percentage_points": None,
            "suppression_flags": {"all": True},
            "caution_flags": ["No indicator comparison could be generated."],
            "deterministic_interpretation": localized_text(
                "No indicator comparison could be generated.",
                "ไม่สามารถสร้างการเปรียบเทียบตัวชี้วัดได้",
                locale=active_locale,
            ),
        }

    def _summary_payload(group_row: dict[str, Any]) -> dict[str, Any]:
        return _serialize_group_summary(summary=group_row["raw"], minimum_cell_size=minimum_cell_size)

    previous_overall = _summary_payload(comparison["group_rows"][0])
    current_overall = _summary_payload(comparison["group_rows"][1])
    previous_returner = _summary_payload(comparison["group_rows"][2])
    current_returner = _summary_payload(comparison["group_rows"][3])
    previous_non_returner = _summary_payload(comparison["group_rows"][4])
    current_new_participant = _summary_payload(comparison["group_rows"][5])

    cohort_counts = analysis["cohort"]
    previous_total = int(cohort_counts["previous_total_participants"])
    current_total = int(cohort_counts["current_total_participants"])
    returner_count = int(cohort_counts["returner_count"])
    new_participant_count = int(cohort_counts["new_participant_count"])
    non_returner_count = int(cohort_counts["non_returner_count"])
    previous_total_masked = None if _is_suppressed(previous_total, previous_total, minimum_cell_size) else previous_total
    current_total_masked = None if _is_suppressed(current_total, current_total, minimum_cell_size) else current_total
    returner_count_masked = None if _is_suppressed(returner_count, returner_count, minimum_cell_size) else returner_count
    new_participant_count_masked = None if _is_suppressed(new_participant_count, new_participant_count, minimum_cell_size) else new_participant_count
    non_returner_count_masked = None if _is_suppressed(non_returner_count, non_returner_count, minimum_cell_size) else non_returner_count

    return_rate = None
    if previous_total > 0 and previous_total_masked is not None and returner_count_masked is not None:
        return_rate = round((returner_count / previous_total) * 100.0, 2)

    suppression_flags = {
        "previous_year_overall_summary": previous_overall["suppressed"],
        "current_year_overall_summary": current_overall["suppressed"],
        "previous_year_returner_summary": previous_returner["suppressed"],
        "current_year_returner_summary": current_returner["suppressed"],
        "previous_year_non_returner_summary": previous_non_returner["suppressed"],
        "current_year_new_participant_summary": current_new_participant["suppressed"],
        "previous_year_participants": previous_total_masked is None,
        "current_year_participants": current_total_masked is None,
        "returners": returner_count_masked is None,
        "new_participants": new_participant_count_masked is None,
        "non_returners": non_returner_count_masked is None,
        "return_rate": return_rate is None,
    }
    any_suppressed = any(suppression_flags.values())

    if previous_overall["suppressed"] or current_overall["suppressed"] or previous_overall["available_result_count"] is None or current_overall["available_result_count"] is None or previous_overall["abnormal_percent"] is None or current_overall["abnormal_percent"] is None:
        cross_sectional_change = None
    else:
        cross_sectional_change = comparison["cross_sectional_change"]

    if (
        previous_returner["suppressed"]
        or current_returner["suppressed"]
        or previous_returner["available_result_count"] is None
        or current_returner["available_result_count"] is None
        or previous_returner["abnormal_percent"] is None
        or current_returner["abnormal_percent"] is None
    ):
        paired_returner_change = None
        difference_between_crude_and_paired_estimates = None
    else:
        paired_returner_change = comparison["paired_returner_change"]
        difference_between_crude_and_paired_estimates = comparison["participant_composition_difference"]

    deterministic_interpretation = comparison["summary"]
    if any_suppressed:
        deterministic_interpretation = localized_text(
            "Some values are suppressed for privacy, so a full participation interpretation is not shown.",
            "มีการปกปิดค่าบางส่วนเพื่อความเป็นส่วนตัว จึงไม่แสดงการตีความแบบเต็ม",
            locale=active_locale,
        )

    caution_flags = comparison["cautions"]
    if any_suppressed:
        caution_flags = [
            localized_text(
                "Some values are suppressed for privacy.",
                "มีการปกปิดค่าบางส่วนเพื่อความเป็นส่วนตัว",
                locale=active_locale,
            )
        ]

    return {
        "schema_version": "1.0",
        "previous_year": previous_year,
        "current_year": current_year,
        "indicator": indicator_code,
        "applied_filters": {"department": department, **({"organization_id": organization_key} if organization_key is not None else {})},
        "cohort_definitions": {
            "previous_year": "Participants observed in the previous year",
            "current_year": "Participants observed in the current year",
            "returners": "Participants observed in both years",
            "new_participants": "Participants observed only in the current year",
            "non_returners": "Participants observed only in the previous year",
        },
        "cohort_counts": {
            "previous_year_participants": previous_total_masked,
            "current_year_participants": current_total_masked,
            "returners": returner_count_masked,
            "new_participants": new_participant_count_masked,
            "non_returners": non_returner_count_masked,
            "return_rate": return_rate,
        },
        "previous_year_overall_summary": previous_overall,
        "current_year_overall_summary": current_overall,
        "previous_year_returner_summary": previous_returner,
        "current_year_returner_summary": current_returner,
        "previous_year_non_returner_summary": previous_non_returner,
        "current_year_new_participant_summary": current_new_participant,
        "cross_sectional_change_percentage_points": cross_sectional_change,
        "paired_returner_change_percentage_points": paired_returner_change,
        "difference_between_crude_and_paired_estimates_percentage_points": difference_between_crude_and_paired_estimates,
        "suppression_flags": suppression_flags,
        "caution_flags": caution_flags,
        "deterministic_interpretation": deterministic_interpretation,
    }
