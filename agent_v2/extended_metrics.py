"""频谱、拓扑、网格与双窗口差异。只读结构化结果，不从回复或阈值搜数字。"""
import re
from decimal import Decimal, InvalidOperation

from .claim_scope import claim_scope

_NUM = r"(?P<n>[+−-]?\d+(?:\.\d+)?)"
_UNIT = r"\s*(?P<u>个百分点|%|％|[A-Za-z]+(?:/[A-Za-z]+)?)?"
_SEP = r"\s*(?:为|是|约为|共|为约|[:：=])?\s*"
_SPEC = re.compile(r"(?P<pre>平均)?(?P<name>功率|占用率)\s*(?P<suffix>平均值?|均值)?" + _SEP + _NUM + _UNIT)
_BAND = re.compile(r"(?<![A-Za-z0-9_-])band-\d+", re.I)
_COUNT_KEYS = {
    "频谱采样": ("query_spectrum", "scope.samples", "条"),
    "频段": ("query_spectrum", "scope.band_count", "个"),
    "AP": ("get_topology", "detail.ap_count", "个"),
    "UE": ("get_topology", "detail.ue_count", "个"),
    "节点": ("get_topology", "detail.node_count", "个"),
    "连接": ("get_topology", "detail.link_count", "条"),
    "网格": ("get_heatmap", "value_stats.grid_count", "个"),
}
# 研判越阈频段最大数不是 query_spectrum 的频段总数。独立匹配，保留原有总数校验。
_DIAG_BAND_LABELS = {
    "spectrum_occupancy_bands": "占用率越阈频段最大数",
    "spectrum_power_bands": "功率越阈频段最大数",
}
_DIAG_BAND = re.compile(
    r"(?:频谱)?(?P<kind>占用率?|功率)\s*(?:越阈|超阈)\s*频段"
    r"(?:最大(?:数量|数)?|数量|数)?\s*(?:为|是|有|共|[:：=])?\s*"
    + _NUM + r"\s*(?P<u>个|条|台)?(?![\d.％%])")
# 数字在前时也只识别明确的越阈类型，不把普通“50个频段”当作越阈数。
_DIAG_BAND_REVERSE = re.compile(
    r"(?<![\d.\-])" + _NUM + r"\s*(?P<u>个|条|台)\s*(?:频谱)?"
    r"(?P<kind>占用率?|功率)\s*(?:越阈|超阈)\s*频段")
# 先识别明确的子集计数，避免其数字被通用网格总数规则重复消费。
_WEAK_COUNTS = tuple(re.compile(x) for x in (
    r"弱覆盖(?:的)?\s*网格(?:数量|总数|数)?\s*(?:总计|共有|共计|为|有|共|[:：=])?\s*" + _NUM + r"\s*(?P<u>个|条|台)?(?![\d.％%])",
    r"弱覆盖(?:区域)?\s*(?:共有|共计|为|有|共|[:：=])?\s*" + _NUM + r"\s*(?P<u>个|条)\s*网格",
    r"(?<![\d.\-])" + _NUM + r"\s*(?P<u>个|条)\s*(?:弱覆盖(?:的)?\s*网格|网格\s*(?:为|属于|判为|被判为|存在|出现|是)\s*弱覆盖)",
))
_LABEL = r"(?P<label>频谱采样|频段|AP|UE|关联用户|节点|连接|网格)(?![A-Za-z0-9_-])"
_COUNT = re.compile(r"(?<![\d.\-])" + _NUM + r"\s*(?P<u>个|条|台|名)\s*" + _LABEL, re.I)
_LABEL_COUNT = re.compile(_LABEL + r"\s*(?:数量|总数|数)?\s*(?:总计|共有|共计|为|有|共|[:：=])\s*" + _NUM
                          + r"\s*(?P<u>个|条|台|名)?(?![\d.])", re.I)
_CHANGE = re.compile(r"(?P<name>吞吐量|RSRP|SINR|PRB(?:利用率)?)?\s*(?:均值|平均值)?\s*"
                     r"(?P<kind>相对变化率|变化率|变化百分比|差值|差额|变化量|差|变化|下降|减少|提高|上升|增加|降低)"
                     + _SEP + _NUM + _UNIT, re.I)
_METRICS = {"吞吐量": ("throughput", "Mbps"), "RSRP": ("rsrp", "dBm"),
            "SINR": ("sinr", "dB"), "PRB": ("prb_usage", "个百分点")}
_SHORT = re.compile(r"[，,、]\s*(?P<kind>最低值?|最高值?|最大值?|最小值?|中位数|均值)" + _SEP + _NUM + _UNIT)
_NAMES = re.compile(r"吞吐量|RSRP|SINR|PRB", re.I)


def _get(data, path):
    for key in path.split("."):
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _decimal(raw):
    try:
        n = Decimal(str(raw).replace("−", "-"))
        return n if n.is_finite() else None
    except InvalidOperation:
        return None


def _one(rows, key, target):
    rows = [r for r in rows or [] if isinstance(r, dict) and r.get(key) == target]
    return rows[0] if len(rows) == 1 else {}


