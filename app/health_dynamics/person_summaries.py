from __future__ import annotations

import hashlib
import json
import logging
from datetime import date

from analytics.llm_client import generate_person_health_summary
from app import db
from app.health_dynamics.localization import DEFAULT_LOCALE, normalize_locale, translate
from app.models import PersonHealthSummary

logger = logging.getLogger(__name__)


def ensure_person_health_summary_table() -> None:
    db.metadata.create_all(bind=db.engine, tables=[PersonHealthSummary.__table__])


def calculate_person_summary_signature(
    *, person_key: int, checkup_date: date, concerns: list[dict], locale: str
) -> str:
    payload = {
        "person_key": person_key,
        "checkup_date": checkup_date.isoformat(),
        "locale": locale,
        "concerns": [
            {
                "code": row["code"],
                "value": row["value"],
                "unit": row["unit"],
                "status": row["status"],
            }
            for row in concerns
        ],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def deterministic_person_summary(concerns: list[dict], *, locale: str) -> str:
    labels = ", ".join(row["name"] for row in concerns)
    return translate("person.ai_summary.fallback", locale=locale, concerns=labels)


def load_or_create_person_health_summary(
    *,
    person_key: int,
    checkup_date: date,
    concerns: list[dict],
    base_url: str | None,
    model: str | None,
    api_key: str | None,
    locale: str = DEFAULT_LOCALE,
) -> dict | None:
    if not concerns:
        return None

    active_locale = normalize_locale(locale)
    ensure_person_health_summary_table()
    signature = calculate_person_summary_signature(
        person_key=person_key,
        checkup_date=checkup_date,
        concerns=concerns,
        locale=active_locale,
    )
    existing = PersonHealthSummary.query.filter_by(
        person_key=person_key,
        checkup_date=checkup_date,
        locale=active_locale,
        data_signature=signature,
    ).first()
    if existing is not None:
        return serialize_person_summary(existing)

    try:
        summary_text, model_name = generate_person_health_summary(
            concerns,
            checkup_date=checkup_date.isoformat(),
            base_url=base_url,
            model=model,
            api_key=api_key,
            locale=active_locale,
        )
        generation_status = "generated"
    except Exception as exc:
        logger.warning("Person health summary generation failed; using fallback: %s", exc)
        summary_text = deterministic_person_summary(concerns, locale=active_locale)
        model_name = "deterministic-fallback"
        generation_status = "fallback"

    record = PersonHealthSummary(
        person_key=person_key,
        checkup_date=checkup_date,
        locale=active_locale,
        summary_text=summary_text,
        model_name=model_name,
        generation_status=generation_status,
        data_signature=signature,
    )
    db.session.add(record)
    db.session.commit()
    return serialize_person_summary(record)


def serialize_person_summary(record: PersonHealthSummary) -> dict:
    return {
        "summary_text": record.summary_text,
        "model_name": record.model_name,
        "generation_status": record.generation_status,
        "created_at": record.created_at,
    }
