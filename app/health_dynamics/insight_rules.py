from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from app.health_dynamics.localization import (
    DEFAULT_LOCALE,
    localized_drilldown_label,
    localized_metric_label,
    localized_text,
    normalize_locale,
)

# This module acts as a governance layer. It converts already-calculated
# analytics into verified insight packets before the optional AI writing layer
# is allowed to describe them.

METRIC_LABELS = {
    "LDL": "LDL",
    "Gluc": "Glucose",
    "HbA1c": "HbA1c",
    "BMI": "BMI",
    "TG": "Triglyceride",
    "BP": "Blood Pressure",
}


INSIGHT_RULES = {
    "LDL": {"persistent_high": 15.0, "deteriorating_notable": 10.0, "improving_notable": 10.0},
    "Gluc": {"persistent_high": 15.0, "deteriorating_notable": 10.0, "improving_notable": 10.0},
    "HbA1c": {"persistent_high": 15.0, "deteriorating_notable": 10.0, "improving_notable": 10.0},
    "BMI": {"persistent_high": 15.0, "deteriorating_notable": 10.0, "improving_notable": 10.0},
    "TG": {"persistent_high": 15.0, "deteriorating_notable": 10.0, "improving_notable": 10.0},
    "BP": {"persistent_high": 15.0, "deteriorating_notable": 10.0, "improving_notable": 10.0},
}


def build_verified_insight_packets(
    *,
    matched_cohort_comparison: list[dict],
    trajectory_measure_summary: list[dict],
) -> list[dict]:
    matched_lookup = {row["measure"]: row for row in matched_cohort_comparison}
    packets: list[dict] = []

    for measure_code, thresholds in INSIGHT_RULES.items():
        matched_row = matched_lookup.get(measure_code)
        trajectory_row = next((row for row in trajectory_measure_summary if row["metric"] == measure_code), None)
        if matched_row is None or trajectory_row is None:
            continue

        packet = classify_insight_packet(
            metric=measure_code,
            matched_row=matched_row,
            trajectory_row=trajectory_row,
            thresholds=thresholds,
        )
        packets.append(packet)

    return select_top_priority_insights(packets, limit=len(packets))


def classify_insight_packet(
    *,
    metric: str,
    matched_row: dict,
    trajectory_row: dict,
    thresholds: dict[str, float],
) -> dict:
    persistent_pct = float(trajectory_row.get("persistent_abnormal_pct", 0.0))
    deteriorating_pct = float(trajectory_row.get("deteriorating_pct", 0.0))
    improving_pct = float(trajectory_row.get("improving_pct", 0.0))
    paired_n = int(trajectory_row.get("paired_n", 0))

    if persistent_pct >= thresholds["persistent_high"]:
        pattern = "persistent_abnormal"
        severity = "high"
        message = f"Persistent {METRIC_LABELS.get(metric, metric)} abnormality is the leading concern."
        allowed_terms = ["persistent", "remained abnormal", "ongoing concern"]
        forbidden_terms = ["worsening", "deteriorating", "increased"]
    elif deteriorating_pct >= thresholds["deteriorating_notable"]:
        pattern = "deteriorating"
        severity = "high" if deteriorating_pct >= 15 else "medium"
        message = f"{METRIC_LABELS.get(metric, metric)} shows notable deterioration."
        allowed_terms = ["deteriorating", "worsening", "requires attention"]
        forbidden_terms = ["persistent", "remained abnormal"]
    elif improving_pct >= thresholds["improving_notable"]:
        pattern = "improving"
        severity = "medium"
        message = f"{METRIC_LABELS.get(metric, metric)} shows notable improvement."
        allowed_terms = ["improving", "decreased", "better than the previous year"]
        forbidden_terms = ["persistent", "worsening", "deteriorating"]
    else:
        pattern = "mixed"
        severity = "low"
        message = f"{METRIC_LABELS.get(metric, metric)} shows mixed year-over-year movement."
        allowed_terms = ["mixed", "requires attention"]
        forbidden_terms = []

    caveat = None
    if paired_n < 100:
        caveat = "Matched denominator is limited; interpretation should be cautious."

    priority_score = round((persistent_pct * 0.5) + (deteriorating_pct * 0.4) - (improving_pct * 0.2), 2)

    return {
        "metric": metric,
        "pattern": pattern,
        "severity": severity,
        "evidence": {
            "persistent_abnormal_pct": persistent_pct,
            "deteriorating_pct": deteriorating_pct,
            "improving_pct": improving_pct,
            "paired_n": paired_n,
            "matched_previous_abnormal_pct": matched_row.get("abnormal_percent_previous_matched"),
            "matched_latest_abnormal_pct": matched_row.get("abnormal_percent_latest_matched"),
            "matched_delta_percentage_points": matched_row.get("delta_percentage_points_matched"),
        },
        "message": message,
        "recommended_drilldown": ["department", "age_group"],
        "caveat": caveat,
        "priority_score": priority_score,
        "allowed_terms": allowed_terms,
        "forbidden_terms": forbidden_terms,
    }


