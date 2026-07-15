from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from flask import g, request, url_for

DEFAULT_LOCALE = "en"
SUPPORTED_LOCALES = ("en", "th")
LOCALE_COOKIE_NAME = "health_dynamics_locale"
LOCALE_LABELS = {
    "en": "English",
    "th": "ไทย",
}

TRANSLATIONS: dict[str, dict[str, Any]] = {
    "en": {
        "base": {
            "nav": {
                "home": "Home",
                "dashboard": "Dashboard",
                "forecast": "Forecast",
                "data_quality": "Data Quality",
                "executive_summary": "Executive Summary",
                "persons": "Persons",
            },
            "language": {
                "label": "Language",
                "switch_to": {
                    "en": "English",
                    "th": "Thai",
                },
            },
        },
        "dashboard": {
            "page_kicker": "Population Health Decision Dashboard",
            "page_title": "Health Dynamics",
            "intro": (
                "Instead of asking users to interpret dozens of charts, Health Dynamics begins by briefing "
                "decision makers on what changed in the population and what deserves attention."
            ),
            "brief": {
                "section_kicker": "Executive Brief",
                "section_title": "Population Health Executive Brief",
                "headline": "Headline",
                "saved_prefix": "Saved brief for {year}.",
                "matched_people": "Matched People",
                "latest_person_count": "Latest Person Count",
                "previous_person_count": "Previous Person Count",
                "executive_summary": "Executive Summary",
                "why_it_matters": "Why It Matters",
                "recommended_next_exploration": "Recommended Next Exploration",
                "regenerate": "Regenerate Executive Brief",
                "generated_via": "Generated via {model}.",
                "status": "Status",
                "no_data": (
                    "Year-over-year briefing requires at least two checkup years. "
                    "Current dashboard shows available cross-sectional results."
                ),
            },
            "ask_ai": {
                "kicker": "Ask Health Dynamics",
                "title": "Your Population Health Analyst",
                "description": "Ask what changed, why it matters, and what management should explore next.",
                "questions": {
                    "changed": "What changed this year?",
                    "departments": "Which departments need attention?",
                    "risks": "What are the biggest health risks?",
                    "next": "What should management explore next?",
                },
                "question_label": "Question",
                "placeholder": "Ask about what changed, why it matters, and what management should explore next.",
                "button": "Ask",
                "empty_question": "Please enter a question.",
                "sql_not_supported": "Ask about dashboard findings or population trends. Direct SQL or database-query requests are not supported.",
                "generating": "Generating answer...",
                "generated": "Generated with {model}",
                "disclaimer": (
                    "AI-generated interpretation is for population health decision support only and is not medical diagnosis or treatment advice."
                ),
            },
            "recommendation": {
                "kicker": "Recommended Exploration",
                "title": "Recommended Exploration Buttons",
            },
            "data_quality": {
                "kicker": "Data Quality",
                "title": "Data Quality",
                "description": (
                    "These checks show whether missingness, invalid values, or limited transition data may affect interpretation."
                ),
                "total_checks": "Total Checks",
                "warning_checks": "Warning Checks",
                "high_risk_checks": "High-Risk Checks",
                "open_page": "Open Data Quality Page",
            },
            "table_search": {
                "people": "Filter people:",
                "departments": "Filter departments:",
                "measures": "Filter measures:",
                "priorities": "Filter priorities:",
            },
            "status": {
                "regenerating": "Regenerating...",
                "exploring": "Exploring...",
                "exploration_completed": "Exploration completed.",
                "exploration_completed_at": "Exploration completed at {generated_at}",
                "llm_unavailable": "LLM service unavailable. Please start Ollama and try again.",
                "exploration_failed": "Exploration request failed.",
                "question_required": "Please enter a question.",
            },
            "fallback": {
                "ask_answer_missing": "The dashboard does not contain enough information.",
            },
        },
        "explore": {
            "page_kicker": "Executive Exploration",
            "page_title": "Exploration",
            "brief_kicker": "Exploration Brief",
            "brief_title": "Exploration Brief",
            "key_finding": "Key Finding",
            "interpretation": "Interpretation",
            "suggested_next_investigation": "Suggested Next Investigation",
            "no_brief": "The dashboard does not contain enough information to generate an Exploration Brief for this view.",
            "summary": {
                "persistent": "Top Persistent Abnormal Group",
                "deteriorating": "Top Deteriorating Group",
                "total_matched": "Total Matched Employees",
            },
            "grouped_results": "Grouped Results",
            "back_to_dashboard": "Back to Dashboard",
            "matched_employees": "Matched Employees",
            "persistent_abnormal_pct": "Persistent Abnormal %",
            "deteriorating_pct": "Deteriorating %",
            "improving_pct": "Improving %",
            "year_pair": "Year pair: {previous_year} to {year}",
            "focus": "Focus: {pattern}",
            "no_data": "The dashboard does not contain enough information to perform this exploration.",
        },
    },
    "th": {
        "base": {
            "nav": {
                "home": "หน้าแรก",
                "dashboard": "แดชบอร์ด",
                "forecast": "พยากรณ์",
                "data_quality": "คุณภาพข้อมูล",
                "executive_summary": "สรุปผู้บริหาร",
                "persons": "รายชื่อบุคคล",
            },
            "language": {
                "label": "ภาษา",
                "switch_to": {
                    "en": "English",
                    "th": "ไทย",
                },
            },
        },
        "dashboard": {
            "page_kicker": "แดชบอร์ดการตัดสินใจด้านสุขภาพประชากร",
            "page_title": "Health Dynamics",
            "intro": (
                "แทนที่จะให้ผู้ใช้ตีความกราฟจำนวนมาก Health Dynamics เริ่มต้นด้วยการสรุปให้ผู้ตัดสินใจทราบว่าประชากรเปลี่ยนไปอย่างไรและควรให้ความสนใจเรื่องใด"
            ),
            "brief": {
                "section_kicker": "สรุปผู้บริหาร",
                "section_title": "สรุปผู้บริหารด้านสุขภาพประชากร",
                "headline": "หัวข้อหลัก",
                "saved_prefix": "สรุปที่บันทึกไว้สำหรับปี {year}",
                "matched_people": "คนที่จับคู่ได้",
                "latest_person_count": "จำนวนคนล่าสุด",
                "previous_person_count": "จำนวนคนก่อนหน้า",
                "executive_summary": "สรุปผู้บริหาร",
                "why_it_matters": "เหตุผลสำคัญ",
                "recommended_next_exploration": "การสำรวจถัดไป",
                "regenerate": "สร้างสรุปใหม่",
                "generated_via": "สร้างผ่าน {model}",
                "status": "สถานะ",
                "no_data": (
                    "การสรุปแบบเปรียบเทียบรายปีต้องมีข้อมูลอย่างน้อยสองปี "
                    "แดชบอร์ดปัจจุบันแสดงผลลัพธ์แบบภาพรวมรายปีที่มีอยู่"
                ),
            },
            "ask_ai": {
                "kicker": "ถาม Health Dynamics",
                "title": "นักวิเคราะห์สุขภาพประชากรของคุณ",
                "description": "ถามว่าอะไรเปลี่ยนไป ทำไมจึงสำคัญ และผู้บริหารควรสำรวจอะไรต่อไป",
                "questions": {
                    "changed": "ปีนี้มีอะไรเปลี่ยนไป?",
                    "departments": "แผนกใดควรได้รับความสนใจ?",
                    "risks": "ความเสี่ยงด้านสุขภาพที่สำคัญที่สุดคืออะไร?",
                    "next": "ผู้บริหารควรสำรวจอะไรต่อไป?",
                },
                "question_label": "คำถาม",
                "placeholder": "ถามเกี่ยวกับสิ่งที่เปลี่ยนไป เหตุผลที่สำคัญ และสิ่งที่ผู้บริหารควรสำรวจต่อไป",
                "button": "ถาม",
                "empty_question": "กรุณาพิมพ์คำถาม",
                "sql_not_supported": "กรุณาถามเกี่ยวกับผลลัพธ์ของแดชบอร์ดหรือแนวโน้มของประชากร ไม่รองรับคำขอ SQL หรือการดึงข้อมูลจากฐานข้อมูลโดยตรง",
                "generating": "กำลังสร้างคำตอบ...",
                "generated": "สร้างด้วย {model}",
                "disclaimer": (
                    "การตีความด้วย AI ใช้เพื่อสนับสนุนการตัดสินใจด้านสุขภาพประชากรเท่านั้น ไม่ใช่การวินิจฉัยหรือการรักษาทางการแพทย์"
                ),
            },
            "recommendation": {
                "kicker": "การสำรวจที่แนะนำ",
                "title": "ปุ่มสำรวจที่แนะนำ",
            },
            "data_quality": {
                "kicker": "คุณภาพข้อมูล",
                "title": "คุณภาพข้อมูล",
                "description": "การตรวจสอบเหล่านี้แสดงว่าข้อมูลหาย ค่าผิดปกติ หรือข้อมูลการเปลี่ยนผ่านที่จำกัดอาจส่งผลต่อการตีความหรือไม่",
                "total_checks": "จำนวนการตรวจทั้งหมด",
                "warning_checks": "จำนวนการตรวจที่ต้องระวัง",
                "high_risk_checks": "จำนวนการตรวจที่มีความเสี่ยงสูง",
                "open_page": "เปิดหน้าคุณภาพข้อมูล",
            },
            "table_search": {
                "people": "กรองรายชื่อบุคคล:",
                "departments": "กรองแผนก:",
                "measures": "กรองตัวชี้วัด:",
                "priorities": "กรองลำดับความสำคัญ:",
            },
            "status": {
                "regenerating": "กำลังสร้างใหม่...",
                "exploring": "กำลังสำรวจ...",
                "exploration_completed": "สำรวจเสร็จสิ้น",
                "exploration_completed_at": "สำรวจเสร็จสิ้นเมื่อ {generated_at}",
                "llm_unavailable": "บริการ LLM ใช้งานไม่ได้ กรุณาเริ่ม Ollama แล้วลองอีกครั้ง",
                "exploration_failed": "การส่งคำขอสำรวจล้มเหลว",
                "question_required": "กรุณาพิมพ์คำถาม",
            },
            "fallback": {
                "ask_answer_missing": "แดชบอร์ดไม่มีข้อมูลเพียงพอ",
            },
        },
        "explore": {
            "page_kicker": "การสำรวจเชิงผู้บริหาร",
            "page_title": "การสำรวจ",
            "brief_kicker": "สรุปการสำรวจ",
            "brief_title": "สรุปการสำรวจ",
            "key_finding": "ประเด็นสำคัญ",
            "interpretation": "การตีความ",
            "suggested_next_investigation": "สิ่งที่ควรตรวจสอบต่อไป",
            "no_brief": "แดชบอร์ดไม่มีข้อมูลเพียงพอที่จะสร้างสรุปการสำรวจสำหรับมุมมองนี้",
            "summary": {
                "persistent": "กลุ่มที่มีความผิดปกติต่อเนื่องสูงสุด",
                "deteriorating": "กลุ่มที่ทรุดลงสูงสุด",
                "total_matched": "จำนวนพนักงานที่จับคู่ได้ทั้งหมด",
            },
            "grouped_results": "ผลลัพธ์แบบกลุ่ม",
            "back_to_dashboard": "กลับไปแดชบอร์ด",
            "matched_employees": "พนักงานที่จับคู่ได้",
            "persistent_abnormal_pct": "เปอร์เซ็นต์ความผิดปกติต่อเนื่อง",
            "deteriorating_pct": "เปอร์เซ็นต์ที่ทรุดลง",
            "improving_pct": "เปอร์เซ็นต์ที่ดีขึ้น",
            "year_pair": "ช่วงปี: {previous_year} ถึง {year}",
            "focus": "โฟกัส: {pattern}",
            "no_data": "แดชบอร์ดไม่มีข้อมูลเพียงพอที่จะทำการสำรวจนี้",
        },
    },
}


