from __future__ import annotations

import unittest

from analytics.executive_narrative import (
    build_deterministic_perspective,
    validate_narrative_evidence,
    validate_narrative_shape,
)


def finding(measure="BMI", pattern="persistent_abnormal", *, transition=41.3, previous=44.9, latest=46.4):
    return {
        "measure": measure,
        "year_over_year_pattern": pattern,
        "severity_band": "high",
        "matched_cohort": {"n": 4986},
        "paired_transitions_percent": {
            "remained_abnormal": transition,
            "moved_toward_higher_risk": 12.0,
            "moved_toward_lower_risk": 8.0,
        },
        "matched_prevalence": {
            "previous_year": 2025, "previous_percent": previous,
            "latest_year": 2026, "latest_percent": latest,
            "change_percentage_points": round(latest - previous, 2),
        },
        "multi_year_patterns": {},
        "caveat": None,
    }


def evidence(findings, long_term=None, demographics=None):
    return {
        "protocol_version": "1.3.0",
        "reporting_year": 2026,
        "findings": findings,
        "longitudinal_by_measure": long_term or {},
        "demographic_findings": demographics or [],
    }


class ExecutiveNarrativeGoldenTestCase(unittest.TestCase):
    def test_persistent_abnormality_with_deterioration(self):
        rows = [finding("BMI", "persistent_abnormal"), finding("LDL", "deteriorating")]
        text = build_deterministic_perspective(evidence(rows, {
            "BMI": {"Chronic High Risk": 20}, "LDL": {"Emerging Risk": 10},
        }))
        self.assertIn("persistent abnormality in BMI", text)
        self.assertIn("deterioration in LDL", text)
        self.assertIn("sustained risk in BMI", text)
        self.assertIn("emerging risk in LDL", text)
        self.assertIn("Prioritize a focused prevention review", text)
        self.assertNotIn("41.3%", text)
        valid, issues = validate_narrative_shape(text)
        self.assertTrue(valid, issues)

    def test_persistence_can_coexist_with_improvement(self):
        row = finding("BMI", "persistent_abnormal")
        row["paired_transitions_percent"]["moved_toward_lower_risk"] = 18.0
        text = "BMI remained in an abnormal category, while some participants moved toward a more favorable category. Among 4,986 employees measured in both years, 41.3% remained in an abnormal BMI category. Organization-wide prevention and monitoring remain appropriate."
        valid, issues = validate_narrative_evidence(text, evidence([row]))
        self.assertTrue(valid, issues)

    def test_persistent_abnormality_can_coexist_with_increasing_prevalence(self):
        row = finding("BMI", "persistent_abnormal")
        text = ("Among returning employees, 41.3% remained in an abnormal BMI category, "
            "while abnormal BMI prevalence increased. "
            "Persistence and annual prevalence describe different aspects of the matched group. "
            "Multi-year histories show a chronic pattern. "
            "Organization-wide prevention and monitoring remain appropriate.")
        valid, issues = validate_narrative_evidence(text, evidence([row], {"BMI": {"Chronic High Risk": 50}}))
        self.assertTrue(valid, issues)

    def test_prevalence_direction_cannot_be_reversed(self):
        row = finding("BMI", "persistent_abnormal", previous=46.4, latest=44.9)
        text = ("Among 4,986 employees measured in both years, 41.3% remained in an abnormal BMI category, "
            "while matched-cohort BMI prevalence increased from 46.4% in 2025 to 44.9% in 2026. "
            "Multi-year histories show chronic patterns. Organization-wide prevention remains appropriate.")
        valid, issues = validate_narrative_evidence(text, evidence([row], {"BMI": {"Chronic High Risk": 50}}))
        self.assertFalse(valid)
        self.assertTrue(any("direction is reversed" in issue for issue in issues))

    def test_emerging_risk_is_distinct_from_year_over_year_pattern(self):
        row = finding("TG", "mixed")
        text = build_deterministic_perspective(evidence([row], {"TG": {"Emerging Risk": 12}}))
        self.assertIn("emerging risk in triglyceride levels", text)

    def test_stable_multi_year_pattern_is_named(self):
        row = finding("BMI", "mixed")
        text = build_deterministic_perspective(evidence([row], {"BMI": {"Stable Healthy": 80}}))
        self.assertIn("stable healthy pattern for BMI", text)

    def test_conflicting_short_and_long_term_trends_are_flagged(self):
        row = finding("LDL", "improving")
        text = build_deterministic_perspective(evidence([row], {"LDL": {"Chronic High Risk": 15}}))
        self.assertIn("sustained risk in LDL, despite recent improvement", text)

    def test_distinct_populations_are_labeled(self):
        row = finding("LDL", "deteriorating")
        demo = [{"measure": "LDL", "dimension": "age_group", "higher_percent": 40.0,
                 "lower_percent": 18.0, "difference_percentage_points": 22.0,
                 "higher_denominator": 200, "lower_denominator": 300,
                 "higher_group": "50+", "lower_group": "Under 30"}]
        text = build_deterministic_perspective(evidence([row], demographics=demo))
        self.assertIn("deterioration in LDL", text)
        self.assertIn("workforce-level signals", text)

    def test_missing_evidence_does_not_allow_numbers_or_claims(self):
        text = build_deterministic_perspective(evidence([]))
        valid, issues = validate_narrative_evidence(text, evidence([]))
        self.assertTrue(valid, issues)
        invalid, issues = validate_narrative_evidence("BMI improved by 25%.", evidence([]))
        self.assertFalse(invalid)
        self.assertTrue(any("Unsupported" in issue for issue in issues))

    def test_demographic_disparity_numbers_must_be_supported(self):
        row = finding("LDL", "deteriorating")
        demo = [{"measure": "LDL", "dimension": "age_group", "higher_percent": 40.0,
                 "lower_percent": 18.0, "difference_percentage_points": 22.0,
                 "higher_denominator": 200, "lower_denominator": 300,
                 "higher_group": "50+", "lower_group": "Under 30"}]
        structured = evidence([row], demographics=demo)
        valid, issues = validate_narrative_evidence("LDL levels are deteriorating. Abnormal LDL results were 40% among older adults. Organization-wide prevention and monitoring remain appropriate.", structured)
        self.assertTrue(valid, issues)
        invalid, issues = validate_narrative_evidence("Abnormal LDL results were 50% among older adults.", structured)
        self.assertFalse(invalid)

    def test_summary_rejects_a_list_of_numeric_details(self):
        row = finding("BMI")
        text = ("BMI remained abnormal among 4,986 employees, with 41.3% persistence and prevalence rising "
            "from 44.9% in 2025 to 46.4% in 2026. Chronic risk remains a concern. "
            "Organization-wide prevention and monitoring remain appropriate.")
        valid, issues = validate_narrative_evidence(text, evidence([row], {"BMI": {"Chronic High Risk": 50}}))
        self.assertFalse(valid)
        self.assertTrue(any("too many numeric details" in issue for issue in issues))

    def test_shape_enforces_single_paragraph_and_sentence_count(self):
        paragraph = " ".join([
            "The workforce faces persistent health concerns that merit continued attention from leadership.",
            "Long-term patterns reinforce sustained risk across the highest priority measures.",
            "A focused prevention review can help leaders choose a proportionate next step.",
            "Repeat assessment will show whether these patterns continue at the next review.",
        ])
        valid, issues = validate_narrative_shape(paragraph)
        self.assertTrue(valid, issues)
        invalid, issues = validate_narrative_shape(paragraph + "\nSecond paragraph.")
        self.assertFalse(invalid)


if __name__ == "__main__":
    unittest.main()