def select_top_priority_insights(insight_packets: list[dict], *, limit: int = 3) -> list[dict]:
    return sorted(
        insight_packets,
        key=lambda packet: (-packet["priority_score"], packet["metric"]),
    )[:limit]


def build_verified_insight_payload(
    insight_packets: list[dict],
    *,
    latest_year: int | None = None,
    previous_year: int | None = None,
    demographic_context: dict | None = None,
    narrative_evidence: dict | None = None,
) -> dict[str, Any]:
    return {
        "latest_year": latest_year,
        "previous_year": previous_year,
        "verified_insights": insight_packets,
        "demographic_context": demographic_context or {"available": False, "findings": []},
        "narrative_evidence": narrative_evidence or {},
    }


def build_approved_numeric_claims(
    packet: dict,
    *,
    previous_year: int | None,
    latest_year: int | None,
    locale: str | None = None,
) -> list[dict]:
    active_locale = normalize_locale(locale)
    metric = packet["metric"]
    evidence = packet["evidence"]
    persistent = float(evidence["persistent_abnormal_pct"])
    paired_n = int(evidence["paired_n"])
    previous = float(evidence["matched_previous_abnormal_pct"])
    latest = float(evidence["matched_latest_abnormal_pct"])
    delta = float(evidence["matched_delta_percentage_points"])

    if active_locale == "th":
        change_verb = "เพิ่ม" if delta > 0 else "ลด" if delta < 0 else "ไม่เปลี่ยนแปลง"
        persistent_text = (
            f"ในกลุ่มพนักงาน {paired_n} คนที่ตรวจทั้งสองปี มี {persistent:.1f}% "
            f"ที่มีค่า {metric} อยู่ในเกณฑ์ผิดปกติต่อเนื่อง"
        )
        prevalence_text = (
            f"สัดส่วน {metric} ผิดปกติ{change_verb}จาก {previous:.1f}% ในปี {previous_year} "
            f"เป็น {latest:.1f}% ในปี {latest_year} หรือเปลี่ยนแปลง {delta:+.2f} จุดเปอร์เซ็นต์"
        )
    else:
        change_verb = "increased" if delta > 0 else "decreased" if delta < 0 else "was unchanged"
        persistent_text = (
            f"Among {paired_n} employees measured in both years, {persistent:.1f}% remained "
            f"in an abnormal {metric} category."
        )
        prevalence_text = (
            f"Abnormal {metric} prevalence {change_verb} from {previous:.1f}% in {previous_year} "
            f"to {latest:.1f}% in {latest_year}, a change of {delta:+.2f} percentage points."
        )

    return [
        {
            "claim_id": f"{metric}_PERSISTENT",
            "text": persistent_text,
            "numbers": [str(paired_n), f"{persistent:.1f}"],
        },
        {
            "claim_id": f"{metric}_PREVALENCE_CHANGE",
            "text": prevalence_text,
            "numbers": [str(previous_year), str(latest_year), f"{previous:.1f}", f"{latest:.1f}", f"{delta:+.2f}"],
        },
        {
            "claim_id": f"{metric}_PERSISTENCE_AND_PREVALENCE",
            "text": (
                f"Among {paired_n:,} people assessed in both years, {persistent:.1f}% remained in an abnormal {metric} category, "
                f"while matched-cohort abnormal-result prevalence changed from {previous:.1f}% in {previous_year} to {latest:.1f}% in {latest_year}."
                if active_locale != "th" else
                f"ในกลุ่ม {paired_n} คนที่มีผลตรวจทั้งสองปี {persistent:.1f}% ยังคงอยู่ในเกณฑ์ผิดปกติ "
                f"ขณะที่สัดส่วนในกลุ่มที่จับคู่เปลี่ยนจาก {previous:.1f}% ในปี {previous_year} เป็น {latest:.1f}% ในปี {latest_year}"
            ),
            "numbers": [str(paired_n), f"{persistent:.1f}", str(previous_year), str(latest_year), f"{previous:.1f}", f"{latest:.1f}"],
        },
    ]


