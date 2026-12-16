"""Select from approved visual insights; all chart values are computed locally."""
import json
import logging
import math
import re
from collections import Counter

from analytics.health_profile import STATUS_PROFILE_INDICATORS, build_health_profile, reference_criteria
from analytics.llm_client import build_client
from analytics.risk_rules import classify_status
from analytics.yoy_brief import load_snapshot_population, load_year_measure_maps, load_selected_year_movements
from app.health_dynamics.localization import localized_metric_label, localized_pattern_label

logger = logging.getLogger(__name__)


def build_visual_candidates(*, year, previous_year, locale="en", minimum_cell_size=5, organization_key=None):
    """Only offer charts whose displayed groups satisfy the cell-size threshold."""
    thai = locale == "th"
    candidates = []
    previous_maps = load_year_measure_maps(previous_year, organization_key=organization_key) if previous_year is not None else None
    current_maps = load_year_measure_maps(year, organization_key=organization_key)
    current_people = load_snapshot_population(year, organization_key=organization_key)
    returners = (current_people & load_snapshot_population(previous_year, organization_key=organization_key)
                 if previous_year is not None else set())
    for indicator in STATUS_PROFILE_INDICATORS:
        label = localized_metric_label(indicator, locale=locale)
        profile = build_health_profile(year=year, indicator=indicator, locale=locale,
                                       minimum_cell_size=minimum_cell_size,
                                       participant_ids=current_people, measure_values=current_maps[indicator])
        if profile["spec"] is not None and profile["known"]:
            percent = profile["abnormal_percent"]
            explanation = (
                f"{label}: {profile['abnormal']} จาก {profile['known']} คนที่มีผลตรวจใช้ได้ อยู่ในเกณฑ์ผิดปกติ ({percent:.1f}%) ในปี {year}"
                if thai else
                f"In {year}, {profile['abnormal']} of {profile['known']} participants with valid {label} results were in the abnormal category ({percent:.1f}%)."
            )
            candidates.append(dict(candidate_id=f"status_distribution:{indicator}",
                chart_type="status_distribution", indicator=indicator,
                title=f"{label} · {year}", explanation=explanation,
                option_label=f"{label} · " + ("การกระจายผลตรวจ" if thai else "Status distribution"),
                scope="ผู้เข้ารับการตรวจทั้งหมดในปีที่รายงาน" if thai else "All screened participants in the reporting year",
                footnote="กราฟรวมผู้ไม่มีผลตรวจ เปอร์เซ็นต์ผิดปกติใช้เฉพาะผู้มีผลตรวจใช้ได้" if thai else "The chart includes missing results. The abnormal percentage uses valid results only.",
                evidence=dict(year=year, total=profile["total"], valid=profile["known"],
                              missing=profile["missing"], abnormal=profile["abnormal"], abnormal_percent=percent),
                rows=profile["rows"], spec=profile["spec"], priority=percent,
                criteria=profile["reference_criteria"]))
        if previous_maps is None:
            continue
        before_map, after_map = previous_maps[indicator], current_maps[indicator]
        paired = [person for person in returners if all(
            values.get(person) is not None and math.isfinite(values[person])
            for values in (before_map, after_map))]
        if not paired:
            continue
        before_counts = Counter(classify_status(indicator, before_map[person]) for person in paired)
        after_counts = Counter(classify_status(indicator, after_map[person]) for person in paired)
        if any(0 < count < minimum_cell_size for count in [len(paired), *before_counts.values(), *after_counts.values()]):
            continue
        before = before_counts["abnormal"] / len(paired) * 100
        after = after_counts["abnormal"] / len(paired) * 100
        delta = after - before
        rows = [dict(year=str(previous_year), abnormal=before_counts["abnormal"], participants=len(paired), share=before / 100),
                dict(year=str(year), abnormal=after_counts["abnormal"], participants=len(paired), share=after / 100)]
        explanation = (
            f"ในผู้กลับมาตรวจกลุ่มเดิม {len(paired)} คนที่มีผล {label} ใช้ได้ทั้งสองปี สัดส่วนผิดปกติเปลี่ยนจาก {before:.1f}% ในปี {previous_year} เป็น {after:.1f}% ในปี {year} ({delta:+.1f} จุดเปอร์เซ็นต์)"
            if thai else
            f"Among the same {len(paired)} returning participants with valid {label} results in both years, the abnormal share changed from {before:.1f}% in {previous_year} to {after:.1f}% in {year} ({delta:+.1f} percentage points)."
        )
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "description": explanation, "data": {"values": rows},
            "width": "container", "height": 190,
            "mark": {"type": "bar", "color": "#0f766e", "cornerRadiusEnd": 5, "size": 55},
            "encoding": {
                "x": {"field": "year", "type": "ordinal", "title": "ปี" if thai else "Year", "sort": [str(previous_year), str(year)], "axis": {"labelAngle": 0}},
                "y": {"field": "share", "type": "quantitative", "title": "สัดส่วนผิดปกติ" if thai else "Abnormal share",
                      "scale": {"domain": [0, 1]}, "axis": {"format": ".0%", "tickCount": 5}},
                "tooltip": [{"field": "year", "title": "ปี" if thai else "Year"},
                            {"field": "share", "type": "quantitative", "format": ".1%", "title": "%"},
                            {"field": "abnormal", "type": "quantitative", "title": "จำนวนผลผิดปกติ" if thai else "Abnormal results"},
                            {"field": "participants", "type": "quantitative", "title": "จำนวนที่จับคู่ได้" if thai else "Paired participants"}],
            },
            "config": {"view": {"stroke": None}, "font": "sans-serif", "background": "transparent"},
        }
        candidates.append(dict(candidate_id=f"year_comparison:{indicator}", chart_type="year_comparison",
            indicator=indicator, title=f"{label} · {previous_year} → {year}", explanation=explanation,
            option_label=f"{label} · " + ("เปรียบเทียบผู้กลับมาตรวจ" if thai else "Matched-year comparison"),
            scope="ผู้กลับมาตรวจกลุ่มเดิมที่มีผลตรวจใช้ได้ทั้งสองปี" if thai else "The same returners with valid results in both selected years",
            footnote="ไม่ได้เปรียบเทียบบุคลากรทั้งหมดของแต่ละปี และไม่ได้ระบุสาเหตุของการเปลี่ยนแปลง" if thai else "This compares matched returners, rather than each year's entire population. It does not establish causes.",
            evidence=dict(year=year, previous_year=previous_year, paired=len(paired),
                previous_abnormal_percent=before, current_abnormal_percent=after, change_percentage_points=delta),
            rows=rows, spec=spec, priority=abs(delta) + 100,
            criteria=reference_criteria(indicator, locale)))
    return sorted(candidates, key=lambda item: (-item["priority"], item["candidate_id"]))