def diagnosis_band_value(row, key, ap):
    """只读取整窗定向研判中已存在的真实最大越阈数量，不读门槛。"""
    d = row.get("data")
    if (row.get("tool_name") != "fault_diagnosis" or row.get("status") != "success"
            or not isinstance(d, dict) or d.get("data_status") != "ok"
            or key not in _DIAG_BAND_LABELS):
        return None
    detail = d.get("detail") or {}
    scope = _get(d, "query_ref.ap_id")
    if (not isinstance(detail, dict) or detail.get("anomaly_scope") != "window"
            or not ap):
        return None
    # 定向研判（带 ap_id）时，请求对象必须与句内 AP 一致。
    # 整网研判（不带 ap_id）时，只有异常对象唯一且就是句内 AP，才允许把整窗证据归到该 AP。
    if isinstance(scope, str) and scope:
        if scope.upper() != ap.upper() or (detail.get("ap_filter") not in (None, scope)):
            return None
    else:
        affected = detail.get("affected_aps")
        if (detail.get("ap_filter") is not None
                or not isinstance(affected, list) or len(affected) != 1
                or not isinstance(affected[0], str)
                or affected[0].upper() != ap.upper()):
            return None
    item = _one(detail.get("kpi_evidence"), "metric", key)
    value = item.get("avg_value")
    return value if type(value) is int and value >= 0 and item.get("status") == "异常" else None


def diagnosis_band_path(key):
    return f"detail.kpi_evidence[{key}].avg_value"


def _source(row, tool, path, ap, band, label, unit):
    d = row.get("data")
    if row.get("tool_name") != tool or row.get("status") != "success" or not isinstance(d, dict):
        return None, path
    if d.get("data_status") not in (None, "ok") or d.get("status") in ("no_data","insufficient_data","failed","error"):
        return None, path
    scope = _get(d,"query_ref.ap_id") or _get(d,"scope.ap_id") or _get(row,"arguments.ap_id")
    if ap and scope and ap != scope:
        return None, path
    if tool == "fault_diagnosis":
        for key in _DIAG_BAND_LABELS:
            if path == diagnosis_band_path(key):
                return diagnosis_band_value(row, key, ap), path
        return None, path
    if tool == "get_heatmap" and label in _METRICS:
        if d.get("metric") != _METRICS[label][0] or d.get("unit") != unit:
            return None, path
    if tool == "compare_windows":
        metric_key = path.split(".")[1]
        # 基准为零或缺失时不能给出相对变化率。
        if path.endswith(".mean_change_pct") and "baseline_window" in d:
            base = _decimal(_get(d, "baseline_window.metrics." + metric_key + ".mean"))
            if base is None or base == 0:
                return None, path
    if band:
        if ap and not scope:
            return None, path
        field = {"statistics.power_dbm.mean":"power_mean", "statistics.occupancy_pct.mean":"occupancy_mean",
                 "scope.samples":"sample_count"}.get(path)
        if not field:
            return None, path
        item = _one(d.get("bands"),"band_id",band)
        return item.get(field), f"bands[{band}].{field}"
    if ap and not scope:
        if tool == "query_spectrum":
            field = {"statistics.power_dbm.mean":"power_mean","statistics.occupancy_pct.mean":"occupancy_mean",
                     "scope.samples":"sample_count"}.get(path)
            item = _one(d.get("per_ap"),"ap_id",ap)
            if field:
                return item.get(field), f"per_ap[{ap}].{field}"
            if not item:
                return None,path
        elif tool == "get_topology":
            item = _one(_get(d,"detail.per_ap"),"ap_id",ap)
            if path == "detail.ue_count":
                return item.get("ue_count"), f"detail.per_ap[{ap}].ue_count"
            if not item or _get(d,"detail.ap_count") != 1:
                return None, path
        else:
            return None, path
    if path == "summary.weak_grid_count":
        weak = _get(d, path)
        total = _get(d, "value_stats.grid_count")
        sampled = _get(d, "summary.sampled_grid_count")
        if (d.get("metric") != "rsrp" or d.get("unit") != "dBm"
                or not all(type(v) is int for v in (weak, total, sampled))
                or not (0 <= weak <= total == sampled and total > 0)):
            return None, path
    if path == "value_stats.grid_count" and _get(d,path) is None:
        path = "grid_count"
    return _get(d,path), path