def validate_generated_summary(
    summary: str,
    insight_packets: list[dict],
    *,
    locale: str | None = None,
) -> tuple[bool, list[str]]:
    # Normalize the locale here so callers can consistently use the same
    # locale-aware interface as the prompt and fallback generators. The
    # current safety rules are based on packet-provided forbidden terms and
    # therefore apply identically across supported locales.
    active_locale = normalize_locale(locale)
    issues: list[str] = []
    lowered = summary.lower()
    numeric_content = re.sub(r"(?m)^\s*\d+[.)]\s*", "", summary)
    if any(packet.get("numeric_output_forbidden") for packet in insight_packets) and re.search(r"\d", numeric_content):
        issues.append("LLM-authored summary must not contain numeric values.")
    if active_locale == "th":
        thai_character_count = sum("\u0e00" <= character <= "\u0e7f" for character in summary)
        latin_character_count = sum(character.isascii() and character.isalpha() for character in summary)
        if thai_character_count < 20 or thai_character_count < latin_character_count:
            issues.append("Thai summary must be written primarily in Thai.")
        unsupported_clinical_terms = ("โรคหัวใจ", "โรคหลอดเลือด", "เบาหวาน", "โรคมะเร็ง")
        for term in unsupported_clinical_terms:
            if term in summary:
                issues.append(f"Unsupported clinical outcome '{term}' detected.")
    else:
        unsupported_clinical_terms = ("heart disease", "cardiovascular disease", "diabetes", "cancer")
        for term in unsupported_clinical_terms:
            if term in lowered:
                issues.append(f"Unsupported clinical outcome '{term}' detected.")
    sentences = [
        part.strip()
        for part in re.split(r"(?:\n+|(?<!\d)\.(?!\d)|[!?。]+)", summary)
        if part.strip()
    ]
    def canonical_number(value: str) -> str:
        try:
            return format(Decimal(value.replace(",", "")).normalize(), "f")
        except InvalidOperation:
            return value.replace(",", "")

    for sentence in sentences:
        mentioned_packets = [
            packet
            for packet in insight_packets
            if re.search(rf"(?<![A-Za-z0-9]){re.escape(packet['metric'])}(?![A-Za-z0-9])", sentence, re.IGNORECASE)
        ]
        numbers = set(re.findall(r"[+-]?\d+(?:\.\d+)?", sentence.replace(",", "")))
        if len(mentioned_packets) != 1 or len(numbers) < 2:
            continue
        normalized_numbers = {canonical_number(number) for number in numbers}
        approved_number_sets = [
            {canonical_number(number) for number in claim["numbers"]}
            for claim in mentioned_packets[0].get("approved_claims", [])
        ]
        if approved_number_sets and not any(normalized_numbers == approved_numbers for approved_numbers in approved_number_sets):
            issues.append(
                f"{mentioned_packets[0]['metric']}: numeric values combine facts from different approved claims."
            )
    for packet in insight_packets:
        evidence = packet.get("evidence", {})
        metric = packet["metric"]
        aliases = {
            "TG": ("TG", "triglyceride", "triglycerides", "ไตรกลีเซอไรด์"),
            "Gluc": ("Gluc", "glucose", "blood sugar", "น้ำตาลในเลือด"),
            "BP": ("BP", "blood pressure", "ความดันโลหิต"),
        }.get(metric, (metric,))
        metric_sentences = []
        for sentence in sentences:
            clauses = re.split(r"\bwhile\b|\bwhereas\b|,|;", sentence, flags=re.IGNORECASE)
            metric_sentences.extend(clause.lower() for clause in clauses
                if any(re.search(rf"(?<![A-Za-z0-9]){re.escape(alias.lower())}(?![A-Za-z0-9])", clause.lower()) for alias in aliases))
        persistent_pct = float(evidence.get("persistent_abnormal_pct", 0) or 0)
        deteriorating_pct = float(evidence.get("deteriorating_pct", 0) or 0)
        improving_pct = float(evidence.get("improving_pct", 0) or 0)
        thresholds = INSIGHT_RULES.get(metric, {})
        for sentence in metric_sentences:
            if any(term in sentence for term in ("persistent", "remained abnormal", "remained in an abnormal", "ผิดปกติต่อเนื่อง", "ยังคงผิดปกติ")) and persistent_pct <= 0:
                issues.append(f"{metric}: persistent abnormality is not supported by the supplied transitions.")
            worsening_terms = ("worsening", "deteriorat", "less favorable", "higher-risk", "แย่ลง", "ทรุดลง")
            if any(term in sentence for term in worsening_terms) and deteriorating_pct < thresholds.get("deteriorating_notable", 0):
                if not ("prevalence" in sentence and float(evidence.get("matched_delta_percentage_points") or 0) > 0):
                    issues.append(f"{metric}: worsening or deterioration wording is not supported at the notable threshold.")
            improving_terms = ("improv", "more favorable", "ดีขึ้น")
            if any(term in sentence for term in improving_terms) and improving_pct < thresholds.get("improving_notable", 0):
                issues.append(f"{metric}: improvement wording is not supported at the notable threshold.")
            if "increased" in sentence or "increases" in sentence or "rose" in sentence:
                if any(term in sentence for term in ("prevalence", "share", "abnormal-result")):
                    if float(evidence.get("matched_delta_percentage_points") or 0) <= 0:
                        issues.append(f"{metric}: prevalence is described as increasing in the wrong direction.")
                elif deteriorating_pct < thresholds.get("deteriorating_notable", 0):
                    issues.append(f"{metric}: increase wording is not supported by the supplied transitions.")
            if "decreased" in sentence or "decreases" in sentence or "fell" in sentence:
                if any(term in sentence for term in ("prevalence", "share", "abnormal-result")):
                    if float(evidence.get("matched_delta_percentage_points") or 0) >= 0:
                        issues.append(f"{metric}: prevalence is described as decreasing in the wrong direction.")
    return (len(issues) == 0, issues)


