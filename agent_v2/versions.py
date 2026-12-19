"""V2 版本信息采集：数据版本、仿真配置版本、算法与口径版本。

设计约束：
- 不加载重的 main 模块：只在 main 已被服务/工具加载时读取其 _data_version()；
- 证据记录与接口响应附带同一份版本信息，便于前端丢弃过期响应、复盘口径。
"""
from __future__ import annotations

import hashlib
import sys
from typing import Any

VERSION_SCHEMA = "versions-v1"


def _digest_data_version(raw: Any) -> str | None:
    if not isinstance(raw, (tuple, list)) or not raw:
        return None
    text = "|".join(f"{item:.6f}" if isinstance(item, float) else str(item) for item in raw)
    return "data-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def collect_version_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "schema": VERSION_SCHEMA,
        "data_version": None,
        "config_version": None,
        "config_revision": None,
        "data_source": "raw",
        "algo_version": None,
        "criteria_version": None,
        "stats_version": None,
        "rank_version": None,
        "impact_version": None,
        "spectrum_version": None,
        "topology_version": None,
        "heatmap_version": None,
        "case_schema": None,
    }
    try:
        from .hypothesis import CRITERIA_VERSION
        info["criteria_version"] = CRITERIA_VERSION
    except Exception:  # noqa: BLE001
        pass
    try:
        from .statistics import STATS_VERSION
        info["stats_version"] = STATS_VERSION
    except Exception:  # noqa: BLE001
        pass
    try:
        from .plan_simulation import RANK_VERSION
        info["rank_version"] = RANK_VERSION
    except Exception:  # noqa: BLE001
        pass
    try:
        from .user_impact import IMPACT_VERSION
        info["impact_version"] = IMPACT_VERSION
    except Exception:  # noqa: BLE001
        pass
    try:
        from .network_tools import HEATMAP_VERSION, SPECTRUM_VERSION, TOPOLOGY_VERSION
        info["spectrum_version"] = SPECTRUM_VERSION
        info["topology_version"] = TOPOLOGY_VERSION
        info["heatmap_version"] = HEATMAP_VERSION
    except Exception:  # noqa: BLE001
        pass
    try:
        from .case_repository import CASE_SCHEMA_VERSION
        info["case_schema"] = CASE_SCHEMA_VERSION
    except Exception:  # noqa: BLE001
        pass
    try:
        from .envelope import ENVELOPE_SCHEMA_VERSION
        info["envelope_schema"] = ENVELOPE_SCHEMA_VERSION
    except Exception:  # noqa: BLE001
        pass

    try:
        import sim_config
        current = sim_config.current() or {}
        info["config_version"] = current.get("id")
        info["config_revision"] = sim_config.revision()
        info["data_source"] = "simulation" if current else "raw"
    except Exception:  # noqa: BLE001
        pass
    try:
        import simulation_engine
        info["algo_version"] = getattr(simulation_engine, "ALGO_VERSION", None)
    except Exception:  # noqa: BLE001
        pass

    main = sys.modules.get("main")
    if main is not None and callable(getattr(main, "_data_version", None)):
        try:
            raw = main._data_version()
            info["data_version"] = _digest_data_version(raw)
            if isinstance(raw, (tuple, list)) and len(raw) >= 2:
                info["network_mtime"] = raw[0]
                info["spectrum_mtime"] = raw[1]
            if isinstance(raw, (tuple, list)) and len(raw) >= 3:
                info["config_revision"] = raw[2]
        except Exception:  # noqa: BLE001
            pass
    return info