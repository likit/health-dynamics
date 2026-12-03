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
                "executive_summary": "Executive Perspective",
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
            "supporting_evidence": {
                "kicker": "Supporting Evidence",
                "title": "Supporting Evidence",
                "description": "Detailed indicators, trend comparisons, movement analysis, forecasts, and data-quality checks supporting the executive dashboard.",
                "open": "View Supporting Evidence",
                "back": "Back to Executive Dashboard",
            },
            "archetypes": {
                "kicker": "Long-Term Patterns", "title": "Archetype Analysis",
                "description": "Common long-term patterns highlight which measures are improving, worsening, or remaining high over time.",
                "most_common": "Most Common Archetype", "top_progressive": "Top Progressive Measure",
                "top_chronic": "Top Chronic High-Risk Measure", "records": "{count} records",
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
            "participation": {
                "section_kicker": "Participation Dynamics",
                "section_title": "Participation Dynamics",
                "summary_title": "Participation Summary",
                "summary_description": (
                    "Returners are people present in both years. New participants appear only in the current year. "
                    "Non-returners appear only in the previous year."
                ),
                "previous_year_participants": "Previous-Year Participants",
                "current_year_participants": "Current-Year Participants",
                "returners": "Returners",
                "new_participants": "New Participants",
                "non_returners": "Non-Returners",
                "return_rate": "Return Rate",
                "open_page": "Open Participation Drill-Down",
                "measure_title": "Participation-Aware BMI Comparison",
                "measure_description": (
                    "The table below separates the all-person comparison from the paired returner comparison and the participant-composition effect."
                ),
                "interpretation_title": "Participation-Aware Interpretation",
                "cross_sectional_change": "Cross-sectional change",
                "paired_returner_change": "Paired returner change",
                "composition_difference": "Difference between crude and paired estimates",
                "composition_difference_note": (
                    "This is calculated as crude change minus paired returner change. It is not a causal decomposition."
                ),
                "result_denominator_note": "Percentages are calculated from available results only. Cohort size and missing results are shown separately.",
                "group_labels": {
                    "previous_overall": "Previous-year overall participants",
                    "current_overall": "Current-year overall participants",
                    "returners_previous": "Returners in the previous year",
                    "returners_current": "Same returners in the current year",
                    "non_returners": "Non-returners in the previous year",
                    "new_participants": "New participants in the current year",
                },
                "table_columns": {
                    "group": "Group",
                    "cohort_size": "Cohort Size",
                    "available_results": "Available Results",
                    "missing_results": "Missing Results",
                    "normal_count": "Normal Count",
                    "normal_percent": "Normal %",
                    "borderline_count": "Borderline Count",
                    "borderline_percent": "Borderline %",
                    "abnormal_count": "Abnormal Count",
                    "abnormal_percent": "Abnormal %",
                    "missing_count": "Missing Result Count",
                    "missing_percent": "Missing %",
                },
                "caution_low_return_rate": "Return rate is low, so crude annual prevalence is less reliable as a standalone signal.",
                "caution_small_returner": "The returner cohort is much smaller than either annual population, so paired changes should be read cautiously.",
                "caution_missing_data": "Missing results are substantial for this indicator, so denominator differences matter.",
                "caution_no_participants": "No participants are available in one or both years, so the comparison cannot be interpreted.",
                "caution_non_returner": "Do not infer why non-returners were absent after their last observed check-up.",
                "privacy_note": "Very small cells are suppressed to preserve privacy.",
                "executive_summary_label": "Executive Summary",
                "back_to_dashboard": "Back to Dashboard",
                "dashboard_link": "View Participation Drill-Down",
                "department_filter": "Department filter: {department}",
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
            "brief_loading": "Preparing the exploration brief…",
            "brief_load_error": "The exploration brief could not be loaded.",
            "brief_retry": "Try again",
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
            "highest_rate": "Highest",
            "risk_stages": {
                "persistent_normal_pct": "Normal in both years",
                "persistent_borderline_pct": "At risk in both years",
                "persistent_abnormal_pct": "Abnormal in both years",
                "deteriorating_pct": "Moved to a higher-risk group",
                "improving_pct": "Improved, but still at risk or abnormal",
                "returned_normal_pct": "Returned to normal in the reporting year",
            },
            "bmi_overlap_note": "Normal means BMI 18.5 to below 23. Overweight means BMI 23 to below 25. Each employee with classifiable BMI results in both years is counted in one column. Percentages may differ slightly from 100% due to rounding.",
            "back_to_dashboard": "Back to Dashboard",
            "matched_employees": "Matched Employees",
            "persistent_abnormal_pct": "Persistent Abnormal %",
            "deteriorating_pct": "Deteriorating %",
            "improving_pct": "Improving %",
            "year_pair": "Year pair: {previous_year} to {year}",
            "focus": "Focus: {pattern}",
            "no_data": "The dashboard does not contain enough information to perform this exploration.",
        },
        "person": {
            "masked_employee": "Masked Employee",
            "back": "Back to Persons",
            "profile": "Person Profile",
            "masked_name_label": "Employee name masked",
            "cms": "CMS",
            "employee": "Employee",
            "latest": {
                "kicker": "Latest Checkup",
                "title": "Top 3 Health Concerns",
                "description": "Rule-based flags from {date}; these are not a diagnosis.",
                "fallback_date": "the latest available checkup",
                "none": "No abnormal or borderline results were identified among measures with configured health thresholds.",
            },
            "ai_summary": {
                "kicker": "AI Summary", "title": "What These Results Mean",
                "saved": "Generated once and saved for this checkup.",
                "fallback": "The latest threshold-based screening flags involve {concerns}. These results merit follow-up with a qualified health professional. They are screening indicators, not a diagnosis.",
            },
            "longitudinal": {
                "kicker": "Across Checkups",
                "title": "Longitudinal Health Concerns",
                "description": "Patterns that worsened over time or remained abnormal across multiple checkups.",
                "measure": "Measure",
                "pattern": "Status Transition",
                "latest_interval": "Latest interval",
                "latest_values": "Latest values",
                "current_status": "Current status",
                "to": "to",
                "worsened": "Moved from {previous_status} to {current_status} in the latest interval.",
                "persistent": "Remained abnormal across {count} year-to-year {interval_label}.",
                "previously_worsened": "Previously moved toward higher risk and currently remains {current_status}.",
                "interval_one": "interval",
                "interval_many": "intervals",
                "disclaimer": "These rule-based patterns support follow-up review and are not a diagnosis.",
                "none": "No persistent abnormal or higher-risk longitudinal patterns were identified.",
                "chart_title": "Health Status Transitions Over Time",
                "chart_description": "Parallel-coordinates chart showing how each concern moved between health-status categories at successive checkups.",
                "chart_aria": "Chart of longitudinal health status transitions",
            },
            "status": {"normal": "Normal", "borderline": "Borderline", "abnormal": "Abnormal", "unknown": "Unknown"},
            "transition": {
                "normal_to_normal": "Normal → Normal", "normal_to_borderline": "Normal → Borderline",
                "normal_to_abnormal": "Normal → Abnormal", "borderline_to_normal": "Borderline → Normal",
                "borderline_to_borderline": "Borderline → Borderline", "borderline_to_abnormal": "Borderline → Abnormal",
                "abnormal_to_normal": "Abnormal → Normal", "abnormal_to_borderline": "Abnormal → Borderline",
                "abnormal_to_abnormal": "Abnormal → Abnormal",
            },
            "demographics": {
                "title": "Demographics", "prefix": "Prefix", "gender": "Gender", "department": "Department",
                "cms_code": "CMS Code", "employee_id": "Employee ID",
            },
            "snapshot": {
                "latest_bmi": "Latest BMI", "latest_bp": "Latest Blood Pressure", "title": "Latest Snapshot",
                "age": "Age", "weight": "Weight", "height": "Height", "date": "Checkup Date", "source": "Source File",
                "none": "No snapshot records available.",
            },
            "labs": {
                "title": "Laboratory Values", "description": "All recorded laboratory measurements for this person.",
                "date": "Checkup Date", "code": "Measure Code", "name": "Measure Name", "value": "Value",
                "unit": "Unit", "source": "Source File", "filter": "Filter labs:",
            },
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
            "page_kicker": "แดชบอร์ดการตัดสินใจด้านสุขภาพบุคลากร",
            "page_title": "Health Dynamics",
            "intro": (
                "แทนที่จะให้ผู้ใช้ตีความกราฟจำนวนมาก Health Dynamics เริ่มต้นด้วยการสรุปให้ผู้ตัดสินใจทราบว่าบุคลากรเปลี่ยนไปอย่างไรและควรให้ความสนใจเรื่องใด"
            ),
            "brief": {
                "section_kicker": "สรุปผู้บริหาร",
                "section_title": "สรุปผู้บริหาร",
                "headline": "",
                "saved_prefix": "สรุปที่บันทึกไว้สำหรับปี {year}",
                "matched_people": "พนักงานที่มีผลตรวจสุขภาพทั้งสองปี",
                "latest_person_count": "จำนวนคนล่าสุด",
                "previous_person_count": "จำนวนคนก่อนหน้า",
                "executive_summary": "",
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
                "title": "นักวิเคราะห์สุขภาพบุคลากรของคุณ",
                "description": "ถามว่าอะไรเปลี่ยนไป ทำไมจึงสำคัญ และผู้บริหารควรสำรวจอะไรต่อไป",
                "questions": {
                    "changed": "ปีนี้มีอะไรเปลี่ยนไป?",
                    "departments": "ส่วนงานใดควรได้รับความสนใจ?",
                    "risks": "ความเสี่ยงด้านสุขภาพที่สำคัญที่สุดคืออะไร?",
                    "next": "ผู้บริหารควรสำรวจอะไรต่อไป?",
                },
                "question_label": "คำถาม",
                "placeholder": "ถามเกี่ยวกับสิ่งที่เปลี่ยนไป เหตุผลที่สำคัญ และสิ่งที่ผู้บริหารควรสำรวจต่อไป",
                "button": "ถาม",
                "empty_question": "กรุณาพิมพ์คำถาม",
                "sql_not_supported": "กรุณาถามเกี่ยวกับผลลัพธ์ของแดชบอร์ดหรือแนวโน้มของบุคลากร ไม่รองรับคำขอ SQL หรือการดึงข้อมูลจากฐานข้อมูลโดยตรง",
                "generating": "กำลังสร้างคำตอบ...",
                "generated": "สร้างด้วย {model}",
                "disclaimer": (
                    "การตีความด้วย AI ใช้เพื่อสนับสนุนการตัดสินใจด้านสุขภาพบุคลากรเท่านั้น ไม่ใช่การวินิจฉัยหรือการรักษาทางการแพทย์"
                ),
            },
            "supporting_evidence": {
                "kicker": "หลักฐานสนับสนุน", "title": "หลักฐานสนับสนุน",
                "description": "ตัวชี้วัดโดยละเอียด การเปรียบเทียบแนวโน้ม การวิเคราะห์การเปลี่ยนแปลง การพยากรณ์ และการตรวจสอบคุณภาพข้อมูลที่สนับสนุนแดชบอร์ดผู้บริหาร",
                "open": "ดูหลักฐานสนับสนุน", "back": "กลับไปแดชบอร์ดผู้บริหาร",
            },
            "archetypes": {
                "kicker": "รูปแบบระยะยาว", "title": "การวิเคราะห์อาร์คีไทป์",
                "description": "รูปแบบระยะยาวที่พบบ่อยช่วยเน้นว่าตัวชี้วัดใดกำลังดีขึ้น แย่ลง หรือยังคงมีความเสี่ยงสูงอย่างต่อเนื่อง",
                "most_common": "อาร์คีไทป์ที่พบบ่อยที่สุด", "top_progressive": "ตัวชี้วัดที่แย่ลงต่อเนื่องสูงสุด",
                "top_chronic": "ตัวชี้วัดความเสี่ยงสูงเรื้อรังสูงสุด", "records": "{count} รายการ",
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
            "participation": {
                "section_kicker": "พลวัตการมีส่วนร่วม",
                "section_title": "พลวัตการมีส่วนร่วม",
                "summary_title": "สรุปการมีส่วนร่วม",
                "summary_description": (
                    "กลุ่มที่กลับมาตรวจคือคนที่อยู่ทั้งสองปี ผู้เข้าร่วมใหม่จะปรากฏเฉพาะในปีปัจจุบัน "
                    "และผู้ไม่กลับมาตรวจจะปรากฏเฉพาะในปีก่อนหน้า"
                ),
                "previous_year_participants": "ผู้เข้าร่วมปีก่อน",
                "current_year_participants": "ผู้เข้าร่วมปีปัจจุบัน",
                "returners": "ผู้กลับมาตรวจ",
                "new_participants": "ผู้เข้าร่วมใหม่",
                "non_returners": "ผู้ไม่กลับมาตรวจ",
                "return_rate": "อัตราการกลับมาตรวจ",
                "open_page": "เปิดหน้าวิเคราะห์การมีส่วนร่วม",
                "measure_title": "การเปรียบเทียบ BMI แบบคำนึงถึงการมีส่วนร่วม",
                "measure_description": (
                    "ตารางด้านล่างแยกการเปรียบเทียบภาพรวมรายปี การเปรียบเทียบแบบจับคู่ผู้กลับมาตรวจ และผลจากองค์ประกอบของผู้เข้าร่วม"
                ),
                "interpretation_title": "การตีความแบบคำนึงถึงการมีส่วนร่วม",
                "cross_sectional_change": "การเปลี่ยนแปลงภาพรวมรายปี",
                "paired_returner_change": "การเปลี่ยนแปลงแบบจับคู่ผู้กลับมาตรวจ",
                "composition_difference": "ความต่างระหว่างค่าหยาบกับค่าจับคู่",
                "composition_difference_note": "คำนวณจากการเปลี่ยนแปลงแบบหยาบลบด้วยการเปลี่ยนแปลงแบบจับคู่ผู้กลับมาตรวจ ไม่ใช่การแจกแจงสาเหตุเชิงเหตุผล",
                "result_denominator_note": "เปอร์เซ็นต์คำนวณจากผลลัพธ์ที่มีอยู่เท่านั้น โดยแสดงขนาดกลุ่มและจำนวนผลลัพธ์ที่หายไปแยกต่างหาก",
                "group_labels": {
                    "previous_overall": "ผู้เข้าร่วมทั้งหมดของปีก่อน",
                    "current_overall": "ผู้เข้าร่วมทั้งหมดของปีปัจจุบัน",
                    "returners_previous": "ผู้กลับมาตรวจในปีก่อน",
                    "returners_current": "ผู้กลับมาตรวจกลุ่มเดิมในปีปัจจุบัน",
                    "non_returners": "ผู้ไม่กลับมาตรวจในปีก่อน",
                    "new_participants": "ผู้เข้าร่วมใหม่ในปีปัจจุบัน",
                },
                "table_columns": {
                    "group": "กลุ่ม",
                    "cohort_size": "ขนาดกลุ่ม",
                    "available_results": "ผลลัพธ์ที่มีอยู่",
                    "missing_results": "ผลลัพธ์ที่หายไป",
                    "normal_count": "จำนวนปกติ",
                    "normal_percent": "เปอร์เซ็นต์ปกติ",
                    "borderline_count": "จำนวนก้ำกึ่ง",
                    "borderline_percent": "เปอร์เซ็นต์ก้ำกึ่ง",
                    "abnormal_count": "จำนวนผิดปกติ",
                    "abnormal_percent": "เปอร์เซ็นต์ผิดปกติ",
                    "missing_count": "จำนวนผลที่หายไป",
                    "missing_percent": "เปอร์เซ็นต์ที่หายไป",
                },
                "caution_low_return_rate": "อัตราการกลับมาตรวจต่ำ ดังนั้นความชุกภาพรวมรายปีจึงเชื่อถือได้น้อยลงเมื่อใช้เพียงลำพัง",
                "caution_small_returner": "กลุ่มผู้กลับมาตรวจมีขนาดเล็กกว่าบุคลากรรายปีอย่างมาก จึงควรตีความการเปรียบเทียบแบบจับคู่ด้วยความระมัดระวัง",
                "caution_missing_data": "ผลลัพธ์ที่หายไปมีสัดส่วนสูงสำหรับตัวชี้วัดนี้ ดังนั้นความแตกต่างของตัวหารจึงมีความสำคัญ",
                "caution_no_participants": "ปีใดปีหนึ่งไม่มีผู้เข้าร่วม จึงไม่สามารถตีความการเปรียบเทียบได้",
                "caution_non_returner": "อย่าสรุปเหตุผลการไม่กลับมาตรวจของกลุ่มที่ไม่กลับมาตรวจหลังการตรวจครั้งล่าสุด",
                "privacy_note": "ระบบจะปกปิดเซลล์ขนาดเล็กเพื่อรักษาความเป็นส่วนตัว",
                "executive_summary_label": "สรุปผู้บริหาร",
                "back_to_dashboard": "กลับไปแดชบอร์ด",
                "dashboard_link": "ดูรายละเอียดการมีส่วนร่วม",
                "department_filter": "ตัวกรองส่วนงาน: {department}",
            },
            "table_search": {
                "people": "กรองรายชื่อบุคคล:",
                "departments": "กรองส่วนงาน:",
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
            "brief_loading": "กำลังจัดทำสรุปการสำรวจ…",
            "brief_load_error": "โหลดสรุปการสำรวจไม่สำเร็จ",
            "brief_retry": "ลองอีกครั้ง",
            "key_finding": "ประเด็นสำคัญ",
            "interpretation": "การตีความ",
            "suggested_next_investigation": "สิ่งที่ควรตรวจสอบต่อไป",
            "no_brief": "แดชบอร์ดไม่มีข้อมูลเพียงพอที่จะสร้างสรุปการสำรวจสำหรับมุมมองนี้",
            "summary": {
                "persistent": "กลุ่มที่มีความผิดปกติต่อเนื่องสูงสุด",
                "deteriorating": "กลุ่มที่ทรุดลงสูงสุด",
                "total_matched": "จำนวนพนักงานที่มีผลตรวจสุขภาพทั้งสองปี",
            },
            "grouped_results": "ผลลัพธ์แบบกลุ่ม",
            "highest_rate": "สูงสุด",
            "risk_stages": {
                "persistent_normal_pct": "อยู่ในเกณฑ์ปกติทั้งสองปี",
                "persistent_borderline_pct": "อยู่ในกลุ่มเฝ้าระวังทั้งสองปี",
                "persistent_abnormal_pct": "อยู่ในกลุ่มผิดปกติทั้งสองปี",
                "deteriorating_pct": "ผลตรวจแย่ลง",
                "improving_pct": "ผลตรวจดีขึ้นแต่ยังไม่ปกติ",
                "returned_normal_pct": "กลับมาอยู่ในเกณฑ์ปกติในปีที่สอง",
            },
            "bmi_overlap_note": "เกณฑ์ปกติคือ BMI ตั้งแต่ 18.5 ถึงต่ำกว่า 23 และเกณฑ์เสี่ยง (น้ำหนักเกิน) คือตั้งแต่ 23 ถึงต่ำกว่า 25 พนักงานที่จัดเกณฑ์ BMI ได้ทั้งสองปีจะถูกนับคนละครั้ง ผลรวมร้อยละอาจต่างจาก 100% เล็กน้อยจากการปัดเศษ",
            "back_to_dashboard": "กลับไปแดชบอร์ด",
            "matched_employees": "พนักงานที่มีผลตรวจทั้งสองปี",
            "persistent_abnormal_pct": "เปอร์เซ็นต์ความผิดปกติต่อเนื่อง",
            "deteriorating_pct": "เปอร์เซ็นต์ที่ทรุดลง",
            "improving_pct": "เปอร์เซ็นต์ที่ดีขึ้น",
            "year_pair": "ช่วงปี: {previous_year} ถึง {year}",
            "focus": "โฟกัส: {pattern}",
            "no_data": "แดชบอร์ดไม่มีข้อมูลเพียงพอที่จะทำการสำรวจนี้",
        },
        "person": {
            "masked_employee": "พนักงานที่ปกปิดชื่อ",
            "back": "กลับไปรายชื่อบุคคล",
            "profile": "ข้อมูลสุขภาพรายบุคคล",
            "masked_name_label": "ปกปิดชื่อพนักงานแล้ว",
            "cms": "CMS",
            "employee": "รหัสพนักงาน",
            "latest": {
                "kicker": "การตรวจสุขภาพล่าสุด",
                "title": "ข้อกังวลด้านสุขภาพ 3 อันดับแรก",
                "description": "สัญญาณจากเกณฑ์ข้อมูล ณ วันที่ {date} ข้อมูลนี้ไม่ใช่การวินิจฉัยโรค",
                "fallback_date": "การตรวจสุขภาพล่าสุดที่มีข้อมูล",
                "none": "ไม่พบผลผิดปกติหรือก้ำกึ่งในตัวชี้วัดที่มีเกณฑ์สุขภาพกำหนดไว้",
            },
            "ai_summary": {
                "kicker": "สรุปด้วย AI", "title": "ความหมายของผลตรวจเหล่านี้",
                "saved": "สร้างหนึ่งครั้งและบันทึกไว้สำหรับการตรวจสุขภาพครั้งนี้",
                "fallback": "สัญญาณคัดกรองตามเกณฑ์ล่าสุดเกี่ยวข้องกับ {concerns} ควรนำผลเหล่านี้ไปติดตามกับบุคลากรทางการแพทย์ที่มีคุณสมบัติเหมาะสม ข้อมูลนี้เป็นเพียงตัวชี้วัดจากการคัดกรอง ไม่ใช่การวินิจฉัยโรค",
            },
            "longitudinal": {
                "kicker": "แนวโน้มระหว่างการตรวจสุขภาพ",
                "title": "ข้อกังวลด้านสุขภาพจากข้อมูลระยะยาว",
                "description": "รูปแบบที่มีความเสี่ยงสูงขึ้นหรือยังคงผิดปกติในการตรวจสุขภาพหลายครั้ง",
                "measure": "ตัวชี้วัด", "pattern": "การเปลี่ยนสถานะ", "latest_interval": "ช่วงล่าสุด",
                "latest_values": "ค่าช่วงล่าสุด", "current_status": "สถานะปัจจุบัน", "to": "ถึง",
                "worsened": "เปลี่ยนจากระดับ{previous_status}เป็น{current_status}ในช่วงล่าสุด",
                "persistent": "ยังคงผิดปกติต่อเนื่อง {count} {interval_label}",
                "previously_worsened": "เคยเปลี่ยนไปสู่ความเสี่ยงที่สูงขึ้นและปัจจุบันยังอยู่ในระดับ{current_status}",
                "interval_one": "ช่วงปีต่อปี", "interval_many": "ช่วงปีต่อปี",
                "disclaimer": "รูปแบบจากเกณฑ์เหล่านี้ใช้ประกอบการพิจารณาติดตามผลและไม่ใช่การวินิจฉัยโรค",
                "none": "ไม่พบรูปแบบผิดปกติต่อเนื่องหรือแนวโน้มที่มีความเสี่ยงสูงขึ้น",
                "chart_title": "การเปลี่ยนสถานะสุขภาพตามเวลา",
                "chart_description": "แผนภูมิพิกัดขนานแสดงการเปลี่ยนของข้อกังวลแต่ละรายการระหว่างระดับสถานะสุขภาพในการตรวจแต่ละครั้ง",
                "chart_aria": "แผนภูมิการเปลี่ยนสถานะสุขภาพจากข้อมูลระยะยาว",
            },
            "status": {"normal": "ปกติ", "borderline": "ก้ำกึ่ง", "abnormal": "ผิดปกติ", "unknown": "ไม่ทราบ"},
            "transition": {
                "normal_to_normal": "ปกติ → ปกติ", "normal_to_borderline": "ปกติ → ก้ำกึ่ง",
                "normal_to_abnormal": "ปกติ → ผิดปกติ", "borderline_to_normal": "ก้ำกึ่ง → ปกติ",
                "borderline_to_borderline": "ก้ำกึ่ง → ก้ำกึ่ง", "borderline_to_abnormal": "ก้ำกึ่ง → ผิดปกติ",
                "abnormal_to_normal": "ผิดปกติ → ปกติ", "abnormal_to_borderline": "ผิดปกติ → ก้ำกึ่ง",
                "abnormal_to_abnormal": "ผิดปกติ → ผิดปกติ",
            },
            "demographics": {
                "title": "ข้อมูลบุคลากร", "prefix": "คำนำหน้า", "gender": "เพศ", "department": "หน่วยงาน",
                "cms_code": "รหัส CMS", "employee_id": "รหัสพนักงาน",
            },
            "snapshot": {
                "latest_bmi": "BMI ล่าสุด", "latest_bp": "ความดันโลหิตล่าสุด", "title": "ข้อมูลสรุปล่าสุด",
                "age": "อายุ", "weight": "น้ำหนัก", "height": "ส่วนสูง", "date": "วันที่ตรวจสุขภาพ",
                "source": "ไฟล์ต้นทาง", "none": "ไม่มีข้อมูลสรุปการตรวจสุขภาพ",
            },
            "labs": {
                "title": "ผลตรวจทางห้องปฏิบัติการ", "description": "ผลตรวจทางห้องปฏิบัติการทั้งหมดของบุคคลนี้",
                "date": "วันที่ตรวจสุขภาพ", "code": "รหัสตัวชี้วัด", "name": "ชื่อตัวชี้วัด", "value": "ค่า",
                "unit": "หน่วย", "source": "ไฟล์ต้นทาง", "filter": "กรองผลตรวจ:",
            },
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
            "TG_HDL_RATIO": "TG/HDL-C ratio",
            "BP": "Blood Pressure",
            "HDL": "High-Density Lipoprotein",
            "Chol": "Cholesterol",
            "AST": "Aspartate Aminotransferase",
            "ALT": "Alanine Aminotransferase",
            "CRE": "Creatinine",
            "Uric": "Uric Acid",
            "BUN": "Blood Urea Nitrogen",
            "ALK": "Alkaline Phosphatase",
        },
        "th": {
            "LDL": "LDL",
            "Gluc": "กลูโคส",
            "HbA1c": "HbA1c",
            "BMI": "ดัชนีมวลกาย",
            "TG": "ไตรกลีเซอไรด์",
            "TG_HDL_RATIO": "อัตราส่วน TG/HDL-C",
            "BP": "ความดันโลหิต",
            "HDL": "เอชดีแอลคอเลสเตอรอล",
            "Chol": "คอเลสเตอรอลรวม",
            "AST": "เอนไซม์ตับ AST",
            "ALT": "เอนไซม์ตับ ALT",
            "CRE": "ครีอะตินีน",
            "Uric": "กรดยูริก",
            "BUN": "ยูเรียไนโตรเจนในเลือด",
            "ALK": "เอนไซม์อัลคาไลน์ฟอสฟาเทส",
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
            "department": "ส่วนงาน",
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


def build_forecast_copy(*, locale: str | None = None) -> dict[str, Any]:
    active_locale = normalize_locale(locale or get_current_locale())
    copy = {
        "en": {
            "population_kicker": "Population Forecast",
            "organization_kicker": "{organization} Forecast",
            "title": "Next-Year Health State Forecast",
            "population_description": "This page summarizes the university population state, one-year Markov forecasts, and learned transition probabilities for each measure.",
            "organization_description": "This page summarizes {organization} staff health states and one-year forecasts based on this organization’s observed transitions.",
            "no_data_organization": "There is not enough multi-year trajectory data for {organization} to estimate transitions from all three health states. Each state needs observed transitions within this organization and its child units.",
            "no_data_population": "Forecast requires multi-year trajectory data.",
            "selected_measure": "Selected Measure",
            "staff_with_trajectories": "Staff with multi-year trajectory data",
            "current_state_vector": "People represented in this forecast’s current state vector",
            "forecast_horizon": "Forecast Horizon",
            "year_ahead": "Year ahead",
            "measure_label": "Health Parameters",
            "state_transitions": "State transitions · {measure}",
            "diagram_description": "Follow an arrow from its starting state to its next state. Darker arrows indicate higher probabilities. A loop represents staying in the same state.",
            "diagram_title": "{measure} transition probabilities",
            "transition_guidance": "One-year probability of changing state",
            "transition_reading": "Read each arrow from its starting category to its destination. A loop shows the probability of remaining in the starting category.",
            "transition_example": "{probability} on {source} → {target} is the modeled one-year probability for people who start in {source}.",
            "circle_legend": "The circle sizes and counts show the projected number of people in each category for the selected year.",
            "play": "Play",
            "pause": "Pause",
            "next_year": "Next year",
            "reset": "Reset",
            "base_year": "Base year {year}",
            "base_year_short": "Base year",
            "projected_year": "Projected {year}",
            "projection_year": "Projection year {year}",
            "timeline_aria": "Projection timeline",
            "timeline_caption": "Projected risk group by year",
            "cohort_description": "Circle area represents the projected forecast cohort. Person icons show approximate movement over up to 10 projected years.",
            "projected_outcomes": "Projected distribution · {measure}",
            "advance_for_outcomes": "Advance to the first projected year to see outcomes.",
            "distribution_headline": "In {year}, {percent} are projected to be in the borderline or abnormal {measure} categories.",
            "distribution_split": "Borderline {borderline} · Abnormal {abnormal}",
            "comparison_years": "Compare {base_year} with {forecast_year}",
            "comparison_prompt": "Advance to a projected year to compare it with the base year.",
            "outcomes_note": "Projected {year} · Share of the full forecast cohort",
            "projection_outcomes_note": "Projection year {year} · Share of the full forecast cohort",
            "risk_group_prompt": "Risk group: Advance to the first projected year",
            "at_risk": "at risk",
            "risk": {"high": "High risk (>70%)", "moderate": "Moderate risk (60–70%)", "low": "Low risk (<60%)"},
            "risk_short": {"high": "High", "moderate": "Moderate", "low": "Low"},
            "outcomes": ["Normal in both years", "Moved to lower-risk category", "Borderline in both years", "Moved to higher-risk category", "Abnormal in both years"],
            "states": {"normal": "Normal", "borderline": "Borderline", "abnormal": "Abnormal"},
            "matrix": "Transition Probability Matrix",
            "from_to": "From \\ To",
            "normal": "Normal",
            "borderline": "Borderline",
            "abnormal": "Abnormal",
            "interpretation": "Interpretation",
            "llm_generating": "The language model is interpreting the transition matrix…",
            "llm_source": "AI interpretation · {model}",
            "rule_source": "Rule-based summary shown because the language model is unavailable.",
            "rule_pending": "Rule-based preview; an AI interpretation will replace it if available.",
            "interpretation_increase": "The one-year forecast for {measure} suggests an increase in abnormal results. The strongest transition driver is {transition}.",
            "interpretation_decrease": "The one-year forecast for {measure} suggests a decrease in abnormal results. The strongest transition driver is {transition}.",
        },
        "th": {
            "population_kicker": "พยากรณ์สุขภาพบุคลากร",
            "organization_kicker": "พยากรณ์สุขภาพ · {organization}",
            "title": "พยากรณ์สถานะสุขภาพในปีถัดไป",
            "population_description": "สรุปสถานะสุขภาพของบุคลากรทั้งมหาวิทยาลัย พร้อมการพยากรณ์ด้วยแบบจำลองมาร์คอฟหนึ่งปีและความน่าจะเป็นของการเปลี่ยนสถานะในแต่ละตัวชี้วัด",
            "organization_description": "สรุปสถานะสุขภาพของบุคลากร {organization} และผลพยากรณ์หนึ่งปี โดยอ้างอิงการเปลี่ยนสถานะที่พบในส่วนงานนี้",
            "no_data_organization": "ข้อมูลผลตรวจย้อนหลังของ {organization} ยังไม่เพียงพอสำหรับคำนวณการเปลี่ยนสถานะจากสถานะสุขภาพทั้ง 3 ระดับ โดยต้องมีข้อมูลการเปลี่ยนสถานะในทุกระดับจากส่วนงานนี้หรือส่วนงานย่อย",
            "no_data_population": "ข้อมูลแนวโน้มสุขภาพย้อนหลังยังไม่เพียงพอสำหรับการพยากรณ์",
            "selected_measure": "ตัวชี้วัดที่เลือก",
            "staff_with_trajectories": "บุคลากรที่มีข้อมูลตรวจสุขภาพต่อเนื่อง",
            "current_state_vector": "จำนวนบุคลากรที่นำมาคำนวณสถานะปัจจุบันของการพยากรณ์นี้",
            "forecast_horizon": "ระยะเวลาพยากรณ์",
            "year_ahead": "ปีข้างหน้า",
            "measure_label": "พารามิเตอร์สุขภาพ",
            "state_transitions": "การเปลี่ยนสถานะ · {measure}",
            "diagram_description": "ลูกศรแสดงการเปลี่ยนจากสถานะเริ่มต้นไปยังสถานะถัดไป สีที่เข้มขึ้นหมายถึงความน่าจะเป็นที่สูงขึ้น ส่วนลูกศรโค้งแสดงโอกาสที่จะคงอยู่ในสถานะเดิม",
            "diagram_title": "ความน่าจะเป็นของการเปลี่ยนสถานะ · {measure}",
            "transition_guidance": "ความน่าจะเป็นของการเปลี่ยนสถานะใน 1 ปี",
            "transition_reading": "อ่านลูกศรจากประเภทต้นทางไปยังประเภทปลายทาง ลูกศรโค้งแสดงโอกาสที่จะคงอยู่ในประเภทต้นทาง",
            "transition_example": "ความน่าจะเป็น {probability} บนลูกศร {source} → {target} คือโอกาสในแบบจำลองหนึ่งปีของผู้ที่เริ่มต้นในประเภท {source}",
            "circle_legend": "ขนาดวงกลมและตัวเลขแสดงจำนวนคนที่คาดการณ์ว่าจะอยู่ในแต่ละประเภทในปีที่เลือก",
            "play": "รันแบบจำลอง",
            "pause": "หยุดชั่วคราว",
            "next_year": "ปีถัดไป",
            "reset": "เริ่มใหม่",
            "base_year": "ปีฐาน {year}",
            "base_year_short": "ปีฐาน",
            "projected_year": "ปีที่คาดการณ์ {year}",
            "projection_year": "ปีพยากรณ์ที่ {year}",
            "timeline_aria": "ช่วงเวลาที่คาดการณ์",
            "timeline_caption": "ระดับความเสี่ยงที่คาดการณ์ในแต่ละปี",
            "cohort_description": "พื้นที่วงกลมแสดงจำนวนบุคลากรในกลุ่มที่นำมาพยากรณ์ ไอคอนบุคลากรแสดงการเคลื่อนระหว่างสถานะโดยประมาณในช่วงไม่เกิน 10 ปี",
            "projected_outcomes": "สัดส่วน {measure} ที่คาดการณ์",
            "advance_for_outcomes": "กดปีถัดไปเพื่อดูผลลัพธ์ปีแรกที่คาดการณ์",
            "distribution_headline": "ปี {year} คาดว่า {percent} จะมี {measure} อยู่ในเกณฑ์เฝ้าระวังหรือผิดปกติ",
            "distribution_split": "เฝ้าระวัง {borderline} · ผิดปกติ {abnormal}",
            "comparison_years": "เปรียบเทียบปี {base_year} กับปี {forecast_year}",
            "comparison_prompt": "กดไปยังปีที่คาดการณ์เพื่อเปรียบเทียบกับปีฐาน",
            "outcomes_note": "ปีที่คาดการณ์ {year} · สัดส่วนของกลุ่มที่นำมาพยากรณ์ทั้งหมด",
            "projection_outcomes_note": "ปีพยากรณ์ที่ {year} · สัดส่วนของกลุ่มที่นำมาพยากรณ์ทั้งหมด",
            "risk_group_prompt": "กลุ่มความเสี่ยง: กดปีถัดไปเพื่อเริ่มดูผลการพยากรณ์",
            "at_risk": "มีความเสี่ยง",
            "risk": {"high": "ความเสี่ยงสูง (>70%)", "moderate": "ความเสี่ยงปานกลาง (60–70%)", "low": "ความเสี่ยงต่ำ (<60%)"},
            "risk_short": {"high": "สูง", "moderate": "ปานกลาง", "low": "ต่ำ"},
            "outcomes": ["ปกติทั้งสองปี", "ย้ายไปเกณฑ์ที่เสี่ยงน้อยลง", "เฝ้าระวังทั้งสองปี", "ย้ายไปเกณฑ์ที่เสี่ยงมากขึ้น", "ผิดปกติทั้งสองปี"],
            "states": {"normal": "ปกติ", "borderline": "เฝ้าระวัง", "abnormal": "ผิดปกติ"},
            "matrix": "ตารางความน่าจะเป็นของการเปลี่ยนสถานะ",
            "from_to": "จาก \\ ไปยัง",
            "normal": "ปกติ",
            "borderline": "เฝ้าระวัง",
            "abnormal": "ผิดปกติ",
            "interpretation": "คำอธิบายผล",
            "llm_generating": "กำลังให้ AI วิเคราะห์ตารางการเปลี่ยนสถานะ…",
            "llm_source": "คำอธิบายจาก AI · {model}",
            "rule_source": "แสดงคำอธิบายตามกฎ เนื่องจาก AI ยังไม่พร้อมใช้งาน",
            "rule_pending": "คำอธิบายเบื้องต้นตามกฎ โดยจะแสดงผลจาก AI หากระบบพร้อมใช้งาน",
            "interpretation_increase": "การพยากรณ์หนึ่งปีของ {measure} ชี้ว่าจำนวนผลตรวจผิดปกติมีแนวโน้มเพิ่มขึ้น การเปลี่ยนสถานะที่พบมากที่สุดคือ {transition}",
            "interpretation_decrease": "การพยากรณ์หนึ่งปีของ {measure} ชี้ว่าจำนวนผลตรวจผิดปกติมีแนวโน้มลดลง การเปลี่ยนสถานะที่พบมากที่สุดคือ {transition}",
        },
    }
    return copy[active_locale]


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
        "supporting_evidence": {
            key: translate(f"dashboard.supporting_evidence.{key}", locale=active_locale)
            for key in ("kicker", "title", "description", "open", "back")
        },
        "archetypes": {
            key: translate(f"dashboard.archetypes.{key}", locale=active_locale)
            for key in ("kicker", "title", "description", "most_common", "top_progressive", "top_chronic", "records")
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
        "participation": {
            "section_kicker": translate("dashboard.participation.section_kicker", locale=active_locale),
            "section_title": translate("dashboard.participation.section_title", locale=active_locale),
            "summary_title": translate("dashboard.participation.summary_title", locale=active_locale),
            "summary_description": translate("dashboard.participation.summary_description", locale=active_locale),
            "previous_year_participants": translate("dashboard.participation.previous_year_participants", locale=active_locale),
            "current_year_participants": translate("dashboard.participation.current_year_participants", locale=active_locale),
            "returners": translate("dashboard.participation.returners", locale=active_locale),
            "new_participants": translate("dashboard.participation.new_participants", locale=active_locale),
            "non_returners": translate("dashboard.participation.non_returners", locale=active_locale),
            "return_rate": translate("dashboard.participation.return_rate", locale=active_locale),
            "open_page": translate("dashboard.participation.open_page", locale=active_locale),
            "measure_title": translate("dashboard.participation.measure_title", locale=active_locale),
            "measure_description": translate("dashboard.participation.measure_description", locale=active_locale),
            "interpretation_title": translate("dashboard.participation.interpretation_title", locale=active_locale),
            "cross_sectional_change": translate("dashboard.participation.cross_sectional_change", locale=active_locale),
            "paired_returner_change": translate("dashboard.participation.paired_returner_change", locale=active_locale),
            "composition_difference": translate("dashboard.participation.composition_difference", locale=active_locale),
            "composition_difference_note": translate("dashboard.participation.composition_difference_note", locale=active_locale),
            "result_denominator_note": translate("dashboard.participation.result_denominator_note", locale=active_locale),
            "group_labels": {
                "previous_overall": translate("dashboard.participation.group_labels.previous_overall", locale=active_locale),
                "current_overall": translate("dashboard.participation.group_labels.current_overall", locale=active_locale),
                "returners_previous": translate("dashboard.participation.group_labels.returners_previous", locale=active_locale),
                "returners_current": translate("dashboard.participation.group_labels.returners_current", locale=active_locale),
                "non_returners": translate("dashboard.participation.group_labels.non_returners", locale=active_locale),
                "new_participants": translate("dashboard.participation.group_labels.new_participants", locale=active_locale),
            },
            "table_columns": {
                "group": translate("dashboard.participation.table_columns.group", locale=active_locale),
                "cohort_size": translate("dashboard.participation.table_columns.cohort_size", locale=active_locale),
                "available_results": translate("dashboard.participation.table_columns.available_results", locale=active_locale),
                "missing_results": translate("dashboard.participation.table_columns.missing_results", locale=active_locale),
                "normal_count": translate("dashboard.participation.table_columns.normal_count", locale=active_locale),
                "normal_percent": translate("dashboard.participation.table_columns.normal_percent", locale=active_locale),
                "borderline_count": translate("dashboard.participation.table_columns.borderline_count", locale=active_locale),
                "borderline_percent": translate("dashboard.participation.table_columns.borderline_percent", locale=active_locale),
                "abnormal_count": translate("dashboard.participation.table_columns.abnormal_count", locale=active_locale),
                "abnormal_percent": translate("dashboard.participation.table_columns.abnormal_percent", locale=active_locale),
                "missing_count": translate("dashboard.participation.table_columns.missing_count", locale=active_locale),
                "missing_percent": translate("dashboard.participation.table_columns.missing_percent", locale=active_locale),
            },
            "caution_low_return_rate": translate("dashboard.participation.caution_low_return_rate", locale=active_locale),
            "caution_small_returner": translate("dashboard.participation.caution_small_returner", locale=active_locale),
            "caution_missing_data": translate("dashboard.participation.caution_missing_data", locale=active_locale),
            "caution_no_participants": translate("dashboard.participation.caution_no_participants", locale=active_locale),
            "caution_non_returner": translate("dashboard.participation.caution_non_returner", locale=active_locale),
            "privacy_note": translate("dashboard.participation.privacy_note", locale=active_locale),
            "executive_summary_label": translate("dashboard.participation.executive_summary_label", locale=active_locale),
            "back_to_dashboard": translate("dashboard.participation.back_to_dashboard", locale=active_locale),
            "dashboard_link": translate("dashboard.participation.dashboard_link", locale=active_locale),
            "department_filter": translate("dashboard.participation.department_filter", locale=active_locale),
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
        "brief_loading": translate("explore.brief_loading", locale=active_locale),
        "brief_load_error": translate("explore.brief_load_error", locale=active_locale),
        "brief_retry": translate("explore.brief_retry", locale=active_locale),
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
        "highest_rate": translate("explore.highest_rate", locale=active_locale),
        "risk_stages": {
            key: translate(f"explore.risk_stages.{key}", locale=active_locale)
            for key in ("persistent_normal_pct", "persistent_borderline_pct", "persistent_abnormal_pct",
                        "deteriorating_pct", "improving_pct", "returned_normal_pct")
        },
        "bmi_overlap_note": translate("explore.bmi_overlap_note", locale=active_locale),
        "back_to_dashboard": translate("explore.back_to_dashboard", locale=active_locale),
        "matched_employees": translate("explore.matched_employees", locale=active_locale),
        "persistent_abnormal_pct": translate("explore.persistent_abnormal_pct", locale=active_locale),
        "deteriorating_pct": translate("explore.deteriorating_pct", locale=active_locale),
        "improving_pct": translate("explore.improving_pct", locale=active_locale),
        "year_pair": translate("explore.year_pair", locale=active_locale),
        "focus": translate("explore.focus", locale=active_locale),
        "no_data": translate("explore.no_data", locale=active_locale),
    }


def build_participation_copy(*, locale: str | None = None) -> dict[str, Any]:
    active_locale = normalize_locale(locale or get_current_locale())
    return {
        "section_kicker": translate("dashboard.participation.section_kicker", locale=active_locale),
        "section_title": translate("dashboard.participation.section_title", locale=active_locale),
        "summary_title": translate("dashboard.participation.summary_title", locale=active_locale),
        "summary_description": translate("dashboard.participation.summary_description", locale=active_locale),
        "previous_year_participants": translate("dashboard.participation.previous_year_participants", locale=active_locale),
        "current_year_participants": translate("dashboard.participation.current_year_participants", locale=active_locale),
        "returners": translate("dashboard.participation.returners", locale=active_locale),
        "new_participants": translate("dashboard.participation.new_participants", locale=active_locale),
        "non_returners": translate("dashboard.participation.non_returners", locale=active_locale),
        "return_rate": translate("dashboard.participation.return_rate", locale=active_locale),
        "open_page": translate("dashboard.participation.open_page", locale=active_locale),
        "measure_title": translate("dashboard.participation.measure_title", locale=active_locale),
        "measure_description": translate("dashboard.participation.measure_description", locale=active_locale),
        "interpretation_title": translate("dashboard.participation.interpretation_title", locale=active_locale),
        "cross_sectional_change": translate("dashboard.participation.cross_sectional_change", locale=active_locale),
        "paired_returner_change": translate("dashboard.participation.paired_returner_change", locale=active_locale),
        "composition_difference": translate("dashboard.participation.composition_difference", locale=active_locale),
        "composition_difference_note": translate("dashboard.participation.composition_difference_note", locale=active_locale),
        "result_denominator_note": translate("dashboard.participation.result_denominator_note", locale=active_locale),
        "group_labels": {
            "previous_overall": translate("dashboard.participation.group_labels.previous_overall", locale=active_locale),
            "current_overall": translate("dashboard.participation.group_labels.current_overall", locale=active_locale),
            "returners_previous": translate("dashboard.participation.group_labels.returners_previous", locale=active_locale),
            "returners_current": translate("dashboard.participation.group_labels.returners_current", locale=active_locale),
            "non_returners": translate("dashboard.participation.group_labels.non_returners", locale=active_locale),
            "new_participants": translate("dashboard.participation.group_labels.new_participants", locale=active_locale),
        },
        "table_columns": {
            "group": translate("dashboard.participation.table_columns.group", locale=active_locale),
            "cohort_size": translate("dashboard.participation.table_columns.cohort_size", locale=active_locale),
            "available_results": translate("dashboard.participation.table_columns.available_results", locale=active_locale),
            "missing_results": translate("dashboard.participation.table_columns.missing_results", locale=active_locale),
            "normal_count": translate("dashboard.participation.table_columns.normal_count", locale=active_locale),
            "normal_percent": translate("dashboard.participation.table_columns.normal_percent", locale=active_locale),
            "borderline_count": translate("dashboard.participation.table_columns.borderline_count", locale=active_locale),
            "borderline_percent": translate("dashboard.participation.table_columns.borderline_percent", locale=active_locale),
            "abnormal_count": translate("dashboard.participation.table_columns.abnormal_count", locale=active_locale),
            "abnormal_percent": translate("dashboard.participation.table_columns.abnormal_percent", locale=active_locale),
            "missing_count": translate("dashboard.participation.table_columns.missing_count", locale=active_locale),
            "missing_percent": translate("dashboard.participation.table_columns.missing_percent", locale=active_locale),
        },
        "caution_low_return_rate": translate("dashboard.participation.caution_low_return_rate", locale=active_locale),
        "caution_small_returner": translate("dashboard.participation.caution_small_returner", locale=active_locale),
        "caution_missing_data": translate("dashboard.participation.caution_missing_data", locale=active_locale),
        "caution_no_participants": translate("dashboard.participation.caution_no_participants", locale=active_locale),
        "caution_non_returner": translate("dashboard.participation.caution_non_returner", locale=active_locale),
        "privacy_note": translate("dashboard.participation.privacy_note", locale=active_locale),
        "executive_summary_label": translate("dashboard.participation.executive_summary_label", locale=active_locale),
        "back_to_dashboard": translate("dashboard.participation.back_to_dashboard", locale=active_locale),
        "dashboard_link": translate("dashboard.participation.dashboard_link", locale=active_locale),
        "department_filter": translate("dashboard.participation.department_filter", locale=active_locale),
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
