"""验收脚本本身的反例，不调用模型。"""
import unittest
from unittest.mock import patch
from scripts import check_v2_stability as s


class TestStability(unittest.TestCase):
    def test_original(self):
        self.assertEqual(s.payload("ap03"),s.ap03.REQUEST)

    def test_invalid(self):
        req=s.payload("invalid")
        self.assertGreater(req["window_start"],req["window_end"])
        body=dict(code=40001,message="参数校验失败",data=None)
        self.assertFalse(s.audit("invalid",req,400,body))
        self.assertTrue(s.audit("invalid",req,422,{"detail":[{"msg":"开始时间晚于结束时间"}]}))

    def test_wrong_rejection(self):
        body=dict(code=40001,message="参数校验失败",data=None)
        for status,change in [(404,{}),(400,{"message":"未知场景"}),(400,{"data":{}}),(400,{"code":40002})]:
            with self.subTest(status=status,change=change):
                self.assertTrue(s.audit("invalid",s.payload("invalid"),status,{**body,**change}))
        self.assertTrue(s.audit("invalid",s.payload("empty"),400,body))

    def test_saved_response(self):
        import tempfile, json, io, contextlib
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), patch.object(s,"live") as live:
            path=s.Path(tmp)
            meta=dict(mode="live",planned=["invalid"],completed=1)
            (path/"summary.json").write_text(json.dumps(meta))
            record=dict(case="invalid",http=400,seconds=0.033,passed=False,request=s.payload("invalid"),
                        response=dict(code=40001,message="参数校验失败",data=None))
            f=path/"01_invalid.json"
            f.write_text(json.dumps(record))
            self.assertEqual(s.recheck(path),0)
            self.assertEqual(json.loads(f.read_text()),record)
            record.update(seconds=241,passed=True)
            f.write_text(json.dumps(record))
            self.assertEqual(s.recheck(path),1)
            live.assert_not_called()

    def test_incomplete_run(self):
        import tempfile, json
        with tempfile.TemporaryDirectory() as tmp:
            path=s.Path(tmp)
            (path/"summary.json").write_text(json.dumps(dict(mode="live",planned=["invalid"],completed=0)))
            with self.assertRaises(ValueError):
                s.recheck(path)

    def test_business_failure(self):
        r=s.execute("ap03",lambda *_:(200,dict(code=40901,data={"answer_validation":{"violations":["错配"]}})))
        self.assertFalse(r["passed"])
        self.assertIn("错配",r["issues"])

    def test_timeout(self):
        def fail(*args):
            raise TimeoutError()
        r=s.execute("ap01",fail)
        self.assertFalse(r["passed"])
        self.assertEqual(s.summary([r])["响应耗时样本"],0)

    def test_invalid_response(self):
        self.assertFalse(s.execute("ap01",lambda *_:(200,{}))["passed"])

    def test_retry_metrics(self):
        a=dict(case="ap03",seconds=2,http=200,calls=3,retry=1,passed=True,issues=[],verdict="fault")
        b=dict(a,seconds=6,retry=0,passed=False,issues=["错误","错误"])
        stats=s.summary([a,b,dict(a,case="invalid")])
        self.assertEqual(stats["修订后通过"],"1/1")
        self.assertEqual(stats["分析通过"],"1/2")
        self.assertEqual(stats["首次通过"],"0/2")
        self.assertEqual(stats["中位秒"],4)
        self.assertEqual(stats["P95秒"],6)
        self.assertEqual(stats["失败原因"],{"错误":1})

    def test_not_enough(self):
        stats=s.summary([s.execute("invalid",lambda *_:(404,{}))])
        self.assertEqual(stats["分析通过"],"无样本")
        self.assertIsNone(stats["P95秒"])

    def test_http_format(self):
        with patch.object(s.http.client,"HTTPConnection") as con:
            res=con.return_value.getresponse.return_value
            res.status=422
            res.read.return_value=b"not JSON"
            status,body=s.live("invalid",s.payload("invalid"))
            self.assertEqual(status,422)
            self.assertIn("preview",body)
            con.return_value.close.assert_called_once()

    def test_different_windows(self):
        self.assertNotEqual(s.payload("ap01")["window_start"],s.payload("ap02")["window_start"])