def normalize_locale(locale: str | None) -> str:
    if not locale:
        return DEFAULT_LOCALE
    candidate = locale.strip().lower()
    if candidate in SUPPORTED_LOCALES:
        return candidate
    return DEFAULT_LOCALE


def get_current_locale() -> str:
    locale = getattr(g, "current_locale", None)
    if locale:
        return normalize_locale(locale)
    return DEFAULT_LOCALE


def _lookup(mapping: Mapping[str, Any], key: str) -> Any:
    value: Any = mapping
    for part in key.split("."):
        if not isinstance(value, Mapping) or part not in value:
            raise KeyError(key)
        value = value[part]
    return value


def translate(key: str, *, locale: str | None = None, **values: Any) -> str:
    active_locale = normalize_locale(locale or get_current_locale())
    try:
        value = _lookup(TRANSLATIONS[active_locale], key)
    except KeyError:
        if active_locale != DEFAULT_LOCALE:
            value = _lookup(TRANSLATIONS[DEFAULT_LOCALE], key)
        else:
            return key

    if isinstance(value, str):
        return value.format(**values) if values else value
    return str(value)


def localized_text(english: str, thai: str, *, locale: str | None = None) -> str:
    return thai if normalize_locale(locale or get_current_locale()) == "th" else english


def localized_metric_label(metric: str, *, locale: str | None = None) -> str:
    metric_labels = {
        "en": {
            "LDL": "LDL",
            "Gluc": "Glucose",
            "HbA1c": "HbA1c",
            "BMI": "BMI",
            "TG": "Triglyceride",
            "BP": "Blood Pressure",
        },
        "th": {
            "LDL": "LDL",
            "Gluc": "กลูโคส",
            "HbA1c": "HbA1c",
            "BMI": "BMI",
            "TG": "ไตรกลีเซอไรด์",
            "BP": "ความดันโลหิต",
        },
    }
    active_locale = normalize_locale(locale or get_current_locale())
    return metric_labels.get(active_locale, metric_labels[DEFAULT_LOCALE]).get(metric, metric)