def humanize_drilldown_labels(drilldowns: list[str], *, locale: str | None = None) -> list[str]:
    return [localized_drilldown_label(item, locale=locale or DEFAULT_LOCALE) for item in drilldowns]


def build_pattern_summary_lines(packet: dict) -> list[str]:
    evidence = packet["evidence"]
    lines: list[str] = []

    if evidence["persistent_abnormal_pct"] > 0:
        lines.append(f"{evidence['persistent_abnormal_pct']:.1f}% remained in an abnormal category.")
    if evidence["deteriorating_pct"] > 0:
        lines.append(f"{evidence['deteriorating_pct']:.1f}% moved toward a less favorable category.")
    if evidence["improving_pct"] > 0:
        lines.append(f"{evidence['improving_pct']:.1f}% moved toward a more favorable category.")

    return lines


def build_organizational_significance(packet: dict, *, locale: str | None = None) -> str:
    active_locale = normalize_locale(locale)
    metric_label = localized_metric_label(packet["metric"], locale=active_locale)
    if packet["pattern"] == "persistent_abnormal":
        english = (
            f"Because this analysis follows the same employees across both years, it shows that {metric_label.lower()}-related risk is not just an isolated annual fluctuation. "
            f"Instead, it remains an ongoing workforce health concern among returning employees."
        )
        thai = (
            f"เพราะการวิเคราะห์นี้ติดตามพนักงานกลุ่มเดิมในทั้งสองปี จึงแสดงให้เห็นว่าความเสี่ยงที่เกี่ยวข้องกับ {metric_label.lower()} ไม่ใช่เพียงความผันผวนรายปีที่เกิดขึ้นครั้งเดียว "
            f"แต่ยังคงเป็นประเด็นสุขภาพกำลังคนที่ต่อเนื่องในกลุ่มพนักงานที่กลับมาตรวจ"
        )
    if packet["pattern"] == "deteriorating":
        english = (
            f"This suggests that {metric_label.lower()} risk is moving in a less favorable direction for part of the workforce. "
            "Because the analysis follows the same employees across years, leaders can treat this as a clearer signal than a one-year snapshot."
        )
        thai = (
            f"สิ่งนี้บ่งชี้ว่าความเสี่ยงของ {metric_label.lower()} กำลังเคลื่อนไปในทิศทางที่ไม่ดีขึ้นสำหรับพนักงานบางส่วน "
            "และเพราะการวิเคราะห์ติดตามพนักงานกลุ่มเดิมในหลายปี ผู้นำจึงตีความสัญญาณนี้ได้ชัดเจนกว่าภาพรวมจากปีเดียว"
        )
    if packet["pattern"] == "improving":
        english = (
            f"This suggests that {metric_label.lower()} risk is improving for a meaningful group of employees. "
            "Because the analysis follows the same employees across years, leaders can view this as a real positive shift rather than a temporary change in who participated."
        )
        thai = (
            f"สิ่งนี้บ่งชี้ว่าความเสี่ยงของ {metric_label.lower()} กำลังดีขึ้นในพนักงานกลุ่มที่มีนัยสำคัญ "
            "และเพราะการวิเคราะห์ติดตามพนักงานกลุ่มเดิมในหลายปี ผู้นำจึงมองได้ว่านี่คือการเปลี่ยนแปลงเชิงบวกจริง ไม่ใช่เพียงความต่างชั่วคราวของผู้เข้าร่วม"
        )
    if packet["pattern"] == "mixed":
        english = (
            f"This suggests that {metric_label.lower()} risk is mixed across returning employees. "
            "Because the analysis follows the same employees across years, it offers a clearer picture than a single annual snapshot alone."
        )
        thai = (
            f"สิ่งนี้บ่งชี้ว่าความเสี่ยงของ {metric_label.lower()} มีรูปแบบผสมกันในพนักงานที่กลับมาตรวจ "
            "และเพราะการวิเคราะห์ติดตามพนักงานกลุ่มเดิมในหลายปี จึงให้ภาพที่ชัดเจนกว่าการดูเพียงภาพรวมจากปีเดียว"
        )
    return localized_text(english, thai, locale=active_locale)


