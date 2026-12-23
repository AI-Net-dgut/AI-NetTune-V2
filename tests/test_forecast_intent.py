"""同一 AP-03 预览下，区分拒绝方案、仅比较和单目标推荐。"""
import unittest
from tests import test_forecast_audit as audit
from agent_v2.forecast_compare import compare


class TestIntent(unittest.TestCase):
    def setUp(self):
        self.case = audit.TestForecastAudit()
        self.case.setUp()

    def test_no_plans(self):
        for q in ("只分析风险，不给方案", "不推荐方案，只说风险", "暂时不考虑方案，只看风险",
                  "只说风险，暂时不要给我推荐方案", "不需要任何优化建议",
                  "只看风险，不展示候选方案", "不用给我方案", "无需提供处理建议"):
            with self.subTest(q=q):
                d = self.case.run_case(q)
                self.assertFalse(d["plans"])
                self.assertFalse(d["presentation"]["recommendations"])
                self.assertNotIn("建议优先复核", d["answer"])
                self.assertTrue(d["plan_absent_reason"])

    def test_compare_only(self):
        for q in ("只比较方案，不要推荐", "对比两个方案，不推荐方案", "只比较方案，不排名", "只比较，不推荐方案"):
            with self.subTest(q=q):
                c = self.case
                text, info = compare(q, c.d, c.raw, c.cards)
                self.assertEqual(info["status"], "compared")
                self.assertEqual(info["ranking"], [])
                self.assertIsNone(info["recommended_id"])
                self.assertIn("方案2", text)
                d = c.run_case(q)
                self.assertEqual(len(d["plans"]), 2)
                self.assertFalse(d["presentation"]["recommendations"])

    def test_no_scheme_specific_constraint(self):
        d = self.case.run_case("不调整发射功率，比较两个方案")
        self.assertEqual(len(d["plans"]), 2)
        self.assertNotIn("建议优先复核", d["answer"])

    def test_positive(self):
        d = self.case.run_case("优先提升吞吐量，请给我推荐方案")
        self.assertIn("建议优先复核「方案1」", d["answer"])
        self.assertEqual(len(d["plans"]), 2)