def localized_drilldown_label(drilldown: str, *, locale: str | None = None) -> str:
    drilldown_labels = {
        "en": {
            "department": "Department",
            "age_group": "Age Group",
            "sex": "Sex",
        },
        "th": {
            "department": "แผนก",
            "age_group": "กลุ่มอายุ",
            "sex": "เพศ",
        },
    }
    active_locale = normalize_locale(locale or get_current_locale())
    return drilldown_labels.get(active_locale, drilldown_labels[DEFAULT_LOCALE]).get(
        drilldown, drilldown.replace("_", " ").title()
    )


def localized_pattern_label(pattern: str | None, *, locale: str | None = None) -> str:
    if not pattern:
        return "All Patterns" if normalize_locale(locale or get_current_locale()) == "en" else "ทุกรูปแบบ"
    labels = {
        "en": {
            "persistent_abnormal": "Persistent Abnormal",
            "deteriorating": "Deteriorating",
            "improving": "Improving",
            "mixed": "Mixed",
        },
        "th": {
            "persistent_abnormal": "ความผิดปกติต่อเนื่อง",
            "deteriorating": "ทรุดลง",
            "improving": "ดีขึ้น",
            "mixed": "ผสมผสาน",
        },
    }
    active_locale = normalize_locale(locale or get_current_locale())
    return labels.get(active_locale, labels[DEFAULT_LOCALE]).get(pattern, pattern.replace("_", " ").title())


