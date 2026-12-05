from __future__ import annotations

from collections import Counter, defaultdict
from math import cos, hypot, pi, sin, sqrt

from sqlalchemy.orm import aliased

from app import db
from analytics.health_profile import TG_HDL_RATIO, TG_HDL_RESEARCH_CUTOFF, load_tg_hdl_ratios
from analytics.organization_scope import descendant_keys, snapshot_scope, trajectory_scope, visit_organization_labels
from analytics.risk_rules import classify_screening_bp, classify_status
from analytics.trajectory import classify_risk_direction
from app.health_dynamics.localization import (
    DEFAULT_LOCALE,
    localized_drilldown_label,
    localized_metric_label,
    localized_pattern_label,
    localized_text,
    normalize_locale,
    translate,
)
from app.models import (
    DimCampus, DimDate, DimMeasure, DimOrganization, DimPerson,
    FactHealthTrajectory, FactPersonCheckupSnapshot, OrganizationCampusMapping,
)
from analytics.yoy_brief import calculate_percentage, load_available_years, load_snapshot_population

VALID_DIMENSIONS = {"department", "age_group", "sex"}
EXPLORE_SCREENING_METRICS = ("BMI", "Gluc", "BP", "LDL", "TG", TG_HDL_RATIO)
VALID_PATTERNS = {"persistent_abnormal", "deteriorating", "improving", "mixed"}
PRIORITY_RISK_THRESHOLDS = (60, 70)
PRIORITY_OUTCOMES = ("persistent_borderline_pct", "deteriorating_pct", "persistent_abnormal_pct")
OUTCOME_KEYS = (
    "persistent_normal_pct", "returned_normal_pct", "improving_pct",
    "persistent_borderline_pct", "persistent_abnormal_pct", "deteriorating_pct",
)


def group_organizations_by_risk(rows):
    low, high = PRIORITY_RISK_THRESHOLDS
    groups = {"high": [], "middle": [], "low": []}
    for index, row in enumerate(rows, start=1):
        matched = row["paired_n"]
        at_risk_count = row["at_risk_count"]
        if 100 * at_risk_count >= high * matched:
            key = "high"
        elif 100 * at_risk_count >= low * matched:
            key = "middle"
        else:
            key = "low"
        groups[key].append((index, row))
    return [(key, groups[key]) for key in ("low", "middle", "high") if groups[key]]


def pack_organization_circles(members: list[tuple[int, dict]]) -> dict:
    """Pack circles sized by reporting-year abnormal or at-risk staff counts."""
    directions = [(cos(step * pi / 12), sin(step * pi / 12)) for step in range(24)]
    circles = []
    for index, row in sorted(members, key=lambda member: (-member[1]["at_risk_count"], member[0])):
        count = row["at_risk_count"]
        member_radius = 4 * sqrt(count) if count else 3
        candidates = [
            (x + dx * (radius + member_radius + 4), y + dy * (radius + member_radius + 4))
            for _, _, x, y, radius in circles
            for dx, dy in directions
        ] or [(0, 0)]
        x, y = min(
            ((x, y) for x, y in candidates if all(
                hypot(x - px, y - py) >= radius + member_radius + 3
                for _, _, px, py, radius in circles
            )),
            key=lambda point: hypot(*point),
        )
        circles.append((index, row, x, y, member_radius))
    center_x = (min(x - r for _, _, x, y, r in circles) + max(x + r for _, _, x, y, r in circles)) / 2
    center_y = (min(y - r for _, _, x, y, r in circles) + max(y + r for _, _, x, y, r in circles)) / 2
    radius = max(hypot(x - center_x, y - center_y) + r for _, _, x, y, r in circles) + 5
    matched = sum(row["paired_n"] for _, row in members)
    outcomes = Counter()
    for _, row in members:
        outcomes.update(row["outcome_counts"])
    return {
        "diameter": radius * 2,
        "paired_n": matched,
        "at_risk_count": sum(row["at_risk_count"] for _, row in members),
        "outcome_rates": {key: calculate_percentage(count, matched) for key, count in outcomes.items()},
        "outcome_counts": outcomes,
        "outcome_ranges": {
            key: (min(row[key] for _, row in members), max(row[key] for _, row in members))
            for key in outcomes
        },
        "members": [
            (index, row, round(50 + (x - center_x) * 50 / radius, 4),
             round(50 + (y - center_y) * 50 / radius, 4), round(r * 100 / radius, 4))
            for index, row, x, y, r in circles
        ],
    }