def build_summary_visual_candidates(*, summary, year, previous_year, locale="en", minimum_cell_size=5, organization_key=None):
    """Restrict graphics to the exact verified findings used by the saved summary."""
    if not summary.get("available") or previous_year is None:
        return []
    narrative = "\n".join(summary.get(key) or "" for key in ("headline", "executive_summary", "why_it_matters"))
    packets = {}
    for packet in summary.get("insight_packets", []):
        metric = packet["metric"]
        english = localized_metric_label(metric, locale="en")
        thai = localized_metric_label(metric, locale="th")
        aliases = (metric, english, english + "s", "Fasting blood sugar" if metric == "Gluc" else english)
        if (thai != english and thai in narrative) or any(
            re.search(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", narrative, re.IGNORECASE)
            for alias in aliases
        ):
            packets[metric] = packet
    if not packets:
        return []
    thai = locale == "th"
    candidates = [item for item in build_visual_candidates(year=year, previous_year=previous_year,
        locale=locale, minimum_cell_size=minimum_cell_size, organization_key=organization_key)
        if item["indicator"] in packets and item["chart_type"] == "year_comparison"]
    candidates = [item for item in candidates if
        item["evidence"]["paired"] == packets[item["indicator"]]["evidence"]["paired_n"] and
        all(abs(round(item["evidence"][candidate_key], 2) - packets[item["indicator"]]["evidence"].get(packet_key, -999)) < 0.02
            for candidate_key, packet_key in (("previous_abnormal_percent", "matched_previous_abnormal_pct"),
                ("current_abnormal_percent", "matched_latest_abnormal_pct")))]
    movements = load_selected_year_movements(previous_year, year, organization_key=organization_key)
    for indicator, packet in packets.items():
        if indicator not in STATUS_PROFILE_INDICATORS:
            continue
        rows = [row for row in movements if row["measure_code"] == indicator]
        total = len(rows)
        if not total or total != packet.get("evidence", {}).get("paired_n"):
            continue
        counts = [sum(row["status_transition"] == "abnormal_to_abnormal" for row in rows),
                  sum(row["trajectory_class"] == "worsening" for row in rows),
                  sum(row["trajectory_class"] == "improving" for row in rows)]
        if any(0 < count < minimum_cell_size for count in [total, *counts, *[total - count for count in counts]]):
            continue
        evidence_keys = ("persistent_abnormal_pct", "deteriorating_pct", "improving_pct")
        if any(abs(round(count / total * 100, 2) - packet["evidence"].get(key, -1)) > 0.01
               for count, key in zip(counts, evidence_keys)):
            continue
        labels = (("ยังคงผิดปกติ", "เปลี่ยนไปในทิศทางที่แย่ลง", "เปลี่ยนไปในทิศทางที่ดีขึ้น") if thai else
                  ("Remained abnormal", "Deteriorating", "Improving"))
        data = [dict(pattern=label, count=count, share=count / total, participants=total)
                for label, count in zip(labels, counts)]
        label = localized_metric_label(indicator, locale=locale)
        focus_index = {"persistent_abnormal": 0, "deteriorating": 1, "improving": 2}.get(packet["pattern"], 0)
        explanation = (f"{labels[focus_index]}: {counts[focus_index]} / {total} ({counts[focus_index] / total * 100:.1f}%) · {previous_year} → {year}")
        spec = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "data": {"values": data}, "description": explanation, "width": "container", "height": 170,
            "mark": {"type": "bar", "color": "#0f766e", "height": 26, "cornerRadiusEnd": 5},
            "encoding": {
                "y": {"field": "pattern", "type": "nominal", "sort": labels, "title": None, "axis": {"labelLimit": 220}},
                "x": {"field": "share", "type": "quantitative", "scale": {"domain": [0, 1]},
                      "title": "สัดส่วนผู้ที่จับคู่ได้" if thai else "Share of matched participants", "axis": {"format": ".0%", "tickCount": 5}},
                "tooltip": [{"field": "pattern", "title": "รูปแบบ" if thai else "Pattern"},
                    {"field": "count", "type": "quantitative", "title": "จำนวนคน" if thai else "Participants"},
                    {"field": "share", "type": "quantitative", "title": "%", "format": ".1%"}],
            },
            "config": {"view": {"stroke": None}, "font": "sans-serif", "background": "transparent"},
        }
        candidates.append(dict(candidate_id=f"summary_patterns:{indicator}", chart_type="summary_patterns",
            indicator=indicator, title=f"{label} · {previous_year} → {year}", explanation=explanation,
            option_label=f"{label} · " + ("รูปแบบที่กล่าวถึงในสรุป" if thai else "Patterns discussed in the summary"),
            scope=f"n = {total} · " + ("ผู้กลับมาตรวจที่มีผลใช้ได้ทั้งสองปี" if thai else "Returners with valid results in both years"),
            footnote="รูปแบบอาจซ้อนทับกัน จึงไม่ควรรวมเปอร์เซ็นต์เข้าด้วยกัน ทิศทางใช้การเปลี่ยนค่ามากกว่า 5% ตามกฎแพลตฟอร์ม" if thai else "Patterns can overlap, so percentages should not be added. Direction follows the platform's greater-than-5% value-change rule.",
            evidence=dict(year=year, previous_year=previous_year, paired=total, pattern_counts=counts),
            rows=data, spec=spec, priority=200 + packet.get("priority_score", 0), criteria=reference_criteria(indicator, locale)))
    for candidate in candidates:
        packet = packets[candidate["indicator"]]
        candidate["summary_finding"] = f"{localized_metric_label(packet['metric'], locale=locale)} · {localized_pattern_label(packet['pattern'], locale=locale)}"
        candidate["evidence"]["summary_pattern"] = packet["pattern"]
    # A year-over-year abnormal-share comparison can look flat even when the
    # matched-person trajectory is deteriorating (or improving). For automatic
    # recommendations, prefer the chart that directly represents the summary's
    # verified pattern. Keep comparison charts available for manual exploration.
    pattern_metrics = {
        item["indicator"] for item in candidates if item["chart_type"] == "summary_patterns"
    }
    for candidate in candidates:
        candidate["ai_recommended"] = not (
            candidate["chart_type"] == "year_comparison"
            and candidate["indicator"] in pattern_metrics
        )
    return sorted(candidates, key=lambda item: (-item["priority"], item["candidate_id"]))


