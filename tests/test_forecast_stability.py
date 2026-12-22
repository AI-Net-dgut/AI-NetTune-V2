"""验收器本身的测试，不调用模型。"""
import unittest
from scripts import check_v2_forecast_stability as s


def sample(name="normal"):
    k=s.CASES[name][0]
    t,h,ap=s.WINDOWS[k]
    w={"start":t,"end":s.offset(t,h)}
    p=dict(id="test",scenario="校园",history=s.preview(k)["history"],forecast=w,
           baseTime=t,status="ready" if ap is not None else "insufficient_data",
           alerts=[dict(id="a",target=ap)] if ap else [])
    req=s.request(name,p)
    target=req.get("target_window",w)
    ev=[dict(id="E001",tool="forecast",status="success",cited=True,window=target)]
    v="performance_warning" if ap else "normal" if ap=="" else "insufficient_data"
    check=dict(ok=True,cited_evidence=["E001"],window=dict(target=target,history=p["history"],forecast=w),mode="llm")
    d=dict(answer=ap or "查询完成",status="success",presentation=dict(verdict=dict(status=v),facts=[]),
           evidence=ev,answer_validation=check,plans=[],charts=[])
    http,code=s.REJECT.get(name,(200,0))
    return dict(case=name,preview=p,request=req,http=http,seconds=1,
                response=dict(code=code,data=d if not code else None))


class TestForecastStability(unittest.TestCase):
    def test_counts(self):
        self.assertEqual((len(s.CASES),len(s.REJECT),len(s.WINDOWS)),(18,5,6))

    def test_normal(self):
        self.assertEqual(s.judge(sample()),[])

    def test_no_data(self):
        x=sample("empty")
        self.assertFalse(s.judge(x))
        x["response"]["data"]["charts"]=[{}]
        self.assertTrue(s.judge(x))

    def test_wrong_code(self):
        x=sample("wrong_ap")
        x["response"]["code"]=0
        self.assertTrue(s.judge(x))

    def test_rejections(self):
        for name in s.REJECT:
            x=sample(name)
            self.assertFalse(s.judge(x))
            x["response"]["data"]={"answer":"结果泄漏"}
            self.assertTrue(s.judge(x))

    def test_mixed_window(self):
        x=sample()
        x["response"]["data"]["evidence"][0]["window"]={}
        self.assertTrue(s.judge(x))

    def test_wrong_ap(self):
        x=sample("ap02")
        self.assertFalse(s.judge(x))
        x["response"]["data"]["answer"]="AP-03"
        self.assertTrue(s.judge(x))

    def test_public_leak(self):
        x=sample("public")
        d=x["response"]["data"]
        d.update(charts=[{"series":{"predicted":[{"time":x["preview"]["baseTime"]}]}}]*8,
                 plans=[dict(target_ap="AP-03")]*2,answer_validation=dict(ok=True))
        self.assertFalse(s.judge(x))
        d["steps"]=[]
        self.assertTrue(s.judge(x))

    def test_subwindow(self):
        x=sample("partial")
        self.assertFalse(s.judge(x))
        x["response"]["data"]["answer"]+="预测均值"
        self.assertTrue(s.judge(x))

    def test_separate(self):
        r=s.summary([sample(),sample("expired")],True)
        self.assertEqual(r["分析"],"1/1")
        self.assertEqual(r["拒绝"],"1/1")
        self.assertTrue(r["ok"])

    def test_fallback(self):
        x=sample()
        x["response"]["data"]["answer_validation"]["mode"]="rules"
        self.assertFalse(s.summary([x],True)["ok"])
        self.assertTrue(s.summary([x],False)["ok"])

    def test_missing(self):
        self.assertFalse(s.summary([{"case":"empty","failure":"记录缺失"}],True)["ok"])

    def test_altered_request(self):
        x=sample()
        x["request"]["forecast_id"]="other"
        self.assertTrue(s.judge(x))

    def test_null(self):
        x=sample()
        x["response"]["data"]["answer"]=None
        self.assertTrue(s.judge(x))
