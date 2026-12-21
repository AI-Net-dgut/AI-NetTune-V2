"""明确检查条数，防止漏检被当作通过。"""
import unittest
from agent_v2.metric_validator import check_metrics
from agent_v2.api import analyze, AnalysisRequest, TOOLS
from agent_v2.registry import ToolRegistry

SPEC = dict(statistics={"power_dbm":{"mean":-76.0176}, "occupancy_pct":{"mean":73.643}},
            scope={"samples":3050,"band_count":50,"ap_id":"AP-01"},
            bands=[{"band_id":"band-49","power_mean":-84.2064,"occupancy_mean":71.1},
                   {"band_id":"band-27","power_mean":-75,"occupancy_mean":76.4289}])
TOPO = dict(detail=dict(ap_count=1,ue_count=3,node_count=4,link_count=3,
                        per_ap=[dict(ap_id="AP-01",ue_count=3)]))
HEAT = dict(metric="rsrp",unit="dBm",value_stats=dict(grid_count=504,mean=-90.7526,
                                                     min=-104.35,max=-63.74,median=-91.55))
DIFF = dict(comparison={"throughput":dict(mean_delta=-33.2545,mean_change_pct=-53.31)})
S,T,H,C = "query_spectrum","get_topology","get_heatmap","compare_windows"
DATA = {S:SPEC,T:TOPO,H:HEAT,C:DIFF}


def source(tool, ref="E001", data=None):
    return dict(evidence_id=ref,tool_name=tool,status="success",data=DATA[tool] if data is None else data)


class TestExtended(unittest.TestCase):
    def check(self,tool,text,count=1,ok=True,rows=None):
        r = check_metrics(text+" E001 。", rows or [source(tool)])
        self.assertEqual(r["checked"],count,r)
        self.assertEqual(r["status"],"passed" if ok else "failed",r)
        if ok:
            self.assertTrue(all(c["sources"] and c["ok"] for c in r["checks"]))
        return r

    def test_spectrum(self):
        self.check(S,"AP-01 共3050条频谱采样，覆盖50个频段，功率均值-76.0176dBm，占用率均值73.643%",4)

    def test_wrong_power(self):
        self.check(S,"功率均值76.0176dBm",ok=False)

    def test_unit(self):
        self.check(S,"功率均值-76.0176dB",ok=False)

    def test_wrong_pct(self):
        self.check(S,"平均占用率93.643%",ok=False)

    def test_wrong_count(self):
        self.check(S,"共3051条频谱采样，覆盖51个频段",2,False)

    def test_band(self):
        self.check(S,"功率最低频段为 band-49（3790.0~3800.0 MHz），功率均值 -84.2064 dBm")

    def test_other_band(self):
        self.check(S,"band-27 功率均值-84.2064dBm",ok=False)

    def test_band_vs_network(self):
        self.check(S,"总体功率均值 -84.2064 dBm",ok=False)

    def test_wrong_ap(self):
        self.check(S,"AP-02 功率均值-76.0176dBm",ok=False)

    def test_per_ap(self):
        d = dict(SPEC,scope={},per_ap=[dict(ap_id="AP-02",power_mean=-71)])
        self.check(S,"AP-02 功率均值-71dBm",rows=[source(S,data=d)])

    def test_topology(self):
        self.check(T,"AP-01 的拓扑为1个 AP、3 个 UE、3 条连接（节点共 4 个），关联用户数量为3个",5)

    def test_wrong_topology(self):
        self.check(T,"4个 UE、3个节点、9条连接",3,False)

    def test_semantic_counts(self):
        self.check(T,"AP数量为1，UE数为3，节点数为4，连接数为3",4)

    def test_full_heat(self):
        self.check(H,"504个网格，RSRP均值-90.7526dBm，最低-104.35dBm，最高-63.74dBm，中位数-91.55dBm",5)

    def test_heat_max(self):
        self.check(H,"RSRP最低 -104.35dBm、最高 -91.55dBm",2,False)

    def test_heat_median(self):
        self.check(H,"RSRP中位数-90.7526dBm",ok=False)

    def test_wrong_grid(self):
        self.check(H,"共有503个网格",ok=False)

    def test_diff(self):
        self.check(C,"两窗口吞吐量均值差 -33.2545 Mbps，变化 -53.31%",2)

    def test_drop(self):
        self.check(C,"吞吐量下降53.31%")

    def test_reversed(self):
        self.check(C,"吞吐量上升53.31%",ok=False)

    def test_misleading_sign(self):
        self.check(C,"吞吐量下降-53.31%",ok=False)

    def test_delta_wrong_unit(self):
        self.check(C,"吞吐量均值差 -33.2545 %",ok=False)

    def test_unknown_rate(self):
        d = {"comparison":{"throughput":{"mean_change_pct":None}}}
        self.check(C,"吞吐量变化率0%",ok=False,rows=[source(C,data=d)])

    def test_other_tool(self):
        self.check(T,"功率均值-76.0176dBm",ok=False,rows=[source(T),source(S,"E002")])

    def test_failed_evidence(self):
        self.check(S,"功率均值-76.0176dBm",ok=False,rows=[dict(source(S),status="error")])

    def test_empty(self):
        self.check(S,"占用率均值73.643%",ok=False,rows=[source(S,data=dict(SPEC,data_status="no_data"))])

    def test_threshold_not_aggregate(self):
        self.assertEqual(check_metrics("功率低于 -95dBm 共0条，占用率高于80%的有2111条 E001 。",[source(S)])["checked"],0)

    def test_no_borrowed_source(self):
        r=check_metrics("3个 UE。拓扑 E001 。",[source(T)])
        self.assertEqual(r["status"],"failed")

    def test_api_rejects(self):
        def run(scenario,win_start,win_end):
            return {**SPEC,"query_ref":{"start_time":win_start,"end_time":win_end}}
        reg=ToolRegistry.from_mapping({name:run for name in TOOLS})
        req=AnalysisRequest(message="频谱",window_start="2026-01-03 09:00:00",window_end="2026-01-03 10:00:00")
        q=iter([dict(type="tool_call",tool=S,arguments={}),dict(type="final",answer="占用率均值93.643% E001 。")])
        r=analyze(req,reg,lambda _:next(q))
        self.assertEqual(r["code"],40901)
        self.assertIsNone(r["data"]["answer"])

    def test_zero_baseline(self):
        d = dict(DIFF,baseline_window={"metrics":{"throughput":{"mean":0}}})
        self.check(C,"吞吐量变化率-53.31%",ok=False,rows=[source(C,data=d)])

    def test_diagnosis_not_topology(self):
        m = check_metrics("有 2 个 AP 存在异常 E001 。",[source("fault_diagnosis",data={})])
        self.assertEqual(m["checked"],0)

    def test_original_ellipsis(self):
        self.check(H,"网格 RSRP 最低 -104.35 dBm、最高 -63.74 dBm，中位数 -91.55 dBm",3)

    def test_count_wrong_unit(self):
        self.check(T,"3个连接",ok=False)

    def test_ambiguous_sources(self):
        other = dict(SPEC,statistics={"power_dbm":{"mean":-80}})
        self.check(S,"功率均值 -80dBm E002 ",ok=False,rows=[source(S),source(S,"E002",other)])

    def test_second_band(self):
        self.check(S,"band-49 功率均值-84.2064dBm，band-27 占用率均值76.4289%",2)
