
"""AI-NetTune V2：最终回答证据一致性校验器。

第一阶段：
1. 检查证据编号是否存在。
2. 检查引用证据是否执行成功。
3. 检查有成功证据时是否提供引用。
4. 不修改原始证据，不自动修饰模型答案。
"""

from __future__ import annotations

import re
from typing import Any
from .hypothesis_claims import validate_claims
from .case_claims import case_claim_errors
from .hypothesis_refs import citation_text


EVIDENCE_ID_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])E[0-9]{3,}(?![A-Za-z0-9_])",
    re.IGNORECASE,
)


class AnswerValidator:
    """对大模型最终回答进行基础证据校验。"""

    def validate(
        self,
        answer: str,
        evidence: list[dict[str, Any]],
    ) -> dict[str, Any]:

        violations: list[str] = []

        if not isinstance(answer, str) or not answer.strip():
            return {
                "ok": False,
                "violations": ["最终回答不能为空"],
                "cited_evidence": [],
                "valid_evidence": [],
            }

        if not isinstance(evidence, list):
            return {
                "ok": False,
                "violations": ["证据列表格式错误"],
                "cited_evidence": [],
                "valid_evidence": [],
            }

        # 建立证据编号索引。
        evidence_map: dict[str, dict] = {}

        for item in evidence:
            if not isinstance(item, dict):
                violations.append("证据列表中存在非法记录")
                continue

            evidence_id = item.get("evidence_id")

            if not isinstance(evidence_id, str):
                violations.append("证据记录缺少有效编号")
                continue

            evidence_id = evidence_id.upper()

            if evidence_id in evidence_map:
                violations.append(
                    f"存在重复证据编号：{evidence_id}"
                )
                continue

            evidence_map[evidence_id] = item

        # 提取回答中引用的编号。
        cited = sorted({
            item.upper()
            for item in EVIDENCE_ID_PATTERN.findall(citation_text(answer, evidence_map.values()))
        })

        valid_evidence: list[str] = []

        # 检查引用是否存在，以及工具是否成功。
        for evidence_id in cited:

            record = evidence_map.get(evidence_id)

            if record is None:
                violations.append(
                    f"引用了不存在的证据：{evidence_id}"
                )
                continue

            if record.get("status") != "success":
                violations.append(
                    f"引用了执行失败的证据：{evidence_id}"
                )
                continue

            valid_evidence.append(evidence_id)

        # 如果有成功证据，最终回答必须至少引用一条。
        successful_ids = {
            evidence_id
            for evidence_id, record in evidence_map.items()
            if record.get("status") == "success"
        }

        if successful_ids and not cited:
            violations.append(
                "存在成功工具证据，但最终回答没有引用证据编号"
            )

        if not violations:
            violations.extend(case_claim_errors(answer, evidence_map, EVIDENCE_ID_PATTERN))
            violations.extend(validate_claims(answer, evidence_map, EVIDENCE_ID_PATTERN))

        return {
            "ok": not violations,
            "violations": violations,
            "cited_evidence": cited,
            "valid_evidence": valid_evidence,
        }


def validate_answer(
    answer: str,
    evidence: list[dict[str, Any]],
) -> dict[str, Any]:
    """提供便于其他模块调用的函数接口。"""

    return AnswerValidator().validate(answer, evidence)
