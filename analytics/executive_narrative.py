"""Structured evidence helpers for the executive narrative protocol."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from app import db
from app.models import DimDate, DimMeasure, FactHealthTrajectory
from analytics.organization_scope import trajectory_scope
from analytics.trajectory_archetypes import classify_archetype
from analytics.yoy_brief import load_snapshot_population
from app.health_dynamics.localization import localized_metric_label


NARRATIVE_PROTOCOL_VERSION = "1.3.0"
NARRATIVE_PROTOCOL_PATH = Path(__file__).resolve().parents[1] / "knowledge" / "reporting" / "executive-narrative-protocol.md"
HEALTH_THEME_MEASURES = {
    "metabolic_and_lipid_health": ("BMI", "Gluc", "HbA1c", "LDL", "TG"),
    "blood_pressure": ("BP",),
}


def load_narrative_protocol() -> str:
    """Load the allowlisted executive-writing guidance from the knowledge base."""
    try:
        document = NARRATIVE_PROTOCOL_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""
    parts = document.split("---", 2)
    return parts[2].strip() if len(parts) == 3 else document.strip()


def build_longitudinal_measure_summary(
    *, year: int, organization_key: int | None = None, measure_codes: list[str] | None = None
) -> dict:
    """Summarize multi-year archetypes for latest-year participants, by measure."""
    participants = load_snapshot_population(year, organization_key=organization_key)
    if not participants:
        return {"available": False, "through_year": year, "by_measure": {}}
    rows = (FactHealthTrajectory.query
        .join(DimDate, FactHealthTrajectory.to_date_key == DimDate.date_key)
        .join(DimMeasure, FactHealthTrajectory.measure_key == DimMeasure.measure_key)
        .filter(DimDate.checkup_year <= year, FactHealthTrajectory.person_key.in_(participants),
            trajectory_scope(organization_key))
        .filter(DimMeasure.measure_code.in_(measure_codes) if measure_codes else DimMeasure.measure_code.not_in({"Chol"}))
        .order_by(DimDate.checkup_date, FactHealthTrajectory.trajectory_key).all())
    groups = defaultdict(list)
    codes = dict(db.session.query(DimMeasure.measure_key, DimMeasure.measure_code).all())
    for row in rows:
        groups[(row.person_key, row.measure_key)].append(row)
    by_measure: dict[str, Counter] = defaultdict(Counter)
    for (_, measure_key), history in groups.items():
        archetype = classify_archetype(history)[0]
        if archetype != "Insufficient Data":
            by_measure[codes[measure_key]][archetype] += 1
    return {
        "available": bool(by_measure),
        "through_year": year,
        "population": "people with a checkup snapshot in the reporting year",
        "history_requirement": "at least three distinct checkup observations per person and measure",
        "by_measure": {code: dict(counts) for code, counts in by_measure.items()},
    }


def localize_exploration_suggestion(suggestion: str, findings: list[dict], *, locale: str) -> str:
    """Convert existing data-backed exploration labels into reader-facing text."""
    thai = locale == "th"
    lowered = suggestion.lower()
    if "compare departments" in lowered:
        return "เปรียบเทียบรูปแบบที่แย่ลงระหว่างส่วนงาน" if thai else "Compare worsening patterns across departments"
    if "data quality" in lowered:
        return "ทบทวนข้อจำกัดด้านคุณภาพและความครบถ้วนของข้อมูล" if thai else "Review data quality and coverage limitations"
    for finding in findings:
        code = finding["measure"]
        label = localized_metric_label(code, locale=locale)
        if code.lower() in lowered or label.lower() in lowered:
            return (f"ตรวจสอบแนวโน้มและผลที่ผิดปกติต่อเนื่องของ {label}" if thai else
                f"Review year-over-year and persistent findings for {label}")
    return "ทบทวนผลตรวจรายปีที่มีหลักฐานรองรับ" if thai else "Review the supported year-over-year findings"


def build_narrative_evidence(
    insight_packets: list[dict],
    *,
    previous_year: int,
    latest_year: int,
    demographic_context: dict,
    longitudinal_summary: dict,
    department_attention: list[dict] | None = None,
    suggested_explorations: list[str] | None = None,
    minimum_cell_size: int = 5,
    locale: str = "en",
) -> dict:
    """Expose analytical values and cohort descriptions without recalculating them."""
    long_term = longitudinal_summary.get("by_measure", {})
    findings = []
    for packet in insight_packets:
        evidence = packet.get("evidence", {})
        cohort_description = (f"people measured in both {previous_year} and {latest_year}" if locale != "th"
            else f"บุคคลที่มีผลตรวจตัวชี้วัดทั้งในปี {previous_year} และ {latest_year}")
        prevalence_population = ("the same matched people with a value in both years" if locale != "th"
            else "บุคคลกลุ่มเดิมที่มีผลตรวจตัวชี้วัดทั้งสองปี")
        findings.append({
            "measure": packet["metric"],
            "year_over_year_pattern": packet["pattern"],
            "matched_cohort": {
                "description": cohort_description,
                "n": evidence.get("paired_n"),
            },
            "paired_transitions_percent": {
                "remained_abnormal": evidence.get("persistent_abnormal_pct"),
                "moved_toward_higher_risk": evidence.get("deteriorating_pct"),
                "moved_toward_lower_risk": evidence.get("improving_pct"),
            },
            "matched_prevalence": {
                "previous_year": previous_year,
                "previous_percent": evidence.get("matched_previous_abnormal_pct"),
                "latest_year": latest_year,
                "latest_percent": evidence.get("matched_latest_abnormal_pct"),
                "change_percentage_points": evidence.get("matched_delta_percentage_points"),
                "population": prevalence_population,
            },
            "multi_year_patterns": long_term.get(packet["metric"], {}),
            "caveat": packet.get("caveat"),
        })
    priority_department = next((row for row in (department_attention or [])
        if row.get("paired_employee_count", 0) >= minimum_cell_size
        and (row.get("worsening_percent", 0) >= 20 or row.get("higher_risk_transition_percent", 0) >= 15)), None)
    if priority_department:
        department_signal = {
            "name": priority_department["department"],
            "basis": (("elevated worsening movement" if priority_department.get("worsening_percent", 0) >= 20
                else "elevated transitions toward higher-risk categories") if locale != "th" else
                ("การเปลี่ยนแปลงที่แย่ลงในระดับสูง" if priority_department.get("worsening_percent", 0) >= 20
                    else "การเปลี่ยนไปสู่กลุ่มเสี่ยงที่สูงขึ้นในระดับสูง")),
        }
    else:
        department_signal = None
    return {
        "protocol_version": NARRATIVE_PROTOCOL_VERSION,
        "protocol_document": load_narrative_protocol(),
        "reporting_year": latest_year,
        "comparison_year": previous_year,
        "findings": findings,
        "priority_measure": findings[0]["measure"] if findings else None,
        "priority_department": department_signal,
        "suggested_explorations": [localize_exploration_suggestion(item, findings, locale=locale)
            for item in (suggested_explorations or [])],
        "supported_themes": {
            theme: [measure for measure in measures if measure in {row["measure"] for row in findings}]
            for theme, measures in HEALTH_THEME_MEASURES.items()
            if any(measure in {row["measure"] for row in findings} for measure in measures)
        },
        "theme_guidance": (
            "Metabolic and lipid health is a broad communication theme for BMI, glucose, HbA1c, LDL cholesterol, and triglycerides; grouping them does not mean the same people share these findings."
            if locale != "th" else
            "สุขภาพด้านเมตาบอลิกและไขมันเป็นประเด็นสื่อสารร่วมของ BMI น้ำตาลในเลือด HbA1c, LDL และไตรกลีเซอไรด์ การจัดกลุ่มนี้ไม่ได้หมายความว่าบุคคลเดียวกันมีผลผิดปกติทุกตัว"
        ),
        "demographic_findings": demographic_context.get("findings", []),
        "demographic_population": (f"cross-sectional population with a health snapshot in {latest_year}" if locale != "th"
            else f"ประชากรที่มีผลตรวจสุขภาพในปี {latest_year} ซึ่งเป็นข้อมูลภาคตัดขวาง"),
        "demographic_note": demographic_context.get("interpretation_note"),
        "longitudinal_summary": {
            "through_year": longitudinal_summary.get("through_year"),
            "history_requirement": (longitudinal_summary.get("history_requirement") if locale != "th"
                else "ต้องมีผลตรวจอย่างน้อยสามครั้งที่แตกต่างกันต่อบุคคลและตัวชี้วัด" if longitudinal_summary.get("history_requirement") else None),
            "population": (longitudinal_summary.get("population") if locale != "th"
                else "บุคคลที่มีข้อมูลผลตรวจในปีที่รายงาน" if longitudinal_summary.get("population") else None),
        },
    }


def validate_narrative_shape(summary: str, *, locale: str = "en") -> tuple[bool, list[str]]:
    """Apply deterministic length and one-to-two paragraph shape requirements."""
    import re

    text = summary.strip()
    issues = []
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n|\n", text) if part.strip()]
    if not 1 <= len(paragraphs) <= 2:
        issues.append("Executive Perspective must contain one or two paragraphs.")
    words = re.findall(r"\b[\w%+.-]+\b", text, flags=re.UNICODE)
    if locale == "th":
        if not 260 <= len(text) <= 950:
            issues.append(f"Thai Executive Perspective must be approximately 260–950 characters; found {len(text)}.")
    elif not 85 <= len(words) <= 170:
        issues.append(f"Executive Perspective must contain 85–170 words; found {len(words)}.")
    sentences = [part for part in re.split(r"(?<=[.!?。！？])\s+", text) if part.strip()]
    if not 5 <= len(sentences) <= 8:
        issues.append(f"Executive Perspective must contain five to eight sentences; found {len(sentences)}.")
    if any(code in text.lower() for code in ("persistent_abnormal", "transition_probability")):
        issues.append("Executive Perspective contains an internal analytical label.")
    return not issues, issues


def validate_narrative_evidence(summary: str, evidence: dict) -> tuple[bool, list[str]]:
    """Reject numbers and directional language that cannot be tied to evidence."""
    import re

    issues = []
    numeric_tokens = re.findall(r"(?<![A-Za-z])\d+(?:,\d{3})*(?:\.\d+)?%?", summary)
    if len(numeric_tokens) > 9:
        issues.append("Executive Perspective contains too many numeric details; keep only a few decision-relevant statistics.")
    allowed = set()
    def add_number(value, target):
        if value is None:
            return
        raw = str(value).replace(",", "")
        target.add(raw)
        if isinstance(value, (int, float)):
            target.add(f"{float(value):g}")
            target.add(f"{float(value):.1f}")
            target.add(f"{float(value):.2f}")

    metric_numbers = {}
    for finding in evidence.get("findings", []):
        allowed_for_metric = set()
        for value in (
            finding["matched_cohort"].get("n"),
            *finding["paired_transitions_percent"].values(),
            finding["matched_prevalence"].get("previous_year"),
            finding["matched_prevalence"].get("previous_percent"),
            finding["matched_prevalence"].get("latest_year"),
            finding["matched_prevalence"].get("latest_percent"),
            finding["matched_prevalence"].get("change_percentage_points"),
        ):
            add_number(value, allowed_for_metric)
        metric_numbers[finding["measure"]] = allowed_for_metric
        allowed.update(allowed_for_metric)
    for comparison in evidence.get("demographic_findings", []):
        target = metric_numbers.setdefault(comparison.get("measure"), set())
        for key in ("higher_percent", "lower_percent", "difference_percentage_points", "higher_denominator", "lower_denominator"):
            add_number(comparison.get(key), target)
            add_number(comparison.get(key), allowed)
        for group_key in ("higher_group", "lower_group"):
            target.update(re.findall(r"\d+", str(comparison.get(group_key, ""))))
    sentences = [part for part in re.split(r"(?<=[.!?。！？])\s+", summary) if part.strip()]
    def mentions(sentence, measure):
        aliases = {
            "BMI": ("bmi", "ดัชนีมวลกาย"), "LDL": ("ldl", "ldl cholesterol"),
            "TG": ("tg", "triglyceride", "triglycerides", "ไตรกลีเซอไรด์"),
            "Gluc": ("glucose", "blood sugar", "น้ำตาลในเลือด", "กลูโคส"),
            "HbA1c": ("hba1c",), "BP": ("blood pressure", "bp", "ความดันโลหิต"),
            "HDL": ("hdl",),
        }.get(measure, (measure.lower(),))
        lowered_sentence = sentence.lower()
        return any(re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", lowered_sentence) for alias in aliases)

    for match in re.finditer(r"(?<![A-Za-z])\d+(?:,\d{3})*(?:\.\d+)?%?", summary):
        token = match.group().replace(",", "").rstrip("%")
        sentence = next((part for part in sentences if part.find(match.group()) >= 0), "")
        referenced = [measure for measure in metric_numbers if mentions(sentence, measure)]
        if len(referenced) > 1:
            issues.append("A numeric sentence combines multiple measures without a verified joint claim.")
            continue
        if not referenced:
            issues.append(f"Unsupported number {match.group()} is not attached to a measure-specific claim.")
            continue
        candidates = metric_numbers[referenced[0]]
        if token not in candidates:
            issues.append(f"Unsupported or mismatched number in Executive Perspective: {match.group()}.")
    for finding in evidence.get("findings", []):
        measure = finding["measure"]
        pattern = finding["year_over_year_pattern"]
        metric_sentences = [sentence.lower() for sentence in sentences if mentions(sentence, measure)]
        prevalence = finding["matched_prevalence"]
        for sentence in metric_sentences:
            matched_pair = re.search(r"from\s+([\d,]+(?:\.\d+)?)%.*?to\s+([\d,]+(?:\.\d+)?)%", sentence)
            if matched_pair and "prevalence" in sentence:
                before, after = (float(value.replace(",", "")) for value in matched_pair.groups())
                if before != prevalence.get("previous_percent") or after != prevalence.get("latest_percent"):
                    issues.append(f"{measure} prevalence values do not match the selected years.")
                if ("increased" in sentence or "rose" in sentence) and after <= before:
                    issues.append(f"{measure} prevalence direction is reversed.")
                if ("decreased" in sentence or "fell" in sentence) and after >= before:
                    issues.append(f"{measure} prevalence direction is reversed.")
            if "assessed in both years" in sentence or "measured in both years" in sentence:
                denominator = re.search(r"among\s+([\d,]+)\s+(?:people|employees)", sentence)
                if denominator and int(denominator.group(1).replace(",", "")) != finding["matched_cohort"].get("n"):
                    issues.append(f"{measure} matched-cohort denominator is incorrect.")
        if pattern == "deteriorating" and not any(any(term in sentence for term in ("worsening", "deteriorat", "less favorable", "higher-risk", "แย่ลง", "ทรุดลง", "ควรเฝ้าระวังมากขึ้น")) for sentence in metric_sentences):
            issues.append(f"Deteriorating {measure} finding is not described directionally.")
        if pattern == "improving" and not any(any(term in sentence for term in ("improv", "more favorable", "ดีขึ้น", "ดีขึ้น")) for sentence in metric_sentences):
            issues.append(f"Improving {measure} finding is not described directionally.")
    primary_measure = evidence.get("priority_measure") or (evidence.get("findings") or [{}])[0].get("measure")
    if primary_measure and not any(mentions(sentence, primary_measure) for sentence in sentences):
        issues.append("The leading health concern is not named.")
    primary_finding = next((row for row in evidence.get("findings", []) if row["measure"] == primary_measure), None)
    if primary_finding and primary_finding["year_over_year_pattern"] == "persistent_abnormal":
        primary_sentences = [sentence.lower() for sentence in sentences if mentions(sentence, primary_measure)]
        persistence_terms = ("persistent", "remained abnormal", "remains abnormal", "still abnormal", "ยังคงผิดปกติ", "ผิดปกติต่อเนื่อง")
        if not any(term in sentence for sentence in primary_sentences for term in persistence_terms):
            issues.append(f"The leading {primary_measure} concern is not described as persistent.")
    department = evidence.get("priority_department")
    department_claim_terms = ("shows the clearest signal", "elevated worsening", "priority department",
        "มีสัญญาณการเปลี่ยนแปลง", "มีสัญญาณความเสี่ยง", "ควรได้รับความสนใจ")
    if department:
        if department.get("name", "").lower() not in summary.lower():
            issues.append("The supported department requiring attention was omitted.")
    elif (re.search(r"\b(?:department|departments|unit|faculty|office)\b|ส่วนงาน", summary.lower())
        and any(term in summary.lower() for term in department_claim_terms)):
        issues.append("A department-specific risk claim is not supported by the supplied evidence.")
    final_sentence = sentences[-1].lower() if sentences else ""
    management_terms = ("prevention", "monitor", "promotion", "intervention", "program", "organization-wide", "participation", "assessment", "review",
        "compare", "explore", "investigate", "departmental", "ป้องกัน", "เฝ้าระวัง", "ส่งเสริม", "ติดตาม",
        "มาตรการ", "ทบทวน", "การตรวจ", "สำรวจ", "เปรียบเทียบ", "วิเคราะห์")
    if not any(term in final_sentence for term in management_terms):
        issues.append("Executive Perspective must close with a proportionate organizational implication.")
    longitudinal_patterns = evidence.get("longitudinal_by_measure", {})
    if any(any(count for count in patterns.values()) for patterns in longitudinal_patterns.values()):
        longitudinal_terms = ("multi-year", "long-term", "chronic", "emerging", "stable", "หลายปี", "ระยะยาว", "เรื้อรัง", "เกิดใหม่", "คงที่")
        if not any(term in summary.lower() for term in longitudinal_terms):
            issues.append("Available multi-year patterns were omitted from the Executive Perspective.")
    return not issues, issues


def build_deterministic_perspective(evidence: dict, *, locale: str = "en") -> str:
    """Turn verified patterns into a short leadership takeaway and next step."""
    findings = evidence.get("findings", [])
    thai = locale == "th"
    if not findings:
        if thai:
            return ("ข้อมูลที่มีอยู่ยังไม่ชี้ประเด็นสุขภาพกำลังคนที่ควรจัดลำดับเป็นพิเศษ. "
                "ควรส่งเสริมการป้องกันสุขภาพโดยรวมและเพิ่มการตรวจซ้ำเพื่อให้เห็นแนวโน้มรายปีและระยะยาวชัดขึ้น. "
                "เมื่อมีข้อมูลที่เปรียบเทียบกันได้มากขึ้น ผู้นำจึงทบทวนและกำหนดจุดเน้นได้เหมาะสม")
        return ("Current evidence does not yet identify a clear workforce health priority. "
            "Maintain broad prevention efforts and improve repeat assessment coverage so annual and longer-term patterns become clearer. "
            "Review priorities when more comparable results are available.")

    labels = {row["measure"]: localized_metric_label(row["measure"], locale=locale) for row in findings}
    if not thai:
        labels["TG"] = "triglyceride levels"
        labels["Gluc"] = "glucose"
    persistent = [labels[row["measure"]] for row in findings if row["year_over_year_pattern"] == "persistent_abnormal"]
    deteriorating = [labels[row["measure"]] for row in findings if row["year_over_year_pattern"] == "deteriorating"]
    improving = [labels[row["measure"]] for row in findings if row["year_over_year_pattern"] == "improving"]
    mixed = [labels[row["measure"]] for row in findings if row["year_over_year_pattern"] == "mixed"]

    def join(items):
        if len(items) < 2:
            return items[0] if items else ""
        conjunction = " และ " if thai else " and "
        return ", ".join(items[:-1]) + conjunction + items[-1]

    priority = findings[0]
    priority_label = labels[priority["measure"]]
    priority_pattern = priority["year_over_year_pattern"]
    if thai:
        primary_description = {
            "persistent_abnormal": f"{priority_label} ที่ยังคงผิดปกติ",
            "deteriorating": f"แนวโน้ม {priority_label} ที่แย่ลง",
            "improving": f"แนวโน้ม {priority_label} ที่ดีขึ้น",
            "mixed": f"รูปแบบ {priority_label} ที่ยังไม่ชัดเจน",
        }.get(priority_pattern, f"ประเด็น {priority_label}")
        additional = []
        if persistent:
            additional.append(f"ความผิดปกติต่อเนื่องของ {join(persistent)}")
        if deteriorating:
            additional.append(f"การเปลี่ยนแปลงที่ควรเฝ้าระวังใน {join(deteriorating)}")
        if improving:
            additional.append(f"สัญญาณที่ดีขึ้นของ {join(improving)}")
        if mixed:
            additional.append(f"รูปแบบรายปีที่ยังไม่ชัดเจนของ {join(mixed)}")
        additional = [item for item in additional if priority_label not in item]
        lead_prefix = ("ปีนี้ ความเสี่ยงสุขภาพที่สำคัญที่สุดคือ" if priority_pattern in ("persistent_abnormal", "deteriorating")
            else "ปีนี้ สัญญาณสุขภาพที่เด่นที่สุดคือ")
        lead = f"{lead_prefix} {primary_description}"
        if additional:
            lead += " ขณะที่ " + " และ ".join(additional)
        department = evidence.get("priority_department")
        if department:
            lead += f"; ส่วนงาน {department['name']} มีสัญญาณการเปลี่ยนแปลงที่ควรเฝ้าระวังเด่นชัด"
        lead += "."

    else:
        primary_description = {
            "persistent_abnormal": f"persistent abnormality in {priority_label}",
            "deteriorating": f"deterioration in {priority_label}",
            "improving": f"improvement in {priority_label}",
            "mixed": f"mixed year-over-year movement in {priority_label}",
        }.get(priority_pattern, f"a health concern related to {priority_label}")
        additional = []
        if persistent:
            additional.append(f"persistent abnormality in {join(persistent)}")
        if deteriorating:
            additional.append(f"deterioration in {join(deteriorating)}")
        if improving:
            additional.append(f"improvement in {join(improving)}")
        if mixed:
            additional.append(f"mixed annual patterns in {join(mixed)}")
        additional = [item for item in additional if priority_label not in item]
        lead_prefix = ("This year, the most important health risk is" if priority_pattern in ("persistent_abnormal", "deteriorating")
            else "This year, the clearest health signal is")
        lead = f"{lead_prefix} {primary_description}"
        if additional:
            lead += ", while year-over-year findings also show " + " and ".join(additional)
        department = evidence.get("priority_department")
        if department:
            lead += f"; {department['name']} shows the clearest signal of worsening movement"
        lead += "."

    interpretation = (
        " รูปแบบรายปีนี้บ่งชี้ประเด็นที่ควรจัดการต่อเนื่อง ไม่ใช่สัญญาณที่เกิดขึ้นชั่วคราว."
        if thai else
        " This annual pattern calls for sustained attention rather than a one-time response. It helps distinguish ongoing burden from short-term movement."
    )

    chronic = [labels[measure] for measure, patterns in evidence.get("longitudinal_by_measure", {}).items()
        if patterns.get("Chronic High Risk") and measure in labels]
    emerging = [labels[measure] for measure, patterns in evidence.get("longitudinal_by_measure", {}).items()
        if (patterns.get("Emerging Risk") or patterns.get("Progressive Deterioration")) and measure in labels]
    stable = [labels[measure] for measure, patterns in evidence.get("longitudinal_by_measure", {}).items()
        if patterns.get("Stable Healthy") and measure in labels]
    improving_chronic = [labels[row["measure"]] for row in findings
        if row["year_over_year_pattern"] == "improving"
        and evidence.get("longitudinal_by_measure", {}).get(row["measure"], {}).get("Chronic High Risk")]
    deteriorating_stable = [labels[row["measure"]] for row in findings
        if row["year_over_year_pattern"] == "deteriorating"
        and evidence.get("longitudinal_by_measure", {}).get(row["measure"], {}).get("Stable Healthy")]

    if thai:
        trajectory_parts = []
        if chronic:
            trajectory_parts.append(f"ความเสี่ยงเรื้อรังของ {join(chronic)}")
        if emerging:
            trajectory_parts.append(f"สัญญาณความเสี่ยงที่เริ่มปรากฏของ {join(emerging)}")
        if stable:
            trajectory_parts.append(f"รูปแบบสุขภาพที่คงที่ของ {join(stable)}")
        trajectory = ("ประวัติระยะยาวยืนยัน" + " และ ".join(trajectory_parts)
            if trajectory_parts else "หลักฐานระยะยาวยังไม่เพียงพอที่จะยืนยันความเสี่ยงเรื้อรังในตัวชี้วัดหลัก")
        if improving_chronic:
            trajectory += f" แม้ {join(improving_chronic)} ดีขึ้นในปีล่าสุดแต่ยังมีรูปแบบเรื้อรัง"
        if deteriorating_stable:
            trajectory += f" ส่วน {join(deteriorating_stable)} ควรติดตามว่าการเปลี่ยนแปลงล่าสุดจะต่อเนื่องหรือไม่"
        trajectory += "."
        priority = deteriorating or emerging
        maintain = persistent or chronic
        next_explorations = evidence.get("suggested_explorations", [])
        if department:
            exploration = next_explorations[0] if next_explorations else f"ทบทวนผลของ {join(priority or maintain or list(labels.values()))}"
            action = f"ขั้นต่อไปควรติดตามส่วนงาน {department['name']} และ{exploration}"
        elif next_explorations:
            action = f"ขั้นต่อไปควร{next_explorations[0]} และประเมินประเด็นหลักอีกครั้งในการทบทวนรอบถัดไป"
        else:
            action = f"ขั้นต่อไปควรติดตาม {join(priority or maintain or improving or mixed or list(labels.values()))} และทบทวนแนวโน้มในการตรวจรอบถัดไป"
        action += "."
        boundary = "ข้อค้นพบเหล่านี้เป็นสัญญาณระดับประชากร ไม่ได้ยืนยันว่าความเสี่ยงเกิดร่วมในบุคคลเดียวกัน."
    else:
        trajectory_parts = []
        if chronic:
            trajectory_parts.append(f"sustained risk in {join(chronic)}")
        if emerging:
            trajectory_parts.append(f"emerging risk in {join(emerging)}")
        if stable:
            trajectory_parts.append(f"a stable healthy pattern for {join(stable)}")
        trajectory = ("Long-term histories reinforce " + " and ".join(trajectory_parts)
            if trajectory_parts else "Long-term evidence is insufficient to confirm chronic risk in the highlighted measures")
        if improving_chronic:
            trajectory += f", despite recent improvement in {join(improving_chronic)}"
        if deteriorating_stable:
            trajectory += f"; confirm whether the recent decline in {join(deteriorating_stable)} continues"
        trajectory += "."
        priority = deteriorating or emerging
        maintain = persistent or chronic
        next_explorations = evidence.get("suggested_explorations", [])
        if department:
            exploration = next_explorations[0].lower() if next_explorations else f"review findings for {join(priority or maintain or list(labels.values()))}"
            action = f"Next, focus follow-up on {department['name']} and {exploration}"
        elif next_explorations:
            action = f"Next, {next_explorations[0].lower()} and reassess the leading concern at the next review"
        else:
            action = f"Next, monitor {join(priority or maintain or improving or mixed or list(labels.values()))} and reassess when comparable results are available"
        action += "."
        boundary = "These are workforce-level signals and do not show that the findings occur together in the same people."

    priority_finding = next((row for row in findings if row["measure"] == findings[0]["measure"]), None)
    numeric_context = ""
    if priority_finding:
        prevalence = priority_finding["matched_prevalence"]
        before, after = prevalence.get("previous_percent"), prevalence.get("latest_percent")
        before_year, after_year = prevalence.get("previous_year"), prevalence.get("latest_year")
        matched_n = priority_finding["matched_cohort"].get("n")
        if all(value is not None for value in (before, after, before_year, after_year)):
            before_text, after_text = f"{before:g}", f"{after:g}"
            cohort_text = f"{matched_n} employees assessed in both years" if matched_n is not None else "the same employees assessed in both years"
            thai_cohort_text = f"กลุ่มเดิม {matched_n} คนที่มีผลตรวจทั้งสองปี" if matched_n is not None else "บุคลากรกลุ่มเดิมที่มีผลตรวจทั้งสองปี"
            numeric_context = (
                f" ใน{thai_cohort_text} สัดส่วนผลผิดปกติของ {priority_label} เปลี่ยนจาก {before_text}% ในปี {before_year} เป็น {after_text}% ในปี {after_year}."
                if thai else
                f" Among {cohort_text}, abnormal-result prevalence for {priority_label} changed from {before_text}% in {before_year} to {after_text}% in {after_year}."
            )
    return f"{lead}{numeric_context}{interpretation} {trajectory}\n\n{boundary} {action}"
