"""限制历史案例的引用用途。只检查含历史案例引用的句子，不修改工具结果。"""
import re

_NOW = re.compile(r"本次|本轮|目前|当前|现网|正在|现在|本时段|所选窗口|该窗口|本窗口|此次")
_ASSERT = re.compile(r"确认|证实|判定|确诊|发生|存在|出现|确定|活跃|根因是|根因为|排除|正常|异常|拥塞|弱覆盖|故障|干扰")
_REFERENCE = re.compile(r"历史|案例|以往|曾经|过去|参考|线索|相似|此前")
_CAUTION = re.compile(r"(?:尚未|暂未|未能|未|无法|不能|难以|不可|不足以|尚不能)(?:据此|直接|仅凭案例)?(?:确认|证实|判定|确诊|确定|排除)|(?:仍需|需要|有待|尚待|待)(?:进一步|重新)?(?:核实|核查|验证|复核|确认)")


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