def build_executive_headline(packet: dict, *, locale: str | None = None) -> str:
    active_locale = normalize_locale(locale)
    metric_label = localized_metric_label(packet["metric"], locale=active_locale)
    if packet["pattern"] == "persistent_abnormal":
        return localized_text(
            f"Persistent {metric_label}-related health risk remains the leading workforce health concern.",
            f"ความเสี่ยงด้านสุขภาพที่เกี่ยวข้องกับ {metric_label} ยังคงเป็นประเด็นหลักของสุขภาพกำลังคน",
            locale=active_locale,
        )
    if packet["pattern"] == "deteriorating":
        return localized_text(
            f"{metric_label} trends are moving in a less favorable direction and require attention.",
            f"แนวโน้มของ {metric_label} กำลังเคลื่อนไปในทิศทางที่ไม่ดีขึ้นและต้องได้รับความสนใจ",
            locale=active_locale,
        )
    if packet["pattern"] == "improving":
        return localized_text(
            f"{metric_label} trends show encouraging improvement for part of the workforce.",
            f"แนวโน้มของ {metric_label} แสดงการดีขึ้นอย่างน่าพอใจในพนักงานบางส่วน",
            locale=active_locale,
        )
    return localized_text(
        f"{metric_label} remains an important workforce health issue to monitor.",
        f"{metric_label} ยังคงเป็นประเด็นสุขภาพของกำลังคนที่สำคัญและควรติดตาม",
        locale=active_locale,
    )


