"""同句多 AP 时，按对象所在分句分配引用。歧义不退回主 AP。"""
import re

_AP = re.compile(r"(?<![A-Za-z0-9_])AP-\d+(?![A-Za-z0-9_])", re.I)
_REF = re.compile(r"(?<![A-Za-z0-9_])E\d{3,}(?![A-Za-z0-9_])")


def claim_scope(sentence, position, refs):
    mentions = list(_AP.finditer(sentence))
    aps = {m.group().upper() for m in mentions}
    if len(aps) <= 1:
        return aps, refs
    before = [m for m in mentions if m.start() < position]
    if not before:
        return aps, set()
    current = before[-1]
    # AP-01、AP-02 分别…… 不能仅凭最后一个编号推断数值归属。
    if len(before) > 1 and re.fullmatch(
        r"[\s、，,和与及或/对比]+", sentence[before[-2].end():current.start()]
    ):
        return aps, set()
    end = next((m.start() for m in mentions if m.start() > position), len(sentence))
    local = set(_REF.findall(sentence[current.start():end]))
    return {current.group().upper()}, local or refs