def build_base_copy(*, locale: str | None = None) -> dict[str, str]:
    active_locale = normalize_locale(locale or get_current_locale())
    return {
        "nav_home": translate("base.nav.home", locale=active_locale),
        "nav_dashboard": translate("base.nav.dashboard", locale=active_locale),
        "nav_forecast": translate("base.nav.forecast", locale=active_locale),
        "nav_data_quality": translate("base.nav.data_quality", locale=active_locale),
        "nav_executive_summary": translate("base.nav.executive_summary", locale=active_locale),
        "nav_persons": translate("base.nav.persons", locale=active_locale),
        "language_label": translate("base.language.label", locale=active_locale),
        "language_en": translate("base.language.switch_to.en", locale=active_locale),
        "language_th": translate("base.language.switch_to.th", locale=active_locale),
    }


def build_dashboard_copy(*, locale: str | None = None) -> dict[str, Any]:
    active_locale = normalize_locale(locale or get_current_locale())
    return {
        "page_kicker": translate("dashboard.page_kicker", locale=active_locale),
        "page_title": translate("dashboard.page_title", locale=active_locale),
        "intro": translate("dashboard.intro", locale=active_locale),
        "brief": {
            "section_kicker": translate("dashboard.brief.section_kicker", locale=active_locale),
            "section_title": translate("dashboard.brief.section_title", locale=active_locale),
            "headline": translate("dashboard.brief.headline", locale=active_locale),
            "saved_prefix": translate("dashboard.brief.saved_prefix", locale=active_locale),
            "matched_people": translate("dashboard.brief.matched_people", locale=active_locale),
            "latest_person_count": translate("dashboard.brief.latest_person_count", locale=active_locale),
            "previous_person_count": translate("dashboard.brief.previous_person_count", locale=active_locale),
            "executive_summary": translate("dashboard.brief.executive_summary", locale=active_locale),
            "why_it_matters": translate("dashboard.brief.why_it_matters", locale=active_locale),
            "recommended_next_exploration": translate("dashboard.brief.recommended_next_exploration", locale=active_locale),
            "regenerate": translate("dashboard.brief.regenerate", locale=active_locale),
            "generated_via": translate("dashboard.brief.generated_via", locale=active_locale),
            "status": translate("dashboard.brief.status", locale=active_locale),
            "no_data": translate("dashboard.brief.no_data", locale=active_locale),
        },
        "ask_ai": {
            "kicker": translate("dashboard.ask_ai.kicker", locale=active_locale),
            "title": translate("dashboard.ask_ai.title", locale=active_locale),
            "description": translate("dashboard.ask_ai.description", locale=active_locale),
            "questions": {
                "changed": translate("dashboard.ask_ai.questions.changed", locale=active_locale),
                "departments": translate("dashboard.ask_ai.questions.departments", locale=active_locale),
                "risks": translate("dashboard.ask_ai.questions.risks", locale=active_locale),
                "next": translate("dashboard.ask_ai.questions.next", locale=active_locale),
            },
            "question_label": translate("dashboard.ask_ai.question_label", locale=active_locale),
            "placeholder": translate("dashboard.ask_ai.placeholder", locale=active_locale),
            "button": translate("dashboard.ask_ai.button", locale=active_locale),
            "empty_question": translate("dashboard.ask_ai.empty_question", locale=active_locale),
            "sql_not_supported": translate("dashboard.ask_ai.sql_not_supported", locale=active_locale),
            "generating": translate("dashboard.ask_ai.generating", locale=active_locale),
            "generated": translate("dashboard.ask_ai.generated", locale=active_locale),
            "disclaimer": translate("dashboard.ask_ai.disclaimer", locale=active_locale),
        },
        "recommendation": {
            "kicker": translate("dashboard.recommendation.kicker", locale=active_locale),
            "title": translate("dashboard.recommendation.title", locale=active_locale),
        },
        "data_quality": {
            "kicker": translate("dashboard.data_quality.kicker", locale=active_locale),
            "title": translate("dashboard.data_quality.title", locale=active_locale),
            "description": translate("dashboard.data_quality.description", locale=active_locale),
            "total_checks": translate("dashboard.data_quality.total_checks", locale=active_locale),
            "warning_checks": translate("dashboard.data_quality.warning_checks", locale=active_locale),
            "high_risk_checks": translate("dashboard.data_quality.high_risk_checks", locale=active_locale),
            "open_page": translate("dashboard.data_quality.open_page", locale=active_locale),
        },
        "table_search": {
            "people": translate("dashboard.table_search.people", locale=active_locale),
            "departments": translate("dashboard.table_search.departments", locale=active_locale),
            "measures": translate("dashboard.table_search.measures", locale=active_locale),
            "priorities": translate("dashboard.table_search.priorities", locale=active_locale),
        },
        "status": {
            "regenerating": translate("dashboard.status.regenerating", locale=active_locale),
            "exploring": translate("dashboard.status.exploring", locale=active_locale),
            "exploration_completed": translate("dashboard.status.exploration_completed", locale=active_locale),
            "llm_unavailable": translate("dashboard.status.llm_unavailable", locale=active_locale),
            "exploration_failed": translate("dashboard.status.exploration_failed", locale=active_locale),
            "question_required": translate("dashboard.status.question_required", locale=active_locale),
        },
        "fallback": {
            "ask_answer_missing": translate("dashboard.fallback.ask_answer_missing", locale=active_locale),
        },
    }


