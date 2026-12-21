"""离线重放同一 AP-03 结果，或 --llm 对本机接口发出两次 KPI 请求。"""
import argparse
import json
import os
import sys
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError

ROOT=Path(__file__).resolve().parents[1]
TRACE={"steps","tool_calls","hypotheses","hypothesis_summary","versions","initial_violations"}
QUESTION={"message":"仅查询 AP-01 的 RSRP 均值，同句写 AP 编号、原始数值、单位和证据编号。",
          "scenario":"校园","window_start":"2026-01-03 09:00:00","window_end":"2026-01-03 10:00:00"}


def remote(debug):
    params={**QUESTION,"include_debug":True} if debug else dict(QUESTION)
    request=Request("http://127.0.0.1:8000/api/v2/agent/chat",
                    data=json.dumps(params).encode(),headers={"Content-Type":"application/json"})
    with urlopen(request,timeout=240) as r:
        return json.load(r)


def audit(result,debug):
    d=result.get("data") or {}
    a=d.get("answer_validation") or {}
    p=d.get("presentation") or {}
    evidence=d.get("evidence") or []
    errors=[]
    if (result.get("code")!=0 or d.get("status")!="success" or a.get("ok") is not True
            or not d.get("answer") or not p.get("facts") or not p.get("verdict")
            or not isinstance(d.get("plans"),list) or not isinstance(d.get("charts"),list)):
        errors.append("有效分析或展示字段缺失")
    if not evidence or not any(e.get("cited") and e.get("title") and e.get("summary") for e in evidence):
        errors.append("缺少可读的已引用证据")
    if debug:
        if not TRACE.issubset(d) or not {"metrics","window","valid_evidence"}<=set(a) or not all(
                e.get("versions") for e in evidence):
            errors.append("验收明细缺失，请确认服务已更新且允许调试输出")
    else:
        if TRACE.intersection(d) or set(a)!={"ok","revised"} or any("versions" in e for e in evidence):
            errors.append("默认响应包含调试明细或标志缺失")
        if d.get("retry_count") not in (0,1) or a.get("revised") is not bool(d.get("retry_count")):
            errors.append("自动修订提示不一致")
    size=len(json.dumps(result,ensure_ascii=False,separators=(",",":"),default=str).encode())
    print("调试" if debug else "普通","业务码",result.get("code"),"JSON 字节",size,"检查问题",errors)
    return not errors


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llm",action="store_true")
    live=parser.parse_args().llm
    if live:
        normal=remote(False)
        debug=remote(True)
    else:
        sys.path.insert(0,str(ROOT))
        os.environ["NETTUNE_ENABLE_LLM"]="0"
        from agent_v2.response_view import response_view
        from check_v2_ap03 import replay
        from unittest.mock import patch
        raw=replay()
        normal=response_view(raw)
        with patch.dict(os.environ,NETTUNE_V2_DEBUG_ENABLED="1"):
            debug=response_view(raw,include_debug=True)
        for k in ("answer","presentation","plans","charts","plan_absent_reason"):
            if normal["data"].get(k)!=debug["data"].get(k):
                raise ValueError("产品字段变化 "+k)
    ok=all([audit(normal,False),audit(debug,True)])
    print("[通过]" if ok else "[待检查]", "双模式真实接口" if live else "同一结果的双模式离线回放")
    return int(not ok)


if __name__=="__main__":
    try:
        sys.exit(main())
    except (HTTPError,URLError,TimeoutError,ValueError) as exc:
        sys.exit(str(exc))