def humanize_pattern(pattern: str | None) -> str:
    if not pattern:
        return "All Patterns"
    return pattern.replace("_", " ").title()


def build_exploration_actions(insight_packets: list[dict], year: int | None, *, locale: str = DEFAULT_LOCALE) -> list[dict]:
    active_locale = normalize_locale(locale)
    if year is None:
        return []

    lead_packets = insight_packets[:1]
    actions: list[dict] = []
    seen: set[tuple[int, str, str, str]] = set()
    for packet in lead_packets:
        metric = packet.get("metric")
        pattern = packet.get("pattern")
        if not metric or pattern not in VALID_PATTERNS:
            continue

        for dimension in packet.get("recommended_drilldown", []):
            if dimension not in VALID_DIMENSIONS:
                continue

            key = (year, metric, dimension, pattern)
            if key in seen:
                continue
            seen.add(key)

            dimension_label = localized_drilldown_label(dimension, locale=active_locale)
            metric_label = localized_metric_label(metric, locale=active_locale)
            actions.append(
                {
                    "label": localized_text(
                        f"Explore {metric_label} by {dimension_label}",
                        f"สำรวจ {metric_label} ตาม{dimension_label}",
                        locale=active_locale,
                    ),
                    "metric": metric,
                    "metric_label": metric_label,
                    "year": year,
                    "dimension": dimension,
                    "dimension_label": dimension_label,
                    "pattern": pattern,
                    "pattern_label": localized_pattern_label(pattern, locale=active_locale),
                }
            )

    return actions


