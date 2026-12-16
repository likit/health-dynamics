from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass

from sqlalchemy import text

from app import db
from app.health_dynamics.brief_diagnostics import classify_brief_diagnostic
from app.health_dynamics.localization import (
    DEFAULT_LOCALE,
    normalize_locale,
    translate,
)
from app.models import ExecutiveBrief
from app.health_dynamics.explorations import build_exploration_actions
from app.health_dynamics.insight_rules import (
    build_fallback_executive_brief,
    build_verified_insight_payload,
    build_verified_insight_packets,
    select_top_priority_insights,
)
from analytics.brief_format import parse_brief_sections, missing_brief_sections
from analytics.llm_client import LocalLLMError, generate_dashboard_summary
from analytics.demographic_context import build_demographic_health_context
from analytics.executive_narrative import (
    NARRATIVE_PROTOCOL_VERSION,
    build_deterministic_perspective,
    build_longitudinal_measure_summary,
    build_narrative_evidence,
    validate_narrative_evidence,
    validate_narrative_shape,
)


UNAVAILABLE_BRIEF = {
    "available": False,
    "headline": "Year-over-year briefing requires at least two checkup years. Current dashboard shows available cross-sectional results.",
    "executive_summary": "",
    "why_it_matters": "",
    "suggested_next_exploration": [],
    "generation_status": "failed",
    "validation_status": "failed",
    "model_name": None,
    "data_signature": None,
}


@dataclass
class ExecutiveBriefResult:
    available: bool
    headline: str
    executive_summary: str
    why_it_matters: str
    suggested_next_exploration: list[str]
    generation_status: str
    validation_status: str
    model_name: str | None
    data_signature: str | None


def ensure_executive_brief_table() -> None:
    db.metadata.create_all(bind=db.engine, tables=[ExecutiveBrief.__table__])
    existing_columns = {
        row[1]
        for row in db.session.execute(text("PRAGMA table_info(executive_brief)"))
    }
    if "locale" not in existing_columns:
        db.session.execute(text("ALTER TABLE executive_brief ADD COLUMN locale VARCHAR(8)"))
    if "diagnostic_code" not in existing_columns:
        db.session.execute(text("ALTER TABLE executive_brief ADD COLUMN diagnostic_code VARCHAR(64)"))
    if "diagnostic_message" not in existing_columns:
        db.session.execute(text("ALTER TABLE executive_brief ADD COLUMN diagnostic_message TEXT"))
    if "visual_recommendation_json" not in existing_columns:
        db.session.execute(text("ALTER TABLE executive_brief ADD COLUMN visual_recommendation_json TEXT"))
    db.session.execute(text("UPDATE executive_brief SET locale = 'en' WHERE locale IS NULL OR locale = ''"))
    db.session.commit()


def build_dashboard_verified_insights(yoy_brief: dict) -> list[dict]:
    return select_top_priority_insights(
        build_verified_insight_packets(
            matched_cohort_comparison=yoy_brief.get("matched_cohort_comparison", []),
            trajectory_measure_summary=yoy_brief.get("trajectory_measure_summary", []),
        ),
        limit=3,
    )


