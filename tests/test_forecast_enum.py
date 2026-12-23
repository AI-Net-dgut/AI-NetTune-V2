import unittest
from tests import test_forecast_compare as fixture
from tests.test_forecast_stability import sample
from scripts.check_v2_forecast_stability import judge
from agent_v2.forecast_compare import compare


class TestEnum(unittest.TestCase):
    def setUp(self):
        self.c = fixture.TestCompare()
        self.c.setUp()
        self.c.d["risk"]["alerts"][0].update(type="congestion", target="AP-01")
        for p in self.c.raw:
            p["objectIds"] = ["AP-01"]
            p["basis"]["risk"]["ap"] = "AP-01"
            p["simulation"]["subject"]["id"] = "AP-01"
            for item in p["parameters"] + p["simulation"]["metrics"]:
                item["objectId"] = "AP-01"
        raw = self.c.raw[1]
        raw["name"] = "新增载波扩容"
        self.p = raw["parameters"][0]
        self.p.update(key="capacity", type="enum", unit="", currentValue="none",
                      suggestedValue="one_carrier", min=None, max=None,
                      options=[dict(value="none", label="不扩容"),
                               dict(value="one_carrier", label="新增 1 个载波")])
        self.values = raw["simulation"]["parameterValues"] = {"capacity": "one_carrier"}

    def result(self, question="分析预测窗口内的主要风险、影响和可选方案"):
        return compare(question, self.c.d, self.c.raw, self.c.render())

    def reject(self):
        for q in ("分析预测窗口内的主要风险、影响和可选方案", "AP-01 接下来一小时有什么风险？"):
            self.assertEqual(self.result(q)[1]["status"], "invalid")

    def test_valid(self):
        text, result = self.result()
        self.assertEqual(result["status"], "compared")
        self.assertIn("不扩容→新增 1 个载波", text)
        self.assertNotIn("one_carrier", text)

    def test_without_request(self):
        self.assertTrue(self.result("AP-01 接下来一小时有什么风险？")[1]["verified"])

    def test_bad_current(self):
        self.p["currentValue"] = "unknown"
        self.reject()

    def test_undeclared(self):
        self.p["suggestedValue"] = self.values["capacity"] = "fake"
        self.reject()

    def test_forged_option(self):
        self.p["options"].append({"value": "fake"})
        self.p["suggestedValue"] = self.values["capacity"] = "fake"
        self.reject()

    def test_mismatch(self):
        self.values["capacity"] = "none"
        self.reject()

    def test_bad_options(self):
        for options in (None, [], ["none"], [{}], self.p["options"] * 2):
            self.p["options"] = options
            self.reject()

    def test_unknown_type(self):
        self.p["type"] = "other"
        self.reject()

    def test_invalid_numeric(self):
        self.c.raw[0]["parameters"][0]["max"] = 0
        self.reject()

    def test_boolean_simulation(self):
        self.c.raw[0]["simulation"]["parameterValues"]["tilt"] = True
        self.reject()

    def test_missing_plans(self):
        self.assertTrue(any("AP-01 拥塞" in x for x in judge(sample("ap01"))))