def build_exploration_context(
    year: int | None,
    metric: str | None,
    dimension: str | None,
    pattern: str | None,
    *,
    locale: str = DEFAULT_LOCALE,
    previous_year: int | None = None,
    organization_key: int | None = None,
    minimum_cell_size: int = 5,
) -> dict:
    active_locale = normalize_locale(locale)
    if year is None or not metric or not dimension:
        return {
            "available": False,
            "message": translate("explore.no_data", locale=active_locale),
        }

    if dimension not in VALID_DIMENSIONS or metric not in (*EXPLORE_SCREENING_METRICS, "HbA1c"):
        return {
            "available": False,
            "message": translate("explore.no_data", locale=active_locale),
        }

    if pattern and pattern not in VALID_PATTERNS:
        return {
            "available": False,
            "message": translate("explore.no_data", locale=active_locale),
        }

    years = load_available_years(organization_key=organization_key)
    if year not in years:
        return {
            "available": False,
            "message": translate("explore.no_data", locale=active_locale),
        }

    year_index = years.index(year)
    if year_index == 0:
        return {
            "available": False,
            "message": translate("explore.no_data", locale=active_locale),
        }

    selected_pair = previous_year is not None
    if previous_year is None:
        previous_year = years[year_index - 1]
    elif previous_year not in years or previous_year >= year:
        return {"available": False, "message": translate("explore.no_data", locale=active_locale)}
    endpoint_rows = None
    if metric == "BP":
        endpoint_rows = load_bp_exploration_movements(previous_year, year, organization_key)
    elif metric == TG_HDL_RATIO:
        endpoint_rows = load_tg_hdl_exploration_movements(previous_year, year, organization_key)
    elif selected_pair or organization_key is not None:
        from analytics.yoy_brief import load_selected_year_movements
        endpoint_rows = [row for row in load_selected_year_movements(previous_year, year, organization_key=organization_key) if row["measure_code"] == metric]
    show_age_chart = metric == "BMI" and dimension == "age_group" and pattern == "persistent_abnormal"
    ages = load_ages_for_year(year, organization_key=organization_key) if dimension in {"age_group", "department"} else None
    if show_age_chart and endpoint_rows is None:
        endpoint_rows = load_trajectory_dimension_rows(year=year, previous_year=previous_year, metric=metric, organization_key=organization_key)
    grouped_results = load_grouped_exploration_results(
        year=year,
        previous_year=previous_year,
        metric=metric,
        dimension=dimension,
        locale=active_locale,
        trajectory_rows=endpoint_rows,
        organization_key=organization_key,
        ages=ages,
        minimum_cell_size=minimum_cell_size,
    )
    if not grouped_results:
        return {
            "available": False,
            "message": translate("explore.no_data", locale=active_locale),
        }

    if dimension == "department":
        campus_query = (
            db.session.query(DimOrganization.name, DimOrganization.organization_key, DimCampus.name)
            .outerjoin(OrganizationCampusMapping, OrganizationCampusMapping.organization_key == DimOrganization.organization_key)
            .outerjoin(DimCampus, DimCampus.campus_key == OrganizationCampusMapping.campus_key)
            .filter(DimOrganization.name.in_([row["group"] for row in grouped_results]))
            .order_by(DimCampus.name)
        )
        if organization_key is not None:
            campus_query = campus_query.filter(DimOrganization.organization_key.in_(descendant_keys(organization_key)))
        organizations = defaultdict(set)
        campus_names = defaultdict(list)
        for name, key, campus_name in campus_query:
            organizations[name].add(key)
            if campus_name:
                campus_names[name].append(campus_name)
        for row in grouped_results:
            name = row["group"]
            row["campuses"] = campus_names[name] if len(organizations[name]) == 1 else []

    top_persistent = max(grouped_results, key=lambda row: (row["persistent_abnormal_pct"], row["paired_n"], row["group"]))
    top_deteriorating = max(grouped_results, key=lambda row: (row["deteriorating_pct"], row["paired_n"], row["group"]))
    total_matched = sum(row["paired_n"] for row in grouped_results)

    metric_label = localized_metric_label(metric, locale=active_locale)
    dimension_label = localized_drilldown_label(dimension, locale=active_locale)
    pattern_label = localized_pattern_label(pattern, locale=active_locale)
    pattern_groups = []
    if dimension == "department":
        groups = group_organizations_by_risk(grouped_results)
        for number, (key, members) in enumerate(groups, start=1):
            cluster = pack_organization_circles(members)
            cluster["risk_group"] = key
            counts = cluster["outcome_counts"]
            cluster["current_risk_pct"] = calculate_percentage(cluster["at_risk_count"], cluster["paired_n"])
            pattern_groups.append(cluster)
            for _, row in members:
                row["cluster_number"] = number
                row["risk_group"] = key

    return {
        "available": True,
        "organization_key": organization_key,
        "year": year,
        "previous_year": previous_year,
        "metric": metric,
        "ratio_research_cutoff": TG_HDL_RESEARCH_CUTOFF if metric == TG_HDL_RATIO else None,
        "metric_label": metric_label,
        "dimension": dimension,
        "dimension_label": dimension_label,
        "pattern": pattern,
        "pattern_label": pattern_label,
        "title": localized_text(
            f"{metric_label} Exploration by {dimension_label}",
            f"การสำรวจ {metric_label} ตาม{dimension_label}",
            locale=active_locale,
        ),
        "explanation": localized_text(
            f"This page shows matched-year {metric_label} patterns grouped by {dimension_label}.",
            f"หน้านี้แสดงรูปแบบ {metric_label} แบบจับคู่ปีตาม{dimension_label}",
            locale=active_locale,
        ),
        "summary": {
            "top_persistent_group": top_persistent["group"],
            "top_persistent_pct": top_persistent["persistent_abnormal_pct"],
            "top_deteriorating_group": top_deteriorating["group"],
            "top_deteriorating_pct": top_deteriorating["deteriorating_pct"],
            "total_matched_employees": total_matched,
        },
        "results": grouped_results,
        "pattern_groups": pattern_groups,
        "priority_risk_thresholds": PRIORITY_RISK_THRESHOLDS,
        "age_chart": build_cumulative_age_chart(
            endpoint_rows,
            {
                previous_year: load_ages_for_year(previous_year, organization_key=organization_key),
                year: ages,
            },
            minimum_cell_size,
        ) if show_age_chart else None,
    }


