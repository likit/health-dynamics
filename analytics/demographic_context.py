"""Privacy-aware, descriptive health summaries by age and gender."""
from collections import defaultdict

from app import db
from app.models import DimDate, DimPerson, FactPersonCheckupSnapshot
from analytics.organization_scope import snapshot_scope
from analytics.risk_rules import classify_status
from analytics.yoy_brief import load_year_measure_maps


AGE_BANDS = (
    ("Under 30", "อายุต่ำกว่า 30 ปี", lambda age: age < 30),
    ("30–39", "30–39 ปี", lambda age: 30 <= age < 40),
    ("40–49", "40–49 ปี", lambda age: 40 <= age < 50),
    ("50+", "50 ปีขึ้นไป", lambda age: age >= 50),
)
GENDER_LABELS = {"1": ("Male", "ชาย"), "2": ("Female", "หญิง")}
HEALTH_MEASURES = ("BMI", "Gluc", "LDL", "TG", "HDL")


def build_demographic_health_context(*, year, organization_key=None, locale="en", minimum_cell_size=5, measure_codes=None):
    """Return only aggregate subgroup differences with adequate denominators."""
    if year is None:
        return {"available": False, "findings": []}

    rows = (db.session.query(FactPersonCheckupSnapshot.person_key, FactPersonCheckupSnapshot.age,
            DimPerson.gender)
        .join(DimDate, FactPersonCheckupSnapshot.date_key == DimDate.date_key)
        .join(DimPerson, DimPerson.person_key == FactPersonCheckupSnapshot.person_key)
        .filter(DimDate.checkup_year == year, snapshot_scope(organization_key))
        .order_by(DimDate.checkup_date.desc(), FactPersonCheckupSnapshot.snapshot_key.desc()).all())
    population = {}
    for person_key, age, gender in rows:
        population.setdefault(person_key, (age, (gender or "").strip()))

    groups = {"age_group": defaultdict(set), "gender": defaultdict(set)}
    for person_key, (age, gender_code) in population.items():
        if age is not None and age > 0:
            for english, thai, matches in AGE_BANDS:
                if matches(age):
                    groups["age_group"][thai if locale == "th" else english].add(person_key)
                    break
        gender_english, gender_thai = GENDER_LABELS.get(gender_code, (None, None))
        if gender_english:
            groups["gender"][gender_thai if locale == "th" else gender_english].add(person_key)

    measure_maps = load_year_measure_maps(year, organization_key=organization_key)
    findings = []
    suppressed_groups = False
    eligible_comparisons = 0
    measures = tuple(measure_codes) if measure_codes is not None else HEALTH_MEASURES
    for dimension, category_groups in groups.items():
        for measure in measures:
            values = measure_maps.get(measure, {})
            group_rates = []
            for label, members in category_groups.items():
                eligible = [(person_key, values[person_key]) for person_key in members
                    if person_key in values and values[person_key] is not None]
                if len(eligible) < minimum_cell_size:
                    suppressed_groups = True
                    continue
                abnormal = sum(classify_status(measure, value) == "abnormal" for _, value in eligible)
                if abnormal < minimum_cell_size or len(eligible) - abnormal < minimum_cell_size:
                    suppressed_groups = True
                    continue
                group_rates.append(dict(label=label, abnormal_count=abnormal,
                    denominator=len(eligible), abnormal_percent=round(100 * abnormal / len(eligible), 1)))
            if len(group_rates) < 2:
                continue
            eligible_comparisons += 1
            lowest = min(group_rates, key=lambda group: (group["abnormal_percent"], group["label"]))
            highest = max(group_rates, key=lambda group: (group["abnormal_percent"], group["label"]))
            gap = round(highest["abnormal_percent"] - lowest["abnormal_percent"], 1)
            if gap < 10 or highest["label"] == lowest["label"]:
                continue
            findings.append(dict(dimension=dimension, measure=measure,
                higher_group=highest["label"], higher_percent=highest["abnormal_percent"],
                higher_abnormal_count=highest["abnormal_count"], higher_denominator=highest["denominator"],
                lower_group=lowest["label"], lower_percent=lowest["abnormal_percent"],
                lower_abnormal_count=lowest["abnormal_count"], lower_denominator=lowest["denominator"],
                difference_percentage_points=gap))

    findings.sort(key=lambda item: (-item["difference_percentage_points"], item["measure"], item["dimension"]))
    return {"available": bool(population), "year": year, "findings": findings[:3],
        "minimum_cell_size": minimum_cell_size, "suppressed_groups": suppressed_groups,
        "eligible_comparisons": eligible_comparisons,
        "interpretation_note": "Descriptive comparisons only; not adjusted for other factors and not evidence of cause."}


def approved_demographic_claims(context, *, locale="en"):
    if not context or not context.get("available"):
        return []
    labels = {"BMI": "BMI", "Gluc": "glucose", "LDL": "LDL cholesterol", "TG": "triglycerides", "HDL": "HDL cholesterol"}
    thai_labels = {"BMI": "BMI", "Gluc": "น้ำตาลในเลือด", "LDL": "LDL", "TG": "ไตรกลีเซอไรด์", "HDL": "HDL"}
    claims = []
    for item in context["findings"]:
        measure = thai_labels.get(item["measure"], item["measure"]) if locale == "th" else labels.get(item["measure"], item["measure"])
        if locale == "th":
            text = (f"ผล {measure} ที่ผิดปกติพบ {item['higher_percent']:.1f}% ในกลุ่ม{item['dimension'] == 'gender' and 'เพศ' or 'อายุ'}"
                f" {item['higher_group']} เทียบกับ {item['lower_percent']:.1f}% ในกลุ่ม {item['lower_group']} "
                f"({item['higher_denominator']} และ {item['lower_denominator']} คนตามลำดับ)")
        else:
            if item["dimension"] == "gender":
                higher_group = f"{item['higher_group']} employees"
                lower_group = f"{item['lower_group']} employees"
            else:
                def age_group_phrase(label, *, subject=False):
                    normalized = str(label).strip()
                    if normalized.lower().startswith("under "):
                        phrase = normalized.lower()
                        return f"employees {phrase}" if subject else f"those {phrase}"
                    return f"employees aged {normalized}" if subject else f"those aged {normalized}"
                higher_group = age_group_phrase(item["higher_group"], subject=True)
                lower_group = age_group_phrase(item["lower_group"])
            text = (f"Abnormal {measure} results were {item['higher_percent']:.1f}% among {higher_group} "
                f"and {item['lower_percent']:.1f}% among {lower_group} "
                f"(n={item['higher_denominator']} and n={item['lower_denominator']}, respectively).")
        claims.append(text)
    if not claims:
        if context.get("suppressed_groups"):
            claims.append("การเปรียบเทียบกลุ่มอายุและเพศมีข้อจำกัด เนื่องจากมีการซ่อนกลุ่มขนาดเล็ก" if locale == "th"
                else "Age and gender comparisons were limited because small health-result groups were suppressed.")
        elif context.get("eligible_comparisons"):
            claims.append("ไม่พบความแตกต่างระหว่างกลุ่มอายุหรือเพศตั้งแต่ 10 จุดเปอร์เซ็นต์ขึ้นไปในตัวชี้วัดที่ประเมิน" if locale == "th"
                else "No age or gender difference of 10 percentage points or more was found among the indicators reviewed.")
        else:
            claims.append("ข้อมูลยังไม่เพียงพอสำหรับเปรียบเทียบผลสุขภาพระหว่างกลุ่มอายุและเพศ" if locale == "th"
                else "There was not enough eligible data to compare health results across age and gender groups.")
    return claims
