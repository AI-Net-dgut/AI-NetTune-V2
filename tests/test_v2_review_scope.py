import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from agent_v2.api import analyze, AnalysisRequest, TOOLS
from agent_v2.case_repository import CaseRepository, retrieve_cases
from agent_v2.hypothesis import TEST_REGISTRY, available_tests
from agent_v2.registry import ToolRegistry
from agent_v2.case_claims import add_case_notice



def kpi(scenario:str,win_start:str,win_end:str):
    return dict(reply="RSRP均值-90.7dBm。",query_ref=dict(scenario=scenario,start_time=win_start,end_time=win_end))


class TestReviewScope(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.dict(os.environ, NETTUNE_V2_CASES_PATH=str(Path(tmp.name)/"cases.json"))
        p.start()
        self.addCleanup(p.stop)
        self.repo = CaseRepository()
        self.reg = ToolRegistry.from_mapping({**dict.fromkeys(TOOLS,kpi),"retrieve_cases":retrieve_cases})
        self.req = AnalysisRequest(message="参考历史案例查询校园RSRP",window_start="2026-01-03 09:00:00",window_end="2026-01-03 10:00:00")

    def save(self, status):
        return self.repo.save(dict(title="拥塞案例",scenario="校园",summary="历史有拥塞",review_status=status))

    def ask(self, text, **args):
        calls = []
        def plan(p):
            calls.append(p)
            if len(calls)==1:
                return dict(type="tool_call",tool="retrieve_cases",arguments=args)
            if len(calls)==2:
                return dict(type="tool_call",tool="query_kpi",arguments={})
            return dict(type="final",answer="校园 RSRP 均值 -90.7dBm E002。"+text+" E001。")
        response=analyze(self.req,self.reg,plan)
        self.assertIsInstance(response,dict)
        return response["code"],calls[1]["evidence"][0]["data"]

    def test_force_before_limit(self):
        for state in ("approved","pending","rejected","needs_revision"):
            self.save(state)
        code,d=self.ask("历史有拥塞案例，仅供参考",review_status="rejected",limit=1)
        self.assertEqual((code,d["total"],d["cases"][0]["review_status"]),(0,1,"approved"))
        self.assertEqual(self.repo.retrieve()["total"],4)

    def test_feedback_changes_next_request(self):
        cid=self.save("pending")["case_id"]
        self.assertEqual(self.ask("未检索到已审核案例")[1]["total"],0)
        self.repo.review(cid,"approved",note="已复核")
        code,d=self.ask("历史有拥塞案例，仅供参考")
        self.assertEqual((code,d["cases"][0]["review_history"][-1]["note"]),(0,"已复核"))
        self.repo.review(cid,"rejected")
        self.assertEqual(self.ask("未检索到已审核案例")[1]["total"],0)

    def test_empty(self):
        self.save("approved")
        self.assertEqual(self.ask("未检索到已审核案例",query="无此记录")[0],0)
        self.assertEqual(self.ask("历史有拥塞案例",query="无此记录")[0],40901)

    def test_criteria(self):
        tests=available_tests()
        self.assertEqual(len(tests),len(TEST_REGISTRY))
        self.assertTrue(all(t["criteria"] and t["criteria_version"] for t in tests))

    def notice(self, cited=True, **changes):
        ap="AP-01"
        q=dict(scenario="校园",ap_id=ap)
        h=dict(test_id="weak_coverage",criteria_version=TEST_REGISTRY["weak_coverage"].criteria_version,
               object=ap,params=dict(ap_id=ap),verifiable=True,status="refuted")
        prev={**h,"status":"supported",**changes}
        case=dict(**q,review_status="approved",hypotheses=[prev])
        rows=[dict(evidence_id="E001",tool_name="retrieve_cases",status="success",data=dict(cases=[case])),
              dict(evidence_id="E002",tool_name="run_registered_test",status="success",
                   data=dict(query_ref=q,hypothesis=h,data_status="ok"))]
        data=dict(answer="已核查。",presentation=dict(limitations=[]),evidence=[dict(id="E001",tool="retrieve_cases",cited=cited),dict(id="E002",tool="run_registered_test",cited=True)])
        for _ in range(2):
            add_case_notice(data,dict(evidence=rows))
        self.assertEqual(len(data["presentation"]["limitations"]),data["answer"].count("不一致"))
        return len(data["presentation"]["limitations"])

    def test_conflict(self):
        self.assertEqual(self.notice(),1)

    def test_ignore_incomparable(self):
        for change in [dict(status="refuted"),dict(status="inconclusive"),dict(object="AP-02"),
                       dict(criteria_version="old"),dict(verifiable=False),dict(superseded_by="new"),
                       dict(cited=False),dict(test_id="external")]:
            with self.subTest(change=change):
                self.assertEqual(self.notice(**change),0)

    def test_conflict_via_api(self):
        h=dict(test_id="weak_coverage",criteria_version=TEST_REGISTRY["weak_coverage"].criteria_version,
               object="AP-01",params=dict(ap_id="AP-01"),verifiable=True,status="supported")
        self.repo.save(dict(title="历史案例",scenario="校园",ap_id="AP-01",summary="历史弱覆盖",
                            review_status="approved",hypotheses=[h]))
        def check(scenario:str,win_start:str,win_end:str):
            return dict(hypothesis=dict(h,status="refuted"),data_status="ok",
                        query_ref=dict(scenario=scenario,ap_id="AP-01",start_time=win_start,end_time=win_end))
        reg=ToolRegistry.from_mapping({**dict.fromkeys(TOOLS,kpi),"retrieve_cases":retrieve_cases,
                                       "run_registered_test":check})
        def plan(p):
            if p["step"]<=2:
                return dict(type="tool_call",tool=["retrieve_cases","run_registered_test"][p["step"]-1],arguments={})
            return dict(type="final",answer="历史弱覆盖案例仅作参考 E001。AP-01 弱覆盖假设状态为 refuted（反驳） E002。")
        response=analyze(self.req,reg,plan)
        self.assertEqual(response["code"],0,response)
        self.assertIn("不一致",response["data"]["answer"])
        self.assertIn("不一致",response["data"]["presentation"]["limitations"][-1])
