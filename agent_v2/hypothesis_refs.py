"""只识别本轮成功注册检验返回的假设编号。"""
import re

MISSING = "明确的假设状态缺少本句注册检验证据。"
_ID = re.compile(r"(?<![a-z0-9_])h-e[0-9]{7}(?![a-z0-9_])", re.I)


def tests_for(rows):
    for row in rows:
        if row.get("tool_name") != "run_registered_test" or row.get("status") != "success":
            continue
        data = row.get("data")
        h = data.get("hypothesis") if isinstance(data, dict) else None
        if isinstance(h, dict) and isinstance(h.get("hypothesis_id"), str):
            yield row, h


def citation_text(answer, rows):
    # 只在提取证据编号时屏蔽已知 ID 的连字符。原文仍用于假设状态和编号校验。
    known = {h["hypothesis_id"].lower() for _, h in tests_for(rows)}
    return _ID.sub(lambda m: m[0].replace("-", "_") if m[0].lower() in known else m[0], answer)


def review_line(answer, rows, check):
    """仅补一条完整匹配的弱覆盖状态行，不猜测未写明对象的归属。"""
    if check.get("violations") != [MISSING] or (check.get("window") or {}).get("status") != "passed":
        return
    pairs = list(tests_for(rows))
    if len(pairs) != 1:
        return
    row, h = pairs[0]
    ref, state = row.get("evidence_id"), h.get("status")
    if (h.get("test_id") != "weak_coverage" or h.get("verifiable") is not True
            or h.get("superseded_by") or state not in ("refuted","supported")
            or ref not in check.get("valid_evidence", [])
            or h.get("evidence_id") not in (None, ref)):
        return
    params = h.get("params") or {}
    if not isinstance(params, dict):
        return
    ap = params.get("ap_id") or h.get("object")
    if not isinstance(ap,str) or not re.fullmatch(r"AP-[0-9]{2,3}",ap) or h.get("object") not in (None,ap):
        return
    label = {"refuted":"反驳","supported":"支持"}[state]
    pattern = (r"[ \t]*(?:[-*] )?" + re.escape(ap) + r"[ \t]*(?:的)?弱覆盖(?:检验|假设|核查)"
               r"(?:的)?(?:状态|结果|结论)?[ \t]*(?:为|是|[:：=])?[ \t]*" + state +
               r"(?:[ \t]*[（(]" + label + r"[）)])?[ \t]*")
    parts = re.split(r"([。！？；;\n])",answer)
    indexes = [i for i,p in enumerate(parts) if re.fullmatch(pattern,p)]
    if len(indexes)==1:
        parts[indexes[0]] += " " + ref + " "
        return "".join(parts)
