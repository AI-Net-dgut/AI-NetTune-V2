"""对本机已启动的 V2 应用发起一次真实模型查询。"""
import json
import sys
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


def main():
    body = {"message": "仅查询 RSRP 均值，保留原始精度和单位，引用证据编号。",
            "scenario": "校园", "window_start": "2026-01-03 09:00:00",
            "window_end": "2026-01-03 10:00:00"}
    req = Request("http://127.0.0.1:8000/api/v2/agent/chat",
                  data=json.dumps({**body, "include_debug": True}).encode(), headers={"Content-Type":"application/json"})
    try:
        with urlopen(req, timeout=180) as response:
            result = json.load(response)
    except HTTPError as exc:
        print(exc.code, exc.read().decode("utf-8", "replace")[:500])
        return 1
    except (URLError, TimeoutError) as exc:
        print("请确认 v2_main:app 已在 8000 端口运行。", exc)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    data = result.get("data") or {}
    check = data.get("answer_validation") or {}
    metrics = check.get("metrics") or {}
    ok = (result.get("code") == 0 and data.get("status") == "success"
          and check.get("ok") is True and check.get("window", {}).get("status") == "passed"
          and metrics.get("status") == "passed"
          and any(m["metric"] == "RSRP" and m["ok"] for m in metrics.get("checks", [])))
    print("[通过] V2 接口、证据、RSRP 和时间窗口核对成功" if ok else "[未通过] 请检查返回结果")
    return int(not ok)


if __name__ == "__main__":
    sys.exit(main())