def calculate_data_signature(*, year: int, brief_type: str, insight_packets: list[dict], locale: str, previous_year: int | None = None, organization_id: str | None = None, demographic_context: dict | None = None, narrative_evidence: dict | None = None) -> str:
    serialized = json.dumps(
        {
            "year": year,
            "previous_year": previous_year,
            **({"organization_id": organization_id} if organization_id is not None else {}),
            "brief_type": brief_type,
            "insight_packets": insight_packets,
            "demographic_context": demographic_context or {"available": False, "findings": []},
            "narrative_evidence": narrative_evidence or {},
            "narrative_protocol_version": NARRATIVE_PROTOCOL_VERSION,
            "locale": normalize_locale(locale),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()



def serialize_brief_record(record: ExecutiveBrief, *, locale: str | None = None) -> dict:
    active_locale = normalize_locale(locale)
    generation_status, validation_status = normalize_executive_brief_statuses(
        model_name=record.model_name,
        generation_status=record.generation_status,
        validation_status=record.validation_status,
    )
    diagnostic_code, diagnostic_message = classify_brief_diagnostic(
        generation_status=generation_status,
        model_name=record.model_name,
        stored_code=record.diagnostic_code,
        stored_message=record.diagnostic_message,
    )
    suggestions = []
    insight_packets = []
    if record.suggested_next_exploration:
        try:
            suggestions = json.loads(record.suggested_next_exploration)
        except json.JSONDecodeError:
            suggestions = []
    if record.insight_packets_json:
        try:
            insight_packets = json.loads(record.insight_packets_json)
        except json.JSONDecodeError:
            insight_packets = []

    return {
        "available": True,
        "narrative_protocol_version": NARRATIVE_PROTOCOL_VERSION,
        "headline": record.headline or "",
        "executive_summary": record.executive_summary or "",
        "why_it_matters": record.why_it_matters or "",
        "suggested_next_exploration": suggestions,
        "insight_packets": insight_packets,
        "locale": normalize_locale(record.locale or active_locale),
        "exploration_actions": build_exploration_actions(insight_packets, record.year, locale=active_locale),
        "generation_status": generation_status,
        "validation_status": validation_status,
        "model_name": record.model_name,
        "diagnostic_code": diagnostic_code,
        "diagnostic_message": diagnostic_message,
        "data_signature": record.data_signature,
    }


def normalize_executive_brief_statuses(
    *,
    model_name: str | None,
    generation_status: str,
    validation_status: str,
) -> tuple[str, str]:
    is_fallback = generation_status == "fallback" or (
        bool(model_name) and (model_name == "deterministic-fallback" or model_name.endswith("(fallback)"))
    )
    if is_fallback and validation_status == "failed":
        return "fallback", "passed"
    return generation_status, validation_status


def load_or_create_executive_brief(
    *,
    yoy_brief: dict,
    base_url: str | None,
    model: str | None,
    api_key: str | None,
    locale: str = DEFAULT_LOCALE,
    brief_type: str = "executive_dashboard",
    organization_id: str | None = None,
    organization_key: int | None = None,
    minimum_cell_size: int = 5,
    force_regenerate: bool = False,
    on_token=None,
    on_preview=None,
) -> dict:
    active_locale = normalize_locale(locale)
    ensure_executive_brief_table()

    if not yoy_brief.get("available"):
        unavailable = dict(UNAVAILABLE_BRIEF)
        unavailable["headline"] = translate("dashboard.brief.no_data", locale=active_locale)
        return unavailable

    latest_year = yoy_brief["latest_year"]
    insight_packets = build_dashboard_verified_insights(yoy_brief)
    if not insight_packets:
        unavailable = dict(UNAVAILABLE_BRIEF)
        unavailable["headline"] = translate("dashboard.brief.no_data", locale=active_locale)
        return unavailable

    demographic_context = build_demographic_health_context(
        year=latest_year,
        organization_key=organization_key,
        locale=active_locale,
        minimum_cell_size=minimum_cell_size,
        measure_codes=[packet["metric"] for packet in insight_packets],
    )
    longitudinal_summary = build_longitudinal_measure_summary(
        year=latest_year,
        organization_key=organization_key,
        measure_codes=[packet["metric"] for packet in insight_packets],
    )
    narrative_evidence = build_narrative_evidence(
        insight_packets,
        previous_year=yoy_brief.get("previous_year"),
        latest_year=latest_year,
        demographic_context=demographic_context,
        longitudinal_summary=longitudinal_summary,
        department_attention=yoy_brief.get("department_attention", []),
        suggested_explorations=yoy_brief.get("suggested_explorations", []),
        minimum_cell_size=minimum_cell_size,
        locale=active_locale,
    )
    narrative_evidence["longitudinal_by_measure"] = longitudinal_summary.get("by_measure", {})
    verified_payload = build_verified_insight_payload(
        insight_packets,
        latest_year=yoy_brief.get("latest_year"),
        previous_year=yoy_brief.get("previous_year"),
        demographic_context=demographic_context,
        narrative_evidence=narrative_evidence,
    )
    data_signature = calculate_data_signature(
        year=latest_year,
        organization_id=organization_id,
        previous_year=yoy_brief.get("previous_year"),
        brief_type=brief_type,
        insight_packets=insight_packets,
        locale=active_locale,
        demographic_context=demographic_context,
        narrative_evidence=narrative_evidence,
    )

    diagnostic_code = None
    diagnostic_message = None

    if not force_regenerate:
        existing = ExecutiveBrief.query.filter_by(
            organization_id=organization_id,
            year=latest_year,
            brief_type=brief_type,
            locale=active_locale,
            data_signature=data_signature,
        ).first()
        if existing is not None:
            return serialize_brief_record(existing, locale=active_locale)

    if on_preview is not None:
        on_preview(build_deterministic_perspective(narrative_evidence, locale=active_locale))

    try:
        summary_text, model_name = generate_dashboard_summary(
            verified_payload,
            base_url=base_url,
            model=model,
            api_key=api_key,
            locale=active_locale,
            on_token=on_token,
        )
        generation_status = "fallback" if model_name and model_name.endswith("(fallback)") else "generated"
        validation_status = "passed"
        diagnostic_code, diagnostic_message = classify_brief_diagnostic(
            generation_status=generation_status,
            model_name=model_name,
        )
    except LocalLLMError as exc:
        summary_text = build_fallback_executive_brief(insight_packets, locale=active_locale)
        model_name = "deterministic-fallback"
        generation_status = "fallback"
        validation_status = "passed"
        diagnostic_code, diagnostic_message = classify_brief_diagnostic(
            generation_status=generation_status,
            model_name=model_name,
            error_message=str(exc),
        )
    except Exception as exc:
        db.session.rollback()
        logging.getLogger(__name__).exception("Executive brief generation failed; using deterministic fallback")
        summary_text = build_fallback_executive_brief(insight_packets, locale=active_locale)
        model_name = "deterministic-fallback"
        generation_status = "fallback"
        validation_status = "passed"
        diagnostic_code = "executive_brief_generation_failed"
        diagnostic_message = (
            "ไม่สามารถสร้างสรุปด้วย AI ได้ จึงแสดงสรุปจากข้อมูลที่ตรวจสอบแล้วแทน"
            if active_locale == "th" else
            "AI summary generation failed, so a summary based on verified data is shown instead."
        )

    sections = parse_brief_sections(summary_text)
    if missing_brief_sections(summary_text):
        sections = parse_brief_sections(build_fallback_executive_brief(insight_packets, locale=active_locale))
        generation_status = "fallback"
        validation_status = "passed"
        model_name = "deterministic-fallback"
        diagnostic_code, diagnostic_message = classify_brief_diagnostic(
            generation_status=generation_status,
            model_name=model_name,
            parse_failed=True,
        )

    perspective_valid, perspective_issues = validate_narrative_shape(sections["executive_summary"], locale=active_locale)
    evidence_valid, evidence_issues = validate_narrative_evidence(sections["executive_summary"], narrative_evidence)
    if (not perspective_valid or not evidence_valid) and generation_status == "generated":
        sections["executive_summary"] = build_deterministic_perspective(narrative_evidence, locale=active_locale)
        generation_status = "fallback"
        validation_status = "passed"
        model_name = f"{model_name} (fallback)" if model_name else "deterministic-fallback"
        diagnostic_code, diagnostic_message = classify_brief_diagnostic(
            generation_status="fallback",
            model_name=model_name,
        )

    if generation_status == "fallback" or (model_name and model_name.endswith("(fallback)")):
        sections["executive_summary"] = build_deterministic_perspective(narrative_evidence, locale=active_locale)

    generation_status, validation_status = normalize_executive_brief_statuses(
        model_name=model_name,
        generation_status=generation_status,
        validation_status=validation_status,
    )

    record = ExecutiveBrief.query.filter_by(
        organization_id=organization_id,
        year=latest_year,
        brief_type=brief_type,
        locale=active_locale,
    ).first()
    if record is None:
        record = ExecutiveBrief(
            organization_id=organization_id,
            year=latest_year,
            brief_type=brief_type,
            locale=active_locale,
        )
        db.session.add(record)

    record.headline = sections["headline"]
    record.executive_summary = sections["executive_summary"]
    record.why_it_matters = sections["why_it_matters"]
    record.suggested_next_exploration = json.dumps(sections["suggested_next_exploration"])
    record.insight_packets_json = json.dumps(insight_packets, sort_keys=True)
    record.visual_recommendation_json = None
    record.model_name = model_name
    record.generation_status = generation_status
    record.validation_status = validation_status
    record.diagnostic_code = diagnostic_code
    record.diagnostic_message = diagnostic_message
    record.data_signature = data_signature
    db.session.commit()

    return serialize_brief_record(record, locale=active_locale)
