"""限制历史案例的引用用途。只检查含历史案例引用的句子，不修改工具结果。"""
import re

_NOW = re.compile(r"本次|本轮|目前|当前|现网|正在|现在|本时段|所选窗口|该窗口|本窗口|此次")
_ASSERT = re.compile(r"确认|证实|判定|确诊|发生|存在|出现|确定|活跃|根因是|根因为|排除|正常|异常|拥塞|弱覆盖|故障|干扰")
_REFERENCE = re.compile(r"历史|案例|以往|曾经|过去|参考|线索|相似|此前")
_CAUTION = re.compile(r"(?:尚未|暂未|未能|未|无法|不能|难以|不可|不足以|尚不能)(?:据此|直接|仅凭案例)?(?:确认|证实|判定|确诊|确定|排除)|(?:仍需|需要|有待|尚待|待)(?:进一步|重新)?(?:核实|核查|验证|复核|确认)")


_EMPTY = re.compile(
    r"(?:历史案例(?:检索(?:结果)?|查询(?:结果)?)?[：:])?"
    r"(?:本次|此次)?"
    r"(?:(?:未(?:检索到|查到|找到|匹配到|发现)|没有|无)(?:任何)?|(?:共?检索到|检索结果为)0条)"
    r"(?:符合条件的|匹配的?|相关的?|可用的?|已审核的?|审核通过的?|历史|相似的?|已复核的?){0,5}案例"
)
_NOTES = {"历史案例仅供参考", "历史案例仅作参考", "仅供参考", "审核通过不等于现场证实"}


def _empty_statement(sentence, pattern):
    # 引用须保留到这里，才能区分“证据 E001”与正文中的“证据”。
    clean = re.sub(r"(?:证据(?:编号)?|引用|来源)\s*[：:]?\s*(?=" + pattern.pattern + ")",
                   "", sentence, flags=pattern.flags)
    clean = re.sub(r"[\s（）()【】\[\]*`]", "", pattern.sub("", clean))
    parts = [p for p in re.split(r"[,，]", clean) if p and p not in _NOTES]
    return len(parts) == 1 and _EMPTY.fullmatch(parts[0]) is not None


def case_claim_errors(answer, records, pattern):
    refs = {eid for eid, item in records.items() if item.get("tool_name") == "retrieve_cases"}
    if not refs:
        return []
    errors = []
    for sentence in re.split(r"[。！？；;!?\n]|(?<!\d)\.(?!\d)", answer):
        used = refs.intersection(x.upper() for x in pattern.findall(sentence))
        if not used:
            continue
        text = pattern.sub("", sentence)
        for eid in sorted(used):
            data = records[eid].get("data") or {}
            if isinstance(data, dict) and data.get("cases") == []:
                if not _empty_statement(sentence, pattern):
                    errors.append(eid + " 未返回案例，只能说明未检索到已审核案例。")
        # 允许历史事实和局限性说明。带当前判断的混合句必须拆开引用。
        clauses = re.split(r"[，,]|但是|然而|不过|但|因此|所以", text)
        # 仅豁免完整的保留意见，避免“无法确认，但当前已确诊”整体被忽略。
        clauses = [c.strip() for c in clauses if not re.fullmatch(
            r"(?:历史案例|案例|历史记录)?(?:不能|无法|不足以|尚不能)(?:据此|直接)?(?:确认|判定|证实|排除)(?:本次|当前|现网)(?:是否)?(?:存在|发生)?(?:故障|拥塞|弱覆盖|异常)[ ]*", c.strip())]
        text = "，".join(clauses)
        current = any(_NOW.search(c) and _ASSERT.search(_CAUTION.sub("", c)) for c in clauses)
        unqualified = not _REFERENCE.search(text) and _ASSERT.search(_CAUTION.sub("", text))
        if current or unqualified or (_NOW.search(text) and _ASSERT.search(_CAUTION.sub("", text)) and
                                      not any(_CAUTION.search(c) for c in clauses)):
            errors.append("、".join(sorted(used)) + " 只可作历史参考。当前判断须另起一句，引用本次相应诊断或检验证据。")
    return list(dict.fromkeys(errors))


def _key(h, scope):
    """只比较同场景、同对象、同一注册检验及判据版本。"""
    from .hypothesis import TEST_REGISTRY
    if not isinstance(h, dict) or h.get("status") not in ("supported", "refuted"):
        return None
    if h.get("verifiable") is not True or h.get("superseded_by"):
        return None
    test = TEST_REGISTRY.get(str(h.get("test_id")))
    if not test or h.get("criteria_version") != test.criteria_version:
        return None
    if not isinstance(scope, dict):
        return None
    ap, ue = scope.get("ap_id"), scope.get("user_id")
    params = h.get("params")
    if not isinstance(ap, str) or not ap or not isinstance(params, dict):
        return None
    if scope.get("scenario") != "校园" or h.get("object") != (ue or ap):
        return None
    if params.get("ap_id") != ap or params.get("user_id") != ue:
        return None
    if ue is not None and not isinstance(ue, str):
        return None
    return ap, ue, test.test_id, test.criteria_version


def add_case_notice(data, result):
    """仅补充程序计算的局限说明，不替模型补引用或更改校验结果。"""
    cited = {e["id"] for e in data["evidence"] if e["cited"]}
    if not any(e["tool"] == "retrieve_cases" and e["cited"] for e in data["evidence"]):
        return
    history, current = {}, {}
    replaced = {h["hypothesis_id"] for h in result.get("hypotheses", [])
                if isinstance(h, dict) and h.get("superseded_by") and h.get("hypothesis_id")}
    for row in result["evidence"]:
        if row["evidence_id"] not in cited or row["status"] != "success":
            continue
        body = row.get("data")
        if not isinstance(body, dict):
            continue
        if row["tool_name"] == "retrieve_cases":
            for case in body.get("cases") or []:
                if not isinstance(case, dict) or case.get("review_status") != "approved":
                    continue
                for h in case.get("hypotheses") or []:
                    key = _key(h, case)
                    if key:
                        history.setdefault(key, set()).add(h["status"])
        elif row["tool_name"] == "run_registered_test":
            h = body.get("hypothesis")
            key = _key(h, body.get("query_ref") or {})
            if key and h.get("hypothesis_id") not in replaced and body.get("data_status") == "ok":
                current.setdefault(key, set()).add(h["status"])
    if any(len(states) == 1 and any(old not in states for old in history.get(k, ()))
           for k, states in current.items()):
        note = "所引历史案例与本次同对象检验结果不一致。历史记录仅作待复核线索，当前判断以本次检验为准。"
        limits = data["presentation"]["limitations"]
        if note not in limits:
            limits.append(note)
        if note not in data["answer"]:
            data["answer"] += "\n" + note