def load_bp_exploration_movements(previous_year, year, organization_key):
    snapshots = (
        db.session.query(DimDate.checkup_year, FactPersonCheckupSnapshot.person_key,
                         FactPersonCheckupSnapshot.systolic_bp, FactPersonCheckupSnapshot.diastolic_bp,
                         DimOrganization.name, DimPerson.department)
        .select_from(FactPersonCheckupSnapshot)
        .join(DimDate).join(DimPerson)
        .outerjoin(DimOrganization, FactPersonCheckupSnapshot.organization_key == DimOrganization.organization_key)
        .filter(DimDate.checkup_year.in_((previous_year, year)), snapshot_scope(organization_key))
        .order_by(DimDate.checkup_date.desc(), FactPersonCheckupSnapshot.snapshot_key.desc())
    )
    by_year = {previous_year: {}, year: {}}
    for checkup_year, person, systolic, diastolic, organization, department in snapshots:
        by_year[checkup_year].setdefault(
            person, (classify_screening_bp(systolic, diastolic), organization if organization_key is not None else department)
        )
    return build_screening_movements(by_year[previous_year], by_year[year])


def load_tg_hdl_exploration_movements(previous_year, year, organization_key):
    if organization_key is not None:
        departments = visit_organization_labels(year, organization_key)
    else:
        departments = dict(db.session.query(DimPerson.person_key, DimPerson.department).all())
    by_year = {}
    for selected_year in (previous_year, year):
        participants = load_snapshot_population(selected_year, organization_key=organization_key)
        ratios = load_tg_hdl_ratios(selected_year, participants, organization_key)
        by_year[selected_year] = {
            person: ("abnormal" if value >= TG_HDL_RESEARCH_CUTOFF else "normal", departments.get(person))
            for person, value in ratios.items()
        }
    return build_screening_movements(by_year[previous_year], by_year[year])


def build_screening_movements(before, after):
    rows = []
    for person in before.keys() & after.keys():
        old, new = before[person][0], after[person][0]
        direction = classify_risk_direction(old, new)
        if direction == "unknown":
            continue
        rows.append(dict(person_key=person, department=after[person][1],
            status_transition=f"{old}_to_{new}", risk_direction=direction))
    return rows


