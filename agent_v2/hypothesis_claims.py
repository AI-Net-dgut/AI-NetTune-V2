"""核对回答中明确写出的注册检验状态，不尝试推断任意中文句子的因果关系。"""
import re

_ID = re.compile(r"(?<![a-z0-9_])h-[0-9a-f]{8}(?![a-z0-9_])", re.I)
_EN = re.compile(r"(?<![a-z_])(supported|refuted|inconclusive|pending)(?![a-z_])", re.I)
_CN = re.compile(r"(?:状态|检验结果|核查结果|检验结论|核查结论|判定结果)\s*(?:为|是|[:：=])?\s*"
                 r"[*`]*\s*(支持|反驳|证据不足|待检验|当前不可检验)(?!证据|理由|度)")
_LABEL = re.compile(r"[（(]\s*(支持|反驳|证据不足|待检验|当前不可检验)\s*[）)]")
_MAP = {"支持":"supported", "反驳":"refuted", "证据不足":"inconclusive",
        "当前不可检验":"inconclusive", "待检验":"pending"}


def validate_claims(answer, evidence_map, ref_pattern):
    by_ref = {}
    for ref, record in evidence_map.items():
        if record.get("tool_name") != "run_registered_test" or record.get("status") != "success":
            continue
        data = record.get("data")
        hyp = data.get("hypothesis") if isinstance(data, dict) else None
        if isinstance(hyp, dict) and isinstance(hyp.get("hypothesis_id"), str):
            by_ref[ref] = hyp
    errors = []
    for sentence in re.split(r"[。！？；;\n]", answer):
        ids = list(_ID.finditer(sentence))
        if not ids and not by_ref:
            continue
        chunks = [(match.group().lower(), sentence[0 if len(ids)==1 else match.end():ids[i+1].start() if i+1<len(ids) else None])
                  for i, match in enumerate(ids)] or [(None, sentence)]
        for hid, chunk in chunks:
            states = {m.lower() for m in _EN.findall(chunk)}
            states.update(_MAP[m] for m in _CN.findall(chunk))
            if states:
                states.update(_MAP[m] for m in _LABEL.findall(chunk))
            if not states:
                continue
            refs = {r.upper() for r in ref_pattern.findall(chunk)}
            candidates = [by_ref[r] for r in refs if r in by_ref and
                          (not hid or by_ref[r]["hypothesis_id"].lower() == hid)]
            if not hid and not candidates:
                if by_ref and _EN.search(chunk):
                    errors.append("明确的假设状态缺少本句注册检验证据。")
                continue
            if len(candidates) != 1:
                errors.append(f"{hid or '假设状态'} 未能唯一匹配本句检验证据，请逐条写明假设编号和对应证据。")
                continue
            hyp = candidates[0]
            if states != {hyp.get("status")} or (hyp.get("verifiable") is False and
                                                  states & {"supported", "refuted"}):
                errors.append(f"{hyp['hypothesis_id']} 回答状态与检验结果不符，请核对 {hyp.get('status')}。")
    return list(dict.fromkeys(errors))