def build_executive_summary(packet: dict, *, locale: str | None = None) -> str:
    active_locale = normalize_locale(locale)
    evidence = packet["evidence"]
    metric_label = localized_metric_label(packet["metric"], locale=active_locale)
    persistent_pct = evidence["persistent_abnormal_pct"]
    deteriorating_pct = evidence["deteriorating_pct"]
    improving_pct = evidence["improving_pct"]
    matched_count = evidence["paired_n"]

    lead_sentence = (
        f"Analysis of {matched_count} employees who participated in health assessments in both years indicates that "
        f"{metric_label} remains the most important workforce health signal in this review."
    )
    lead_sentence_th = (
        f"การวิเคราะห์พนักงาน {matched_count} คนที่เข้ารับการตรวจสุขภาพทั้งสองปีบ่งชี้ว่า "
        f"{metric_label} ยังคงเป็นสัญญาณสุขภาพของกำลังคนที่สำคัญที่สุดในการทบทวนครั้งนี้"
    )

    interpretation_parts: list[str] = []
    interpretation_parts_th: list[str] = []
    if persistent_pct > 0:
        interpretation_parts.append(
            f"More than {persistent_pct:.1f}% remained in an abnormal category, suggesting that the issue is persistent rather than temporary."
        )
        interpretation_parts_th.append(
            f"มากกว่า {persistent_pct:.1f}% ยังคงอยู่ในหมวดผิดปกติ ซึ่งบ่งชี้ว่าประเด็นนี้เป็นปัญหาต่อเนื่องมากกว่าชั่วคราว"
        )
    if deteriorating_pct > 0:
        interpretation_parts.append(
            f"In addition, {deteriorating_pct:.1f}% moved toward a less favorable category, indicating that risk is still building for part of the workforce."
        )
        interpretation_parts_th.append(
            f"นอกจากนี้ {deteriorating_pct:.1f}% เคลื่อนไปสู่หมวดที่ไม่ดีขึ้น แสดงว่าความเสี่ยงยังคงเพิ่มขึ้นสำหรับพนักงานบางส่วน"
        )
    if improving_pct > 0:
        interpretation_parts.append(
            f"By comparison, {improving_pct:.1f}% moved toward a more favorable category, so improvement is present but more limited."
        )
        interpretation_parts_th.append(
            f"ในทางเปรียบเทียบ {improving_pct:.1f}% เคลื่อนไปสู่หมวดที่ดีขึ้น ดังนั้นการปรับปรุงมีอยู่แต่ยังจำกัด"
        )

    closing_sentence = (
        f"Overall, the findings suggest that {metric_label.lower()}-related health risk continues to affect a meaningful share of returning employees."
    )
    closing_sentence_th = (
        f"โดยรวมแล้ว ผลลัพธ์ชี้ว่าความเสี่ยงด้านสุขภาพที่เกี่ยวข้องกับ {metric_label} ยังคงส่งผลต่อพนักงานที่กลับมาตรวจในสัดส่วนที่มีนัยสำคัญ"
    )

    english_summary = " ".join([lead_sentence] + interpretation_parts + [closing_sentence])
    thai_summary = " ".join([lead_sentence_th] + interpretation_parts_th + [closing_sentence_th])
    summary = localized_text(english_summary, thai_summary, locale=active_locale)
    if packet.get("caveat"):
        summary = localized_text(
            f"{summary} {packet['caveat']}",
            f"{summary} การตีความควรทำอย่างระมัดระวังเนื่องจากจำนวนตัวหารที่จับคู่ได้มีจำกัด",
            locale=active_locale,
        )
    return summary


