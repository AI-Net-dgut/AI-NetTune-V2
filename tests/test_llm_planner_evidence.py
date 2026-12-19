
import unittest
from unittest.mock import patch

from agent_v2.llm_planner import create_llm_planner


class TestPlannerEvidence(unittest.TestCase):

    @patch("agent_v2.llm_planner.call_llm_chat")
    @patch(
        "agent_v2.llm_planner.parse_unified_response",
        return_value={
            "type": "final",
            "answer": "依据 E001，查询完成。"
        }
    )
    def test_evidence_is_passed_to_llm(
        self, mock_parse, mock_call
    ):
        mock_call.return_value = '{"type":"final"}'

        planner = create_llm_planner()

        evidence = [{
            "evidence_id": "E001",
            "tool_name": "query_kpi",
            "status": "success",
            "data": {"reply": "RSRP均值-91.5dBm"}
        }]

        planner({
            "user_request": "查询校园网络",
            "context": {},
            "history": [],
            "evidence": evidence,
            "evidence_summary": {
                "total": 1,
                "successful": 1,
                "failed": 0,
                "evidence_ids": ["E001"]
            },
            "available_tools": [],
            "step": 2,
            "max_steps": 6
        })

        sent_message = mock_call.call_args.kwargs[
            "user_message"
        ]

        self.assertIn("E001", sent_message)
        self.assertIn("-91.5", sent_message)
        self.assertIn("evidence_summary", sent_message)


if __name__ == "__main__":
    unittest.main()
