import unittest
from unittest.mock import patch

from analytics.llm_client import (
    LocalLLMClient,
    LocalLLMError,
    answer_dashboard_question,
    build_client,
    generate_dashboard_summary,
)
from analytics.executive_narrative import build_deterministic_perspective
from config import Config


class BuildClientTests(unittest.TestCase):
    def test_executive_perspective_retries_with_validation_feedback(self):
        packet = {
            "metric": "BMI", "pattern": "persistent_abnormal", "severity": "high",
            "message": "Persistent BMI abnormality is a leading concern.",
            "allowed_terms": ["persistent", "remained abnormal"],
            "forbidden_terms": ["worsening", "deteriorating", "increased"],
            "recommended_drilldown": ["department", "age_group"], "caveat": None,
            "evidence": {
                "persistent_abnormal_pct": 41.3, "deteriorating_pct": 8.0, "improving_pct": 6.0,
                "paired_n": 4986, "matched_previous_abnormal_pct": 44.9,
                "matched_latest_abnormal_pct": 46.4, "matched_delta_percentage_points": 1.5,
            },
        }
        narrative_evidence = {
            "protocol_version": "1.3.0", "reporting_year": 2026,
            "findings": [{
                "measure": "BMI", "year_over_year_pattern": "persistent_abnormal",
                "matched_cohort": {"n": 4986},
                "paired_transitions_percent": {"remained_abnormal": 41.3, "moved_toward_higher_risk": 8.0, "moved_toward_lower_risk": 6.0},
                "matched_prevalence": {"previous_year": 2025, "previous_percent": 44.9, "latest_year": 2026, "latest_percent": 46.4, "change_percentage_points": 1.5},
            }],
            "longitudinal_by_measure": {"BMI": {"Chronic High Risk": 100}},
            "demographic_findings": [],
        }
        perspective = build_deterministic_perspective(narrative_evidence)
        valid_response = (
            "Headline:\nPersistent BMI findings remain an important workforce concern.\n\n"
            f"Executive Summary:\n{perspective}\n\n"
            "Why It Matters:\nA sustained population pattern supports ongoing planning.\n\n"
            "Suggested Next Exploration:\n- Review available workforce health indicators."
        )
        invalid_response = (
            "Headline:\nA concern.\n\nExecutive Summary:\nToo short.\n\n"
            "Why It Matters:\nReview it.\n\nSuggested Next Exploration:\n- Review results."
        )
        with (
            patch.object(Config, "SCB_TYPHOON_API_KEY", ""),
            patch.object(LocalLLMClient, "chat", side_effect=[invalid_response, valid_response]) as chat,
        ):
            summary, _ = generate_dashboard_summary({
                "verified_insights": [packet], "latest_year": 2026, "previous_year": 2025,
                "narrative_evidence": narrative_evidence,
            }, base_url="http://localhost:11434/v1", model="local-test", api_key="ollama")

        self.assertEqual(summary, valid_response)
        self.assertEqual(chat.call_count, 2)
        self.assertIn("Validation feedback to correct", chat.call_args_list[1].kwargs["system_prompt"])

    def test_brief_retries_response_with_missing_sections(self):
        complete = (
            "Headline:\nA finding\nExecutive Summary:\nA summary\n"
            "Why It Matters:\nA reason\nSuggested Next Exploration:\n- Investigate"
        )
        with (
            patch.object(Config, "SCB_TYPHOON_API_KEY", ""),
            patch.object(LocalLLMClient, "chat", side_effect=["Unstructured prose", complete]) as chat,
            patch("analytics.llm_client.validate_generated_summary", return_value=(True, [])),
        ):
            summary, _ = generate_dashboard_summary({"verified_insights": []},
                base_url="http://localhost:11434/v1", model="local-test", api_key="ollama")
        self.assertEqual(summary, complete)
        self.assertEqual(chat.call_count, 2)

    def test_thai_dashboard_answer_requires_direct_thai_output(self):
        with (
            patch.object(Config, "SCB_TYPHOON_API_KEY", ""),
            patch.object(LocalLLMClient, "chat", return_value="ประเด็นสำคัญ: ควรติดตาม BMI") as mock_chat,
        ):
            answer, _ = answer_dashboard_question(
                "ผู้บริหารควรสำรวจอะไรต่อไป?",
                {"summary": "context"},
                base_url="http://localhost:11434/v1",
                model="local-test",
                api_key="ollama",
                locale="th",
            )

        self.assertEqual(answer, "ประเด็นสำคัญ: ควรติดตาม BMI")
        system_prompt = mock_chat.call_args.kwargs["system_prompt"]
        user_prompt = mock_chat.call_args.kwargs["user_prompt"]
        self.assertIn("ตอบเป็นภาษาไทยทั้งหมดเท่านั้น", system_prompt)
        self.assertIn("ตอบคำถามของผู้ใช้โดยตรง", system_prompt)
        self.assertIn("ไม่ต้องแบ่งคำตอบเป็นหัวข้อ", system_prompt)
        self.assertNotIn("Headline, What Changed", system_prompt)
        self.assertTrue(user_prompt.startswith("ตอบคำถามต่อไปนี้เป็นภาษาไทยเท่านั้น"))

    def test_prefers_typhoon_when_api_key_is_available(self):
        with (
            patch.object(Config, "SCB_TYPHOON_API_KEY", "typhoon-secret"),
            patch.object(Config, "TYPHOON_BASE_URL", "https://typhoon.example/v1"),
            patch.object(Config, "TYPHOON_MODEL", "typhoon-test"),
        ):
            client = build_client(
                base_url="http://localhost:11434/v1",
                model="local-test",
                api_key="ollama",
            )

        self.assertEqual(client.base_url, "https://typhoon.example/v1")
        self.assertEqual(client.model, "typhoon-test")
        self.assertEqual(client.api_key, "typhoon-secret")

    def test_uses_local_llm_when_typhoon_api_key_is_unavailable(self):
        with patch.object(Config, "SCB_TYPHOON_API_KEY", "  "):
            client = build_client(
                base_url="http://localhost:11434/v1",
                model="local-test",
                api_key="ollama",
            )

        self.assertEqual(client.base_url, "http://localhost:11434/v1")
        self.assertEqual(client.model, "local-test")
        self.assertEqual(client.api_key, "ollama")

    def test_executive_brief_falls_back_to_local_when_typhoon_fails(self):
        local_summary = (
            "Headline:\nสรุปประเด็นหลัก\n\n"
            "Executive Summary:\nสรุปสุขภาพบุคลากร\n\n"
            "Why It Matters:\nผู้บริหารควรติดตาม\n\n"
            "Suggested Next Exploration:\n- ตรวจสอบข้อมูลเพิ่มเติม"
        )
        with (
            patch.object(Config, "SCB_TYPHOON_API_KEY", "typhoon-secret"),
            patch.object(Config, "TYPHOON_BASE_URL", "https://typhoon.example/v1"),
            patch.object(Config, "TYPHOON_MODEL", "typhoon-test"),
            patch.object(LocalLLMClient, "chat", side_effect=[LocalLLMError("Typhoon unavailable"), local_summary]) as mock_chat,
            patch("analytics.llm_client.validate_generated_summary", return_value=(True, [])),
        ):
            summary, model = generate_dashboard_summary(
                {"verified_insights": []},
                base_url="http://localhost:11434/v1",
                model="local-test",
                api_key="ollama",
                locale="th",
            )

        self.assertEqual(summary, local_summary)
        self.assertEqual(model, "local-test")
        self.assertEqual(mock_chat.call_count, 2)


if __name__ == "__main__":
    unittest.main()
