import unittest
from unittest.mock import patch

from analytics.llm_client import (
    LocalLLMClient,
    LocalLLMError,
    answer_dashboard_question,
    build_client,
    generate_dashboard_summary,
)
from config import Config


class BuildClientTests(unittest.TestCase):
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
            "Executive Summary:\nสรุปสุขภาพประชากร\n\n"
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
