"""V2 历史案例管理：案例保存、检索、来源记录、复核状态与版本管理。

存储默认位于项目 data/v2_cases.json，可用环境变量 NETTUNE_V2_CASES_PATH 覆盖。
历史案例只作为参考线索，不等同于当前事实；检索结果会显式返回 notice。
"""
from __future__ import annotations

import json
import os
import re
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CASE_SCHEMA_VERSION = "case-v1"
VALID_REVIEW_STATUS = ("pending", "approved", "rejected", "needs_revision")
VALID_SCENARIOS = ("校园", "商场", "体育馆")
UPDATABLE_FIELDS = (
    "title", "scenario", "summary", "ap_id", "user_id", "window", "symptoms",
    "root_cause", "hypotheses", "plan", "outcome", "evidence_ids", "source", "tags",
)
NOTICE = "历史案例仅作参考线索，不代表当前网络事实；引用前需结合当前窗口与对象重新核实。"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default_path() -> Path:
    env = os.getenv("NETTUNE_V2_CASES_PATH")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent / "data" / "v2_cases.json"


def _clean_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [deepcopy(item) for item in value]
    return [value]


def _validate_status(status: str) -> str:
    if status not in VALID_REVIEW_STATUS:
        raise ValueError(
            f"review_status 必须是 {', '.join(VALID_REVIEW_STATUS)}，收到 {status!r}")
    return status


def _validate_scenario(scenario: str) -> str:
    if scenario not in VALID_SCENARIOS:
        raise ValueError(f"scenario 仅支持 {'/'.join(VALID_SCENARIOS)}，收到 {scenario!r}")
    return scenario


