"""V2 响应精简和调试开关测试。"""
import copy
import json
import os
import unittest
from unittest.mock import patch
from pydantic import ValidationError
from agent_v2.api import AnalysisRequest, chat_v2
from agent_v2.response_view import response_view
from scripts import check_v2_stability as stability

REQ=dict(message="查询校园 KPI",window_start="2026-01-03 09:00:00",window_end="2026-01-03 10:00:00")


def fixture():
    return dict(code=0,message="分析完成",data=dict(
        status="success",answer="查询完成 E001",retry_count=1,tool_calls=1,
        answer_validation=dict(ok=True,metrics={"checks":[]},window={"status":"passed"},violations=[]),
        evidence=[dict(id="E001",tool="query_kpi",status="success",title="指标",summary="正常",
                       cited=True,versions={"schema":"internal"},raw="private")],
        steps=[{}],hypotheses=[],hypothesis_summary={},initial_violations=["private"],
        versions={"test":"private"},presentation={"facts":[]},plans=[],charts=[],unexpected="private"))


class TestDebug(unittest.TestCase):
    def test_default(self):
        self.assertFalse(AnalysisRequest(**REQ).include_debug)
        d=response_view(fixture())["data"]
        self.assertEqual(d["answer_validation"],dict(ok=True,revised=True))
        self.assertNotIn("private",json.dumps(d))
        self.assertNotIn("versions",d["evidence"][0])
        self.assertEqual(d["evidence"][0]["title"],"指标")

    def test_type(self):
        for value in ("true","false",1,0,None,[],{}):
            with self.subTest(value=value),self.assertRaises(ValidationError):
                AnalysisRequest(**REQ,include_debug=value)

    def test_false(self):
        r=fixture()
        self.assertEqual(response_view(r),response_view(r,include_debug=False))

    def test_no_mutation(self):
        r=fixture()
        saved=copy.deepcopy(r)
        response_view(r)
        self.assertEqual(saved,r)

    @patch.dict(os.environ,NETTUNE_V2_DEBUG_ENABLED="1")
    def test_full(self):
        r=fixture()
        self.assertEqual(response_view(r,include_debug=True),r)

    @patch.dict(os.environ,NETTUNE_V2_DEBUG_ENABLED="0")
    def test_server_off(self):
        r=fixture()
        self.assertEqual(response_view(r,include_debug=True),response_view(r))

    def test_failure_hidden(self):
        r=fixture()
        r["code"]=40901
        r["data"].update(status="validation_failed",answer_validation=dict(ok=False,violations=["secret"]))
        d=response_view(r)["data"]
        self.assertIsNone(d["answer"])
        self.assertNotIn("presentation",d)
        self.assertNotIn("secret",json.dumps(d))
        self.assertTrue(d["answer_validation"]["reason"])
        self.assertIsNone(response_view(r,include_debug=True)["data"]["answer"])

    def test_budget(self):
        r=fixture()
        r["code"]=40902
        r["data"].update(status="max_steps_reached",answer_validation=None)
        self.assertIn("步骤",response_view(r)["data"]["answer_validation"]["reason"])

    def test_missing(self):
        r=fixture()
        r["data"].update(retry_count=0,presentation=dict(verdict=dict(status="insufficient_data")))
        d=response_view(r)["data"]
        self.assertFalse(d["answer_validation"]["revised"])
        self.assertEqual(d["presentation"]["verdict"]["status"],"insufficient_data")

    def test_error_response(self):
        from fastapi.responses import JSONResponse
        r=JSONResponse(content={"code":50201,"data":None},status_code=502)
        self.assertIs(response_view(r),r)

    @patch.dict(os.environ,NETTUNE_V2_DEBUG_ENABLED="1")
    def test_route(self):
        with patch("main.ENABLE_LLM",True),patch("llm_agent.LLM_API_KEY","test"),patch(
                "agent_v2.api.create_default_registry"),patch("agent_v2.llm_planner.create_llm_planner"),patch(
                "agent_v2.api.analyze",return_value=fixture()):
            self.assertNotIn("steps",chat_v2(AnalysisRequest(**REQ))["data"])
            self.assertIn("steps",chat_v2(AnalysisRequest(**REQ,include_debug=True))["data"])

    def test_stability_requests(self):
        with patch.object(stability,"live",return_value=(503,{})) as transport:
            stability.execute("ap03",transport)
            self.assertIs(transport.call_args.args[1]["include_debug"],True)
            stability.execute("invalid",transport)
            self.assertNotIn("include_debug",transport.call_args.args[1])
