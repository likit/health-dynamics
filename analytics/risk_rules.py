from __future__ import annotations

from math import isfinite
from typing import Any

BMI_NORMAL_MIN = 18.5
BMI_OVERWEIGHT_MIN = 23
BMI_OBESITY_MIN = 25
BMI_OBESITY_II_MIN = 30
BMI_CATEGORIES = (
    ("underweight", "Underweight", "น้ำหนักต่ำกว่าเกณฑ์", f"< {BMI_NORMAL_MIN:g}"),
    ("healthy_weight", "Healthy weight", "สมส่วน", f"{BMI_NORMAL_MIN:g} ≤ x < {BMI_OVERWEIGHT_MIN:g}"),
    ("overweight", "Overweight", "น้ำหนักเกิน", f"{BMI_OVERWEIGHT_MIN:g} ≤ x < {BMI_OBESITY_MIN:g}"),
    ("obesity_i", "Obesity class I", "โรคอ้วนระดับที่ 1", f"{BMI_OBESITY_MIN:g} ≤ x < {BMI_OBESITY_II_MIN:g}"),
    ("obesity_ii", "Obesity class II", "โรคอ้วนระดับที่ 2", f"≥ {BMI_OBESITY_II_MIN:g}"),
)
BMI_ABNORMAL_CATEGORIES = {"underweight", "obesity_i", "obesity_ii"}

THRESHOLD_RULES = {
    "Gluc": {"normal_max": 99, "borderline_max": 125},
    "LDL": {"normal_max": 99, "borderline_max": 159},
    "TG": {"normal_max": 149, "borderline_max": 199},
    "Chol": {"normal_max": 199, "borderline_max": 239},
    "BMI": {"normal_max": BMI_OVERWEIGHT_MIN, "borderline_max": BMI_OBESITY_MIN},
    "AST": {"normal_max": 40, "borderline_max": 80},
    "ALT": {"normal_max": 40, "borderline_max": 80},
    "CRE": {"normal_max": 1.2, "borderline_max": 1.5},
    "Uric": {"normal_max": 7.0, "borderline_max": 8.5},
    "HDL": {"normal_min": 60, "borderline_min": 40},
}

HIGHER_IS_BETTER = {"HDL"}


def classify_screening_bp(systolic, diastolic):
    if not all(value is not None and isfinite(value) and value > 0 for value in (systolic, diastolic)):
        return "unknown"
    if systolic >= 140 or diastolic >= 90:
        return "abnormal"
    if systolic >= 130 or diastolic >= 80:
        return "borderline"
    return "normal"


def classify_bmi_category(value: float) -> str:
    if not isfinite(value) or value <= 0:
        return "unknown"
    if value < BMI_NORMAL_MIN:
        return "underweight"
    if value < BMI_OVERWEIGHT_MIN:
        return "healthy_weight"
    if value < BMI_OBESITY_MIN:
        return "overweight"
    if value < BMI_OBESITY_II_MIN:
        return "obesity_i"
    return "obesity_ii"


def classify_status(measure_code: str, value: Any) -> str:
    if value is None:
        return "unknown"

    try:
        numeric_value = float(value)
    except (TypeError, ValueError):
        return "unknown"

    if measure_code == "BMI":
        category = classify_bmi_category(numeric_value)
        if category in BMI_ABNORMAL_CATEGORIES:
            return "abnormal"
        return {"healthy_weight": "normal", "overweight": "borderline"}.get(category, "unknown")

    rules = THRESHOLD_RULES.get(measure_code)
    if rules is None:
        return "unknown"

    if measure_code in HIGHER_IS_BETTER:
        normal_min = rules["normal_min"]
        borderline_min = rules["borderline_min"]
        if numeric_value >= normal_min:
            return "normal"
        if numeric_value >= borderline_min:
            return "borderline"
        return "abnormal"

    normal_max = rules["normal_max"]
    borderline_max = rules["borderline_max"]
    if numeric_value <= normal_max:
        return "normal"
    if numeric_value <= borderline_max:
        return "borderline"
    return "abnormal"