class CaseRepository:
    """JSON 文件版本库；每个案例保留完整历史版本。"""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else _default_path()

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"schema_version": CASE_SCHEMA_VERSION, "cases": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"案例库读取失败：{exc}") from None
        if not isinstance(data, dict) or not isinstance(data.get("cases"), dict):
            raise ValueError("案例库格式损坏：缺少 cases 对象")
        return data

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def save(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("案例内容必须是对象")
        title = str(payload.get("title") or "").strip()
        summary = str(payload.get("summary") or "").strip()
        if not title:
            raise ValueError("title 不能为空")
        if not summary:
            raise ValueError("summary 不能为空")
        scenario = _validate_scenario(str(payload.get("scenario") or ""))
        review_status = _validate_status(str(payload.get("review_status") or "pending"))

        now = _now()
        case_id = f"CASE-{uuid.uuid4().hex[:8]}"
        source = payload.get("source")
        if source is None:
            source = {"type": "manual", "reference": payload.get("source_ref")}
        elif isinstance(source, str):
            source = {"type": "manual", "reference": source}
        elif not isinstance(source, dict):
            raise ValueError("source 必须是字符串或对象")
        record = {
            "case_id": case_id,
            "version": 1,
            "title": title,
            "scenario": scenario,
            "summary": summary,
            "ap_id": payload.get("ap_id") or None,
            "user_id": payload.get("user_id") or None,
            "window": {
                "start": payload.get("win_start") or payload.get("window_start"),
                "end": payload.get("win_end") or payload.get("window_end"),
            },
            "symptoms": payload.get("symptoms") or "",
            "root_cause": payload.get("root_cause") or "",
            "hypotheses": _clean_list(payload.get("hypotheses")),
            "plan": deepcopy(payload.get("plan") or {}),
            "outcome": deepcopy(payload.get("outcome") or {}),
            "evidence_ids": _clean_list(payload.get("evidence_ids")),
            "source": {
                **deepcopy(source),
                "recorded_at": now,
            },
            "tags": _clean_list(payload.get("tags")),
            "review_status": review_status,
            "review_history": [],
            "created_at": now,
            "updated_at": now,
        }
        data = self._load()
        data["cases"][case_id] = {
            "case_id": case_id,
            "current_version": 1,
            "versions": [record],
        }
        self._save(data)
        return deepcopy(record)

    def get(self, case_id: str, version: int | None = None) -> dict[str, Any]:
        data = self._load()
        entry = data["cases"].get(case_id)
        if entry is None:
            raise KeyError(f"未找到案例 {case_id}")
        versions = entry.get("versions") or []
        if version is None:
            return deepcopy(versions[-1])
        for record in versions:
            if int(record.get("version", 0)) == int(version):
                return deepcopy(record)
        raise KeyError(f"案例 {case_id} 不存在版本 {version}")

    def versions(self, case_id: str) -> list[dict[str, Any]]:
        data = self._load()
        entry = data["cases"].get(case_id)
        if entry is None:
            raise KeyError(f"未找到案例 {case_id}")
        return deepcopy(entry.get("versions") or [])

    def _append_version(self, case_id: str, record: dict[str, Any]) -> dict[str, Any]:
        data = self._load()
        entry = data["cases"].get(case_id)
        if entry is None:
            raise KeyError(f"未找到案例 {case_id}")
        versions = entry.get("versions") or []
        new_version = int(versions[-1]["version"]) + 1 if versions else 1
        new_record = deepcopy(record)
        new_record["version"] = new_version
        new_record["updated_at"] = _now()
        versions.append(new_record)
        entry["current_version"] = new_version
        entry["versions"] = versions
        self._save(data)
        return deepcopy(new_record)

    def update(self, case_id: str, changes: dict[str, Any],
               expected_version: int | None = None) -> dict[str, Any]:
        current = self.get(case_id)
        if expected_version is not None and int(expected_version) != int(current["version"]):
            raise ValueError(
                f"案例版本冲突：当前 v{current['version']}，期望 v{expected_version}")
        if not isinstance(changes, dict):
            raise ValueError("changes 必须是对象")
        new_record = deepcopy(current)
        for key, value in changes.items():
            if key not in UPDATABLE_FIELDS:
                raise ValueError(f"不支持更新字段：{key}")
            if key == "scenario":
                value = _validate_scenario(str(value))
            if key in {"title", "summary"}:
                value = str(value or "").strip()
                if not value:
                    raise ValueError(f"{key} 不能为空")
            new_record[key] = deepcopy(value)
        return self._append_version(case_id, new_record)

    def review(self, case_id: str, review_status: str, reviewer: str | None = None,
               note: str = "", expected_version: int | None = None) -> dict[str, Any]:
        status = _validate_status(review_status)
        current = self.get(case_id)
        if expected_version is not None and int(expected_version) != int(current["version"]):
            raise ValueError(
                f"案例版本冲突：当前 v{current['version']}，期望 v{expected_version}")
        new_record = deepcopy(current)
        new_record["review_status"] = status
        history = list(new_record.get("review_history") or [])
        history.append({
            "status": status,
            "reviewer": reviewer,
            "note": note or "",
            "at": _now(),
            "from_version": current["version"],
        })
        new_record["review_history"] = history
        return self._append_version(case_id, new_record)

    def retrieve(self, *, query: str | None = None, scenario: str | None = None,
                 ap_id: str | None = None, review_status: str | None = None,
                 tags: list[str] | None = None, limit: int = 5) -> dict[str, Any]:
        if review_status is not None:
            _validate_status(review_status)
        if scenario is not None:
            _validate_scenario(scenario)
        if limit is None or int(limit) < 1:
            raise ValueError("limit 必须是正整数")
        limit = min(int(limit), 50)
        data = self._load()
        query_text = (query or "").strip().lower()
        terms = [term for term in re.split(r"[\s,，;；]+", query_text) if term]
        wanted_tags = {str(tag).strip().lower() for tag in (tags or []) if str(tag).strip()}

        matched: list[tuple[int, dict[str, Any]]] = []
        for entry in data["cases"].values():
            versions = entry.get("versions") or []
            if not versions:
                continue
            record = versions[-1]
            if scenario and record.get("scenario") != scenario:
                continue
            if ap_id and str(record.get("ap_id") or "").lower() != str(ap_id).lower():
                continue
            if review_status and record.get("review_status") != review_status:
                continue
            record_tags = {str(tag).strip().lower() for tag in (record.get("tags") or [])}
            if wanted_tags and not wanted_tags.issubset(record_tags):
                continue
            searchable = " ".join(str(part or "") for part in (
                record.get("title"), record.get("summary"), record.get("symptoms"),
                record.get("root_cause"), record.get("ap_id"), record.get("user_id"),
                " ".join(map(str, record.get("tags") or [])),
            )).lower()
            score = 0
            if query_text:
                if query_text in searchable:
                    score += 3
                score += sum(1 for term in terms if term in searchable)
                if score == 0:
                    continue
            matched.append((score, record))

        def _sort_key(item: tuple[int, dict[str, Any]]):
            score, record = item
            try:
                stamp = datetime.fromisoformat(record.get("updated_at") or "").timestamp()
            except (TypeError, ValueError):
                stamp = 0.0
            return (-score, -int(record.get("version", 1)), -stamp, str(record.get("case_id")))

        matched.sort(key=_sort_key)
        total = len(matched)
        selected = [deepcopy(record) for _, record in matched[:limit]]
        return {
            "total": total,
            "displayed": len(selected),
            "query": query,
            "filters": {"scenario": scenario, "ap_id": ap_id,
                        "review_status": review_status, "tags": list(tags or [])},
            "cases": selected,
            "notice": NOTICE,
        }


# ====================== V2 工具入口 ======================
def retrieve_cases(
    query: str | None = None,
    scenario: str | None = None,
    ap_id: str | None = None,
    review_status: str | None = None,
    tags: list[str] | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """检索历史案例；结果仅作参考线索，并带复核状态与版本号。"""
    result = CaseRepository().retrieve(
        query=query, scenario=scenario, ap_id=ap_id,
        review_status=review_status, tags=tags, limit=limit)
    result["reply"] = (f"检索到 {result['total']} 条历史案例，展示前 {result['displayed']} 条；"
                       f"{NOTICE}")
    result["intent"] = "retrieve_cases"
    return result


def save_case(
    title: str,
    scenario: str,
    summary: str,
    ap_id: str | None = None,
    user_id: str | None = None,
    win_start: str | None = None,
    win_end: str | None = None,
    symptoms: str | None = None,
    root_cause: str | None = None,
    plan: dict[str, Any] | None = None,
    outcome: dict[str, Any] | None = None,
    evidence_ids: list[str] | None = None,
    source: str | None = None,
    source_ref: str | None = None,
    tags: list[str] | None = None,
    review_status: str = "pending",
) -> dict[str, Any]:
    """保存一条历史案例（v1，默认待复核）。"""
    record = CaseRepository().save({
        "title": title, "scenario": scenario, "summary": summary,
        "ap_id": ap_id, "user_id": user_id, "win_start": win_start, "win_end": win_end,
        "symptoms": symptoms, "root_cause": root_cause, "plan": plan or {},
        "outcome": outcome or {}, "evidence_ids": evidence_ids or [],
        "source": source, "source_ref": source_ref, "tags": tags or [],
        "review_status": review_status,
    })
    return {
        "reply": f"已保存历史案例 {record['case_id']}（v{record['version']}，{record['review_status']}）。",
        "intent": "save_case",
        "data_status": "ok",
        "case": record,
    }


def review_case(
    case_id: str,
    review_status: str,
    reviewer: str | None = None,
    note: str | None = None,
    expected_version: int | None = None,
) -> dict[str, Any]:
    """更新案例复核状态，并生成新版本（旧版本保留）。"""
    record = CaseRepository().review(
        case_id, review_status, reviewer=reviewer, note=note or "",
        expected_version=expected_version)
    return {
        "reply": f"案例 {case_id} 已更新为 {review_status}，当前版本 v{record['version']}。",
        "intent": "review_case",
        "data_status": "ok",
        "case": record,
    }