def build_exploration_questions(packet: dict, *, locale: str | None = None) -> list[str]:
    active_locale = normalize_locale(locale)
    metric_label = localized_metric_label(packet["metric"], locale=active_locale)
    drilldowns = humanize_drilldown_labels(packet["recommended_drilldown"], locale=active_locale)
    first_dimension = drilldowns[0] if drilldowns else "workforce segment"
    second_dimension = drilldowns[1] if len(drilldowns) > 1 else "workforce segment"

    return [
        localized_text(
            f"- Which {first_dimension.lower()}s account for most persistent {metric_label} concerns?",
            f"- กลุ่ม{first_dimension.lower()}ใดเป็นสาเหตุหลักของความกังวล {metric_label} แบบต่อเนื่อง?",
            locale=active_locale,
        ),
        localized_text(
            f"- Are {metric_label}-related health risks concentrated within specific {second_dimension.lower()}s?",
            f"- ความเสี่ยงด้านสุขภาพที่เกี่ยวข้องกับ {metric_label} กระจุกตัวอยู่ในกลุ่ม{second_dimension.lower()}ใดเป็นพิเศษหรือไม่?",
            locale=active_locale,
        ),
        localized_text(
            f"- Which workforce segments contribute most to recent deterioration in {metric_label}?",
            f"- กลุ่มพนักงานใดมีส่วนมากที่สุดต่อการทรุดลงล่าสุดของ {metric_label}?",
            locale=active_locale,
        ),
    ]


def build_fallback_executive_brief(insight_packets: list[dict], *, locale: str | None = None) -> str:
    active_locale = normalize_locale(locale)
    if not insight_packets:
        headline = localized_text(
            "Most health indicators cannot yet be summarized in a year-over-year executive brief.",
            "ขณะนี้ยังไม่สามารถสรุปตัวชี้วัดสุขภาพส่วนใหญ่เป็นสรุปผู้บริหารแบบเปรียบเทียบรายปีได้",
            locale=active_locale,
        )
        summary = localized_text(
            "The current dashboard does not yet contain enough verified year-over-year evidence to produce a reliable executive workforce health briefing.",
            "แดชบอร์ดปัจจุบันยังไม่มีหลักฐานที่ตรวจสอบแล้วเพียงพอในเชิงเปรียบเทียบรายปีเพื่อจัดทำสรุปสุขภาพกำลังคนสำหรับผู้บริหารที่เชื่อถือได้",
            locale=active_locale,
        )
        why_it_matters = localized_text(
            "Leadership should rely on the available dashboard evidence until more consistent returning-employee comparisons are available.",
            "ผู้นำควรอิงหลักฐานที่มีอยู่บนแดชบอร์ดไปก่อน จนกว่าจะมีการเปรียบเทียบพนักงานที่กลับมาตรวจได้สม่ำเสมอมากขึ้น",
            locale=active_locale,
        )
        return (
            f"Headline:\n{headline}\n\n"
            f"Executive Summary:\n{summary}\n\n"
            f"Why It Matters:\n{why_it_matters}\n\n"
            "Suggested Next Exploration:\n"
            f"{localized_text('- Review the year-over-year matched results', '- ทบทวนผลลัพธ์ที่จับคู่ได้ระหว่างสองปี', locale=active_locale)}\n"
            f"{localized_text('- Inspect available movement evidence', '- ตรวจสอบหลักฐานการเปลี่ยนแปลงที่มีอยู่', locale=active_locale)}"
        )

    lead_packet = insight_packets[0]
    exploration_lines = build_exploration_questions(lead_packet, locale=active_locale)

    return (
        f"Headline:\n{build_executive_headline(lead_packet, locale=active_locale)}\n\n"
        f"Executive Summary:\n{build_executive_summary(lead_packet, locale=active_locale)}\n\n"
        f"Why It Matters:\n{build_organizational_significance(lead_packet, locale=active_locale)}\n\n"
        "Suggested Next Exploration:\n"
        f"{exploration_lines[0]}\n"
        f"{exploration_lines[1]}\n"
        f"{exploration_lines[2]}"
    )
