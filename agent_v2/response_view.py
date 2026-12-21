"""V2 HTTP 出口。内部完整结果仍供校验与固定决策回放使用。"""
import os

_PRODUCT = ("status", "answer", "presentation", "plans", "plan_absent_reason", "charts")
_EVIDENCE = ("id", "tool", "status", "cited", "title", "summary", "targets", "window", "data_status")


def debug_enabled():
    """部署端可关闭诊断输出。客户端字段不能代替访问控制。"""
    return os.getenv("NETTUNE_V2_DEBUG_ENABLED", "1").strip().lower() in {"1","true","yes","on"}


def response_view(result, *, include_debug=False):
    """按白名单构建精简响应，不在原始证据记录上删字段。"""
    if not isinstance(result, dict):
        return result  # 接口构造的 502/503 JSONResponse
    source = result.get("data")
    if not isinstance(source, dict):
        return result
    ok = result.get("code") == 0 and source.get("status") == "success"
    checked = source.get("answer_validation") or {}
    ok = ok and checked.get("ok") is True
    if include_debug is True and debug_enabled():
        if ok:
            return result
        return {**result, "data":{**source, "answer":None}}
    count = source.get("retry_count", 0)
    info = {"ok":ok, "revised":count > 0}
    data = {"status":source["status"],"answer":None,"answer_validation":info,
            "retry_count":count}  # 过渡期兼容前端自动修订提示
    if ok:
        data.update({key:source[key] for key in _PRODUCT if key in source})
        data["evidence"] = [{k:item[k] for k in _EVIDENCE if k in item}
                            for item in source.get("evidence", [])]
    else:
        if result.get("code")==40902:
            info["reason"]="本次分析未能在限定步骤内完成，请缩小问题范围。"
        elif (checked.get("window") or {}).get("status")=="failed":
            info["reason"]="分析时段与可用数据不一致，请调整时间范围后重试。"
        else:
            info["reason"]="回答与查询结果未能核对一致，请重试或缩小分析范围。"
    return {"code":result["code"], "message":result["message"], "data":data}