def build_explore_copy(*, locale: str | None = None) -> dict[str, Any]:
    active_locale = normalize_locale(locale or get_current_locale())
    return {
        "page_kicker": translate("explore.page_kicker", locale=active_locale),
        "page_title": translate("explore.page_title", locale=active_locale),
        "brief_kicker": translate("explore.brief_kicker", locale=active_locale),
        "brief_title": translate("explore.brief_title", locale=active_locale),
        "key_finding": translate("explore.key_finding", locale=active_locale),
        "interpretation": translate("explore.interpretation", locale=active_locale),
        "suggested_next_investigation": translate("explore.suggested_next_investigation", locale=active_locale),
        "no_brief": translate("explore.no_brief", locale=active_locale),
        "summary": {
            "persistent": translate("explore.summary.persistent", locale=active_locale),
            "deteriorating": translate("explore.summary.deteriorating", locale=active_locale),
            "total_matched": translate("explore.summary.total_matched", locale=active_locale),
        },
        "grouped_results": translate("explore.grouped_results", locale=active_locale),
        "back_to_dashboard": translate("explore.back_to_dashboard", locale=active_locale),
        "matched_employees": translate("explore.matched_employees", locale=active_locale),
        "persistent_abnormal_pct": translate("explore.persistent_abnormal_pct", locale=active_locale),
        "deteriorating_pct": translate("explore.deteriorating_pct", locale=active_locale),
        "improving_pct": translate("explore.improving_pct", locale=active_locale),
        "year_pair": translate("explore.year_pair", locale=active_locale),
        "focus": translate("explore.focus", locale=active_locale),
        "no_data": translate("explore.no_data", locale=active_locale),
    }


def build_locale_url(target_locale: str | None) -> str:
    active_locale = normalize_locale(target_locale)
    if not request.endpoint:
        return request.path

    values = {}
    if request.view_args:
        values.update(request.view_args)

    query_args = request.args.to_dict(flat=True)
    query_args.pop("lang", None)
    query_args["lang"] = active_locale
    values.update(query_args)
    return url_for(request.endpoint, **values)