def select_visual_insight(candidates, *, locale="en", base_url=None, model=None, api_key=None, summary_context=None):
    if not candidates:
        return dict(candidate=None, selection="empty", model=None)
    ai_candidates = [candidate for candidate in candidates if candidate.get("ai_recommended", True)]
    if not ai_candidates:
        ai_candidates = candidates
    # No IDs, source rows, or suppressed groups enter the LLM request.
    menu = [{key: candidate[key] for key in ("candidate_id", "chart_type", "indicator", "evidence")}
            for candidate in ai_candidates]
    client = None
    try:
        client = build_client(base_url=base_url, model=model, api_key=api_key)
        text = client.chat(
            system_prompt=(
                "Choose one visualization from the approved candidates to explain the supplied executive summary. "
                "Match its main finding and pattern: use pattern evidence for persistence or movement; a year comparison for a change in abnormal share. "
                "Prefer a clear, well-supported finding and consider sample size. "
                "Return only JSON with exactly one field: {\"candidate_id\": \"one supplied candidate_id\"}. "
                "Do not generate numbers, titles, explanations, chart specifications, HTML, or JavaScript."
            ),
            user_prompt=json.dumps({"locale": locale, "executive_summary": summary_context, "candidates": menu}, ensure_ascii=False),
        ).strip()
        if text.startswith("```json\n") and text.endswith("```"):
            text = text[8:-3].strip()
        choice = json.loads(text)
        if not isinstance(choice, dict) or set(choice) != {"candidate_id"} or not isinstance(choice["candidate_id"], str):
            raise ValueError("Invalid visual selection response")
        selected = next((candidate for candidate in ai_candidates if candidate["candidate_id"] == choice["candidate_id"]), None)
        if selected is None:
            raise ValueError("Model selected an unavailable chart")
        return dict(candidate=selected, selection="ai", model=client.model, provider=client.provider)
    except Exception as exc:
        logger.warning("Visual insight selection used fallback: %s", type(exc).__name__)
        return dict(candidate=ai_candidates[0], selection="fallback", model=None)
