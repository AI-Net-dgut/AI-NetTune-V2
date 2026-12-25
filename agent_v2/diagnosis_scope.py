"""仅核查专项已复现的两个研判表述，不新增诊断判据。"""
import re
from .claim_scope import claim_scope

RSRP_SCOPE = "RSRP 未越阈不能概括为无线环境良好；请按对应指标说明异常与限制。"
SAMPLE_SCOPE = "整窗采样数与同对象诊断证据不一致；小时分组不得代替整窗样本量。"
SCOPE_ERRORS = {RSRP_SCOPE, SAMPLE_SCOPE}
_REF = re.compile(r"(?<![a-zA-Z0-9_-])E[0-9]{3,}(?![a-zA-Z0-9_])")
_OVERGENERAL = re.compile(r"RSRP[^，,。；;\n]{0,70}(?:正常|未越阈|未达弱覆盖判据)\s*[，,、]\s*(?:说明|表明)?无线环境良好", re.I)
_WHOLE_COUNT = re.compile(r"(?:本窗口|当前窗口|本次分析窗口|整窗|整个(?:分析|查询)?窗口)\s*(?:内)?\s*(?:仅(?:有)?|只有|共有|共计|共|包含|有|采样(?:数|量)?(?:为)?|样本(?:数|量)?(?:为)?)?\s*(\d+)\s*(?:条|个|行)\s*(?:有效)?\s*(?:采样|样本|数据)")


def scope_problems(answer, evidence):
    """只在本句明确引用、对象唯一、且有真实同对象诊断结构化证据时拦截。"""
    records = {}
    for row in evidence:
        d = row.get("data")
        if (row.get("tool_name") == "fault_diagnosis" and row.get("status") == "success"
                and isinstance(d, dict) and d.get("data_status") == "ok"
                and isinstance(d.get("query_ref"), dict) and d["query_ref"].get("ap_id")):
            records[row.get("evidence_id")] = d
    issues = []
    for part in re.split(r"[。！？!?；;\n]|(?<!\d)\.(?!\d)", answer.replace("**", "")):
        refs = set(_REF.findall(part))
        for pattern, error in ((_OVERGENERAL, RSRP_SCOPE), (_WHOLE_COUNT, SAMPLE_SCOPE)):
            for match in pattern.finditer(part):
                aps, ids = claim_scope(part, match.start(), refs)
                if len(ids) != 1 or len(aps) > 1:
                    continue
                d = records.get(next(iter(ids)))
                if not d or (aps and str(d["query_ref"]["ap_id"]).upper() not in aps):
                    continue
                if pattern is _OVERGENERAL:
                    # 只处理实际同时存在 SINR/丢包等异常的明示肯定句，
                    # 不拦截“不能认为无线环境良好”等否定表达。
                    if re.search(r"不能|不可|不应|并非|不代表|不等于|不足以", part[:match.start()] + match.group()):
                        continue
                    abnormal = any(
                        isinstance(k, dict) and k.get("metric") in ("sinr", "packet_loss", "prb_usage")
                        and k.get("status") == "异常" for k in (d.get("detail") or {}).get("kpi_evidence", []))
                    if abnormal and error not in issues:
                        issues.append(error)
                else:
                    # 明示小时分组、否定或比较某个小样本集合，不在本专项判定范围内。
                    prefix = part[max(0,match.start()-24):match.start()]
                    if re.search(r"小时|分组|分桶|切片|并非|不是|不止|并不|不能", prefix):
                        continue
                    if re.search(r"小时|分组|分桶|切片", match.group()):
                        continue
                    n = d.get("sample_count")
                    if type(n) is int and n >= 0 and int(match.group(1)) != n and error not in issues:
                        issues.append(error)
    return issues