def build_cumulative_age_chart(trajectory_rows, ages_by_year, minimum_cell_size):
    years = list(ages_by_year)
    counts = {year: Counter() for year in years}
    risks = defaultdict(Counter)
    people = set()
    for row in trajectory_rows:
        person = row["person_key"]
        if person in people:
            continue
        people.add(person)
        statuses = row["status_transition"].split("_to_")
        if any(status not in {"normal", "borderline", "abnormal"} for status in statuses):
            continue
        reporting_age = ages_by_year[years[-1]].get(person)
        if reporting_age is not None and reporting_age > 0:
            band = risks[reporting_age // 5 * 5]
            before, after = statuses
            if before == after == "normal":
                outcome = "persistent_normal_pct"
            elif before == after == "borderline":
                outcome = "persistent_borderline_pct"
            elif before == after == "abnormal":
                outcome = "persistent_abnormal_pct"
            elif classify_risk_direction(*statuses) == "higher_risk":
                outcome = "deteriorating_pct"
            elif after == "normal":
                outcome = "returned_normal_pct"
            else:
                outcome = "improving_pct"
            band[outcome] += 1
        for year, status in zip(years, statuses):
            age = ages_by_year[year].get(person)
            if status == "abnormal" and age is not None and age > 0:
                counts[year][age // 5 * 5] += 1
    bands = []
    running = dict.fromkeys(years, 0)
    has_suppressed = False
    starts = set().union(risks, *counts.values())
    if starts:
        for start in range(min(starts), max(starts) + 1, 5):
            series = []
            for year in years:
                count = counts[year][start]
                suppressed = 0 < count < minimum_cell_size
                if suppressed:
                    has_suppressed = True
                else:
                    running[year] += count
                series.append(dict(year=year, count=None if suppressed else count, cumulative=running[year]))
            risk_counts = {
                key: None if 0 < risks[start][key] < minimum_cell_size else risks[start][key]
                for key in OUTCOME_KEYS
            }
            bands.append(dict(start=start, upper=start + 4, series=series, risk_counts=risk_counts))
    return dict(bands=bands, years=years, max_total=max(running.values()), has_suppressed=has_suppressed,
        has_risk_counts=any(count for band in bands for count in band["risk_counts"].values()),
        has_suppressed_risks=any(count is None for band in bands for count in band["risk_counts"].values()))


def load_grouped_exploration_results(
    *,
    year: int,
    previous_year: int,
    metric: str,
    dimension: str,
    locale: str = DEFAULT_LOCALE,
    trajectory_rows: list[dict] | None = None,
    organization_key=None,
    ages: dict[int, int | None] | None = None,
    minimum_cell_size: int = 5,
) -> list[dict]:
    if trajectory_rows is None:
        trajectory_rows = load_trajectory_dimension_rows(
            year=year,
            previous_year=previous_year,
            metric=metric,
        )
    by_person = {}
    for row in trajectory_rows:
        by_person.setdefault(row["person_key"], row)
    trajectory_rows = [
        row for row in by_person.values()
        if row["risk_direction"] in {"lower_risk", "unchanged_risk", "higher_risk"}
    ]
    if not trajectory_rows:
        return []

    if dimension == "age_group":
        if ages is None:
            ages = load_ages_for_year(year, organization_key=organization_key)
        for row in trajectory_rows:
            row["group"] = classify_age_group(ages.get(row["person_key"]), locale=locale)
    elif dimension == "sex":
        genders = load_genders()
        for row in trajectory_rows:
            row["group"] = genders.get(row["person_key"], localized_text("Unknown", "ไม่ทราบ", locale=locale))
    else:
        for row in trajectory_rows:
            department = (row["department"] or "").strip()
            row["group"] = department or localized_text("Unassigned", "ยังไม่ได้จัดสรร", locale=locale)

    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in trajectory_rows:
        grouped[row["group"]].append(row)

    results: list[dict] = []
    for group_name, rows in grouped.items():
        paired_n = len(rows)
        outcome_counts = dict.fromkeys((
            "persistent_normal_pct", "persistent_borderline_pct", "persistent_abnormal_pct",
            "deteriorating_pct", "improving_pct", "returned_normal_pct",
        ), 0)
        for row in rows:
            before, after = row["status_transition"].split("_to_")
            if before == after == "normal":
                outcome_counts["persistent_normal_pct"] += 1
            elif before == after == "borderline":
                outcome_counts["persistent_borderline_pct"] += 1
            elif before == after == "abnormal":
                outcome_counts["persistent_abnormal_pct"] += 1
            elif row["risk_direction"] == "higher_risk":
                outcome_counts["deteriorating_pct"] += 1
            elif after == "normal":
                outcome_counts["returned_normal_pct"] += 1
            else:
                outcome_counts["improving_pct"] += 1
        results.append({
            "group": group_name,
            "paired_n": paired_n,
            **{key: round(calculate_percentage(count, paired_n), 1) for key, count in outcome_counts.items()},
        })
        if dimension == "department" and ages is not None:
            recorded_ages = [
                ages[person]
                for person in {row["person_key"] for row in rows}
                if ages.get(person) is not None and ages[person] > 0
            ]
            results[-1]["average_age"] = (
                sum(recorded_ages) / len(recorded_ages) if len(recorded_ages) >= max(1, minimum_cell_size) else None
            )
        if dimension in {"department", "age_group"}:
            results[-1]["outcome_counts"] = outcome_counts
        if dimension == "department":
            results[-1]["at_risk_count"] = len({
                row["person_key"] for row in rows
                if row["status_transition"].endswith(("_to_borderline", "_to_abnormal"))
            })

    if dimension == "department":
        return sorted(
            results,
            key=lambda row: (
                -row["at_risk_count"] / row["paired_n"],
                row["group"].lower(),
            ),
        )

    return sorted(
        results,
        key=lambda row: (-row["persistent_abnormal_pct"], -row["deteriorating_pct"], row["group"].lower()),
    )


def load_trajectory_dimension_rows(*, year: int, previous_year: int, metric: str, organization_key=None) -> list[dict]:
    from_date = aliased(DimDate)
    to_date = aliased(DimDate)
    rows = (
        db.session.query(
            FactHealthTrajectory.person_key,
            FactHealthTrajectory.status_transition,
            FactHealthTrajectory.trajectory_class,
            FactHealthTrajectory.risk_direction,
            FactHealthTrajectory.previous_value,
            FactHealthTrajectory.current_value,
            DimPerson.department,
        )
        .join(DimMeasure, FactHealthTrajectory.measure_key == DimMeasure.measure_key)
        .join(DimPerson, FactHealthTrajectory.person_key == DimPerson.person_key)
        .join(from_date, FactHealthTrajectory.from_date_key == from_date.date_key)
        .join(to_date, FactHealthTrajectory.to_date_key == to_date.date_key)
        .filter(
            DimMeasure.measure_code == metric,
            from_date.checkup_year == previous_year,
            to_date.checkup_year == year,
            trajectory_scope(organization_key),
        )
        .order_by(to_date.checkup_date.desc(), from_date.checkup_date.desc(), FactHealthTrajectory.trajectory_key.desc())
        .all()
    )
    result = []
    for row in rows:
        transition, risk_direction = row.status_transition, row.risk_direction
        if metric == "BMI":
            before = classify_status(metric, row.previous_value)
            after = classify_status(metric, row.current_value)
            transition = f"{before}_to_{after}"
            risk_direction = classify_risk_direction(before, after)
        result.append({
            "person_key": row.person_key,
            "status_transition": transition,
            "trajectory_class": row.trajectory_class,
            "risk_direction": risk_direction,
            "department": row.department,
        })
    return result


def load_ages_for_year(year: int, *, organization_key=None) -> dict[int, int | None]:
    rows = (
        db.session.query(
            FactPersonCheckupSnapshot.person_key,
            FactPersonCheckupSnapshot.age,
        )
        .join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
        .filter(DimDate.checkup_year == year, snapshot_scope(organization_key))
        .order_by(
            FactPersonCheckupSnapshot.person_key.asc(),
            DimDate.checkup_date.desc(),
            FactPersonCheckupSnapshot.snapshot_key.desc(),
        )
        .all()
    )

    ages = {}
    for person_key, age in rows:
        ages.setdefault(person_key, age)
    return ages


def load_genders() -> dict[int, str]:
    rows = db.session.query(DimPerson.person_key, DimPerson.gender).all()
    return {
        person_key: ((gender or "").strip() or "Unknown")
        for person_key, gender in rows
    }


def classify_age_group(age: int | None, *, locale: str = DEFAULT_LOCALE) -> str:
    active_locale = normalize_locale(locale)
    if age is None:
        return localized_text("Unknown", "ไม่ทราบ", locale=active_locale)
    if age < 30:
        return localized_text("Under 30", "อายุต่ำกว่า 30 ปี", locale=active_locale)
    if age < 40:
        return localized_text("30-39", "30-39 ปี", locale=active_locale)
    if age < 50:
        return localized_text("40-49", "40-49 ปี", locale=active_locale)
    if age < 60:
        return localized_text("50-59", "50-59 ปี", locale=active_locale)
    return localized_text("60 and above", "60 ปีขึ้นไป", locale=active_locale)