def extra_checks(sentence, refs, records):
    checks, errors = [], []
    tools = {row.get("tool_name") for row in records.values()}

    def add(m, tool, path, label, unit, stat, band=None, direction=1, bad=False):
        aps, ids = claim_scope(sentence, m.start(), refs)
        ap = next(iter(aps)) if len(aps) == 1 else None
        given = (m["u"] or "").replace("％","%")
        if stat == "count" and (not given or (label in ("AP","UE") and given in ("台","名"))):
            given = unit
        if given.lower() == "mbit/s":
            given = "Mbps"
        raw_number = _decimal(m["n"])
        n = raw_number if direction == 1 else raw_number.copy_negate()
        choices = {}
        for ref in sorted(ids):
            row = records.get(ref, {})
            raw, source = _source(row, tool, path, ap, band, label, unit)
            expected = _decimal(raw)
            if expected is not None:
                choices.setdefault(expected, []).append(ref+"."+source)
        reason = None
        if bad:
            reason = "请明确统计对象和变化方向"
        elif given.lower() != unit.lower():
            reason = f"预期单位为 {unit}"
        elif not choices:
            reason = "缺少同句、同对象的有效结构化证据"
        elif len(choices) > 1:
            reason = "来源数值不一致，请分句引用"
        elif n not in choices:
            reason = f"证据值为 {next(iter(choices))}{unit}"
        if reason:
            errors.append(f"{label} {n}{given}：{reason}")
        checks.append(dict(metric=label, value=str(n), unit=given, stat=stat,
                           period="comparison" if tool=="compare_windows" else "current_window",
                           ap_ids=sorted(aps), references=sorted(ids), sources=choices.get(n,[]), ok=not reason))

    for m in _SPEC.finditer(sentence):
        if re.search(r"发射$|调整$|配置$",sentence[:m.start()]):
            continue
        if not (m["pre"] or m["suffix"] or "频谱" in sentence or
                "query_spectrum" in tools):
            continue
        before = sentence[:m.start()]
        # 同一分句优先；“band-0 至 band-49”是范围，不能当作单频段。
        prev = re.split(r"[，,、]", before.lower())
        bands = set(_BAND.findall(prev[-1]))
        if not bands and len(prev) > 1 and not re.search("总体|整体|全频段",prev[-1]):
            if not re.search(r"band-\d+\s*(?:至|到|~|～|—|-)\s*band-|覆盖|频段范围",prev[-2]):
                bands = set(_BAND.findall(prev[-2]))
        power = m["name"] == "功率"
        add(m, "query_spectrum", "statistics.power_dbm.mean" if power else "statistics.occupancy_pct.mean",
            m["name"], "dBm" if power else "%", "mean", next(iter(bands)) if len(bands)==1 else None,
            bad=len(bands)>1)

    seen = set()
    for pattern in (_DIAG_BAND, _DIAG_BAND_REVERSE):
        for m in pattern.finditer(sentence):
            if m.span("n") in seen:
                continue
            seen.add(m.span("n"))
            key = ("spectrum_power_bands" if m["kind"] == "功率" else "spectrum_occupancy_bands")
            add(m, "fault_diagnosis", diagnosis_band_path(key), _DIAG_BAND_LABELS[key], "个", "count")
    for pattern in _WEAK_COUNTS:
        for m in pattern.finditer(sentence):
            if m.span("n") not in seen:
                seen.add(m.span("n"))
                add(m, "get_heatmap", "summary.weak_grid_count", "弱覆盖网格", "个", "count")
    for pattern in (_COUNT, _LABEL_COUNT):
        for m in pattern.finditer(sentence):
            if m.span("n") in seen:
                continue
            seen.add(m.span("n"))
            label = m["label"].upper().replace("关联用户","UE")
            tool, path, unit = _COUNT_KEYS[label]
            # 诊断涉及的 AP 数、仿真受影响的 UE 数并非拓扑实体总数。
            if tool == "get_topology" and "get_topology" not in tools and not re.search(
                    "拓扑|连接|节点|关联用户", sentence):
                continue
            if label in ("AP", "UE") and re.search(
                    r"受损|受益|异常|待查|故障|受影响", sentence[max(0,m.start()-7):m.start()]):
                continue
            add(m, tool, path, label, unit, "count")

    for m in _SHORT.finditer(sentence):
        names = _NAMES.findall(sentence[:m.start()])
        if not names or "get_heatmap" not in tools:
            continue
        name = names[-1].upper()
        _, unit = _METRICS[name]
        stat = {"最低":"min", "最小":"min", "最高":"max", "最大":"max",
                "中位":"median", "均值":"mean"}[m["kind"][:2]]
        add(m, "get_heatmap", "value_stats."+stat, name, "%" if name=="PRB" else unit, stat)

    for m in _CHANGE.finditer(sentence):
        names = _NAMES.findall(sentence[:m.start("n")])
        if not names:
            continue
        name = names[-1].upper()
        key, unit = _METRICS[name]
        kind = m["kind"]
        if "compare_windows" not in tools and not re.search("基准|窗口对比|两窗口|变化率|均值差",sentence):
            continue
        if kind in ("下降","减少","提高","上升","增加","降低") and not m["name"]:
            # 不把同句里设备数量等变化绑定到前文 KPI。
            clause = re.split("[，,、]",sentence[:m.start()])[-1]
            if re.search("用户|接入点|连接|采样|节点",clause):
                continue
        relative = kind in ("变化率","相对变化率","变化百分比") or (
            kind not in ("差值","差额","差","变化量") and m["u"] in ("%","％"))
        stat = "mean_change_pct" if relative else "mean_delta"
        down, up = kind in ("下降","减少","降低"), kind in ("上升","增加","提高")
        add(m, "compare_windows", f"comparison.{key}.{stat}", name, "%" if relative else unit,
            stat, direction=-1 if down else 1, bad=(down or up) and _decimal(m["n"]) < 0)
    return checks, errors
