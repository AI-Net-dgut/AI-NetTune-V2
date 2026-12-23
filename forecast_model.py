# forecast_model.py —— 区域信号/频谱态势预测（P1 任务1：程思源）
# 职责：1小时聚合 → Prophet 时序预测（含置信区间）→ 契约兼容输出
# 设计：
#   - 输入：filter_rows 过滤后的原始行（与 main.py 同一数据源）
#   - 聚合：UE × 指标 × 1 小时桶（rsrp/sinr/throughput 均值）
#   - 训练/测试：split = max(int(n*0.8), n-horizon)（默认窗口 → 696/24，不是固定 80/20）→ true/predicted/MAPE
#   - 未来预测：测试段后再延伸 forecast_horizon 小时，输出 yhat/lower/upper
#   - 容错：序列过短或 Prophet 失败 → 自动降级 moving_average，保证接口永不崩
# 答辩口径：预测模块统一表述为"区域信号/频谱态势预测"，页面标注"未来预测"
import logging
import os
import threading
import time
from datetime import datetime

import numpy as np
import pandas as pd

logger = logging.getLogger("forecast_model")
logger.setLevel(logging.ERROR)

DEFAULT_METRICS = ["rsrp", "sinr", "throughput"]
TRAIN_RATIO = 0.8          # 训练比例下限；实际切分 = max(int(n*TRAIN_RATIO), n-horizon)
FORECAST_HORIZON = 24      # 未来延伸 24 小时（1 天）

# Prophet 单次拟合的时间上限（秒）。**Prophet 本身是能用的**——本项目演示机
# 启动预热实测 2.1 秒即成功，接口10 全程走 prophet。这个超时是给"环境不在状态"兜底：
# 受限沙箱、首次 Stan 模型编译、缺 C++ 工具链等情况下，首次拟合可能长时间不返回
# （只读沙箱里实测过 400+ 秒无响应），而前端 45 秒就超时。
# 超时后本进程改用 moving_average，并在 limitations 里如实说明原因。
PROPHET_TIMEOUT_SEC = float(os.getenv("NETTUNE_PROPHET_TIMEOUT", "20"))
_prophet_state = {"disabled": False, "reason": ""}
# 预热状态：warming=True 期间到达的请求直接用移动平均，避免和预热线程抢着等超时
_warm_state = {"warming": False, "done": False, "ok": None}
_warm_lock = threading.Lock()

# Prophet 拟合失败时禁止输出优化日志刷屏
# 【Windows 修复】prophet 依赖 cmdstanpy，其 Windows 路径会执行 where.exe tbb.dll 探测；
# 在 detached/沙箱启动的进程（如 uvicorn -WindowStyle Hidden）里该探测输出解码异常导致
# CmdStanPyBackend 加载失败（Prophet object has no attribute 'stan_backend'）。
# 对策：导入 prophet 前先把自带 TBB 目录预置进 PATH，让探测直接命中、不走异常分支。
try:
    import importlib.resources

    _local_cmdstan = importlib.resources.files("prophet") / "stan_model" / "cmdstan-2.37.0"
    _tbb = _local_cmdstan / "stan" / "lib" / "stan_math" / "lib" / "tbb"
    if _tbb.is_dir():
        import os as _os
        _os.environ["PATH"] = str(_tbb) + _os.pathsep + _os.environ.get("PATH", "")
except Exception:
    pass

try:
    from prophet import Prophet
    _HAS_PROPHET = True
except Exception:
    _HAS_PROPHET = False


def _hour_bin(ts: str) -> str | None:
    """时间戳 → 1 小时桶（"2026-01-01 01:00"），解析失败返回 None"""
    try:
        dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return dt.replace(minute=0, second=0).strftime("%Y-%m-%d %H:%M")


def aggregate_hourly(rows: list[dict], metrics: list[str]) -> dict:
    """rows → {ue: {metric: (bins[], vals[])}}，按 1 小时桶聚合均值，时间升序"""
    buckets = {}
    for r in rows:
        k = _hour_bin(r["timestamp"])
        if k is None:
            continue
        ue = r["user_id"]
        for m in metrics:
            try:
                v = float(r[m])
            except (KeyError, TypeError, ValueError):
                continue
            b = buckets.setdefault(ue, {}).setdefault(m, {})
            b.setdefault(k, []).append(v)
    out = {}
    for ue, by_metric in buckets.items():
        out[ue] = {}
        for m, grouped in by_metric.items():
            items = sorted(grouped.items())
            out[ue][m] = ([k for k, _ in items], [round(sum(vs) / len(vs), 2) for _, vs in items])
    return out


def _ma_fallback(vals: list[float], horizon: int, reason: str = "") -> dict:
    """降级：移动平均(win=3) 预测测试段均值 + 未来恒定预测，返回契约结构。

    reason 用于如实说明"为什么没用 Prophet"（超时/拟合失败/未安装），
    由接口 10 的 limitations 透出，避免"降级了却看不出原因"。
    """
    n = len(vals)
    if n < 4:
        return None
    # 测试段切分必须与 Prophet 路径**完全一致**（max(int(n*0.8), n-horizon)），
    # 否则两条路径的 mae/rmse/mape/true_mean 与 predicted 长度含义不同却共用同名字段
    # （独立审计 P2：n=720、horizon=24 时 MA 切 144 点、Prophet 切 24 点，
    # 报表里 MA 看起来"更准 33%~45%"，同切分下其实是 Prophet 好 11%~18%）。
    # 守卫：horizon<=0 时 split=n-horizon≥n → 测试段为空 → sum(test)/len(test) 除零
    # （复审 P3：接口 10 的 horizon 固定 24，线上不可达；但 build_series(rows, metrics, 0)
    #  是合法签名调用，不应该抛异常）
    if horizon <= 0 or n - horizon < 1:
        horizon = max(1, n - 1)
    split = max(2, max(int(n * TRAIN_RATIO), n - horizon))
    train, test = vals[:split], vals[split:]
    ma = train[-3:] if len(train) >= 3 else train
    pred_c = sum(ma) / len(ma)
    true_c = sum(test) / len(test)
    # 降级时也给出同一套误差指标：预测是常数，MAE/RMSE 就是测试段相对该常数的离散度
    metrics = _error_metrics(test, [pred_c] * len(test))
    return {
        "method": "moving_average",
        "true_mean": round(true_c, 2),
        "pred_mean": round(pred_c, 2),
        **metrics,
        # 测试段的常数预测：前端"真实 vs 预测"对比图需要它画预测线，
        # 缺了这条线图上就只剩实测，看不到对比（此前降级路径漏了这个字段）。
        "predicted": [round(pred_c, 2)] * len(test),
        "forecast": [round(pred_c, 2)] * horizon,
        "lower": [round(pred_c, 2)] * horizon,
        "upper": [round(pred_c, 2)] * horizon,
        "degrade_reason": reason,
        # 实际切分（前端必须按真实值展示，不能写死"前 80%/后 20%"）：
        # split = max(int(n*0.8), n-horizon)，168 点 + horizon 24 → 144/24 ≈ 85.7%/14.3%
        "split_points": split,
        "train_points": len(train),
        "test_points": len(test),
        "total_points": n,
    }


def _error_metrics(y_true, y_pred) -> dict:
    """测试段上的真实误差指标。

    * MAE / RMSE 有量纲（dBm / dB / Mbps），是对外展示的主指标；
    * MAPE 对 dBm 这类"负值且绝对值大"的指标基本没有意义（分母 -90 会让百分比极小），
      所以只在真值远离 0 时计算，并在文档里注明它不是主要依据。

    历史问题：旧实现把 method 里的 mape 算成"测试段均值差 ÷ 均值"，
    那是"两个均值的相对差"，不是逐点误差，却被前端标注为 MAPE 展示。
    """
    t = np.asarray(y_true, dtype=float)
    p = np.asarray(y_pred, dtype=float)
    n = min(len(t), len(p))
    if n == 0:
        return {"mae": None, "rmse": None, "mape": None}
    t, p = t[:n], p[:n]
    diff = t - p
    mae = float(np.mean(np.abs(diff)))
    rmse = float(np.sqrt(np.mean(diff ** 2)))
    mask = np.abs(t) > 1e-6
    mape = float(np.mean(np.abs(diff[mask] / t[mask])) * 100) if mask.any() else None
    return {
        "mae": round(mae, 2),
        "rmse": round(rmse, 2),
        "mape": round(min(mape, 999.0), 2) if mape is not None else None,
    }


def _run_with_timeout(fn, timeout_sec: float):
    """在可丢弃的守护线程里执行 fn，超过 timeout 就放弃。

    Prophet 底层是 Stan（C++），Python 侧无法中断；但请求不能无限等——
    正常环境首次拟合 2 秒级即可返回，可受限沙箱/首次 Stan 编译等情况下
    可能长时间不返回（实测过 400+ 秒），而前端 45 秒就超时了。
    这里超时即放弃等待，并让上层降级。
    被放弃的线程是 daemon，不会阻止进程退出。
    """
    box: dict = {}

    def runner():
        try:
            box["value"] = fn()
        except BaseException as exc:      # noqa: BLE001 - 原样抛回调用方
            box["error"] = exc

    th = threading.Thread(target=runner, name="prophet-fit", daemon=True)
    th.start()
    th.join(timeout_sec)
    if th.is_alive():
        raise TimeoutError(f"Prophet 拟合超过 {timeout_sec:.0f} 秒仍未返回")
    if "error" in box:
        raise box["error"]
    return box.get("value")


def prophet_series(bins: list[str], vals: list[float], horizon: int) -> dict:
    """单个 UE × 指标序列的 Prophet 预测。
    返回 {true_mean, pred_mean, mae, rmse, mape, predicted(测试段), forecast, lower, upper}"""
    n = len(vals)
    if n < 24:  # 至少 24 个点（1 天）才训练
        return _ma_fallback(vals, horizon)

    # 与降级路径**同一个公式**（复审 P3：这里原先少了 max(2, …)，两处口径靠
    # n>=4 的调用约束巧合一致，是下一个分叉点）
    split = max(2, max(int(n * TRAIN_RATIO), n - horizon))
    train_df = pd.DataFrame({"ds": pd.to_datetime(bins[:split]), "y": vals[:split]})
    test_df = pd.DataFrame({"ds": pd.to_datetime(bins[split:]), "y": vals[split:]})

    if not _HAS_PROPHET or len(train_df) < 12:
        return _ma_fallback(vals, horizon)

    # 一旦本进程内某次拟合超时，后续全部直接降级：
    # 否则每个 UE×指标都要再等一次超时，接口 10 会变成"永远很慢"。
    if _prophet_state["disabled"]:
        return _ma_fallback(vals, horizon, _prophet_state["reason"])
    # 启动预热正在进行：本次先给移动平均，避免用户和预热线程一起等超时
    if _warm_state["warming"]:
        return _ma_fallback(vals, horizon, "模型预热中，本次先用移动平均")

    def fit_and_predict():
        m = Prophet(
            seasonality_mode="additive",
            daily_seasonality=True,
            weekly_seasonality=True,
            yearly_seasonality=False,   # 30 天数据无年周期
        )
        m.fit(train_df)
        pred = m.predict(test_df)
        # 未来延伸：从最后一个训练点起 +horizon 小时
        future = m.make_future_dataframe(periods=len(test_df) + horizon, freq="h")
        ffull = m.predict(future)
        return pred, ffull.iloc[-horizon:]

    try:
        pred, f_future = _run_with_timeout(fit_and_predict, PROPHET_TIMEOUT_SEC)

        y_true = np.array(vals[split:])
        y_pred = pred["yhat"].to_numpy()
        metrics = _error_metrics(y_true, y_pred)

        return {
            "method": "prophet",
            "true_mean": round(float(np.mean(y_true)), 2),
            "pred_mean": round(float(np.mean(y_pred)), 2),
            **metrics,
            "predicted": [round(float(v), 2) for v in y_pred],
            "forecast": [round(float(v), 2) for v in f_future["yhat"]],
            "lower": [round(float(v), 2) for v in f_future["yhat_lower"]],
            "upper": [round(float(v), 2) for v in f_future["yhat_upper"]],
            # 与降级路径同一套切分口径，前端按实际值展示（不用写死 80/20）
            "split_points": split,
            "train_points": split,
            "test_points": n - split,
            "total_points": n,
        }
    except TimeoutError as e:
        _prophet_state["disabled"] = True
        _prophet_state["reason"] = str(e)
        logger.error("%s；本进程后续请求将直接使用 moving_average", e)
        return _ma_fallback(vals, horizon, str(e))
    except Exception as e:
        import traceback
        logger.error("prophet fit failed: %s\n%s", e, traceback.format_exc())
        return _ma_fallback(vals, horizon, f"Prophet 拟合失败：{e}")


def build_series(rows: list[dict], metrics: list[str] | None = None,
                 horizon: int = FORECAST_HORIZON) -> dict:
    """总入口：rows → 契约兼容的 series 结构。
    返回 {ues, metrics, bin_size_min, series:{ue:{m:{...}}}}"""
    metrics = metrics or DEFAULT_METRICS
    agg = aggregate_hourly(rows, metrics)
    ues = sorted(agg.keys())
    series = {}
    for ue, by_metric in agg.items():
        series[ue] = {}
        for m, (bins, vals) in by_metric.items():
            r = prophet_series(bins, vals, horizon)
            if r is None:
                series[ue][m] = {"method": "none", "true_mean": None, "pred_mean": None,
                                 "mae": None, "rmse": None, "mape": None,
                                 "bins": [], "true": [], "predicted": [],
                                 "forecast_bins": [], "forecast": [], "lower": [], "upper": []}
                continue
            # bins/true 全量输出（前端对比图用）；predicted 仅测试段
            series[ue][m] = {
                **r,
                "bins": bins,
                "true": vals,
                "forecast_bins": make_future_bins(bins[-1], horizon),
            }
    return {"ues": ues, "metrics": metrics, "bin_size_min": 60, "series": series}


def make_future_bins(last_bin: str, horizon: int) -> list[str]:
    """未来桶时间标签（供 forecast_bins 使用）"""
    dt = pd.to_datetime(last_bin)
    return [(dt + pd.Timedelta(hours=h + 1)).strftime("%Y-%m-%d %H:%M") for h in range(horizon)]


def warm_up() -> None:
    """启动时在后台预热一次 Prophet，把首次拟合的开销从"用户请求"挪到"服务启动"。

    背景：Prophet 首次拟含有一次性开销（Stan 模型编译），演示机实测预热 2.1 秒成功；
    若环境不在状态（受限沙箱、缺 C++ 工具链等）则可能长时间不返回（实测过 400+ 秒）。
    若不预热，用户第一次打开"预测对比"要干等一个超时周期；预热失败则本进程永久
    降级为 moving_average，之后的请求都是毫秒级。

    预热期间到达的请求会直接走移动平均（见 prophet_series 里的 _warm_state 判断），
    不会和预热线程抢着等超时。
    """
    if not _HAS_PROPHET:
        print("[forecast] 未安装 prophet：接口10 始终使用 moving_average")
        _warm_state["done"] = True
        return

    def run():
        with _warm_lock:
            _warm_state["warming"] = True
        started = time.time()
        try:
            ds = pd.date_range("2026-01-01", periods=48, freq="h")
            y = 10.0 + np.sin(np.arange(48) / 5.0)
            frame = pd.DataFrame({"ds": ds, "y": y})

            def fit_once():
                model = Prophet(daily_seasonality=True, weekly_seasonality=False,
                                yearly_seasonality=False)
                model.fit(frame)
                model.predict(frame.tail(2))

            _run_with_timeout(fit_once, PROPHET_TIMEOUT_SEC)
            _warm_state["ok"] = True
            print(f"[forecast] Prophet 预热成功（{time.time() - started:.1f}s），接口10 使用 prophet")
        except Exception as exc:      # noqa: BLE001 - 任何失败都只降级，不影响启动
            _prophet_state["disabled"] = True
            _prophet_state["reason"] = f"启动预热失败：{exc}"
            _warm_state["ok"] = False
            print(f"[forecast] Prophet 预热未通过（{time.time() - started:.1f}s）：{exc}")
            print("[forecast] 本进程内接口10 直接使用 moving_average；"
                  "如需再试可调大 NETTUNE_PROPHET_TIMEOUT 后重启")
        finally:
            with _warm_lock:
                _warm_state["warming"] = False
                _warm_state["done"] = True

    threading.Thread(target=run, name="prophet-warmup", daemon=True).start()


# ============================================================================
# V2 预测研判：结构化输出（风险/不确定性/摘要指标/图表序列/方案）
# ============================================================================
V2_WEAK_POWER_DBM = -95.0
V2_CONGESTION_OCC_PCT = 80.0
V2_MIN_CROSSING_RATIO = 0.8
V2_MIN_CROSSING_MINUTES = 3
_RISK_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3}


def _finite(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _round_opt(value, digits: int = 2):
    number = _finite(value)
    if number is None:
        return None
    return round(number, digits)


def _window_dict(win):
    if isinstance(win, dict) and win.get("start") and win.get("end"):
        return {"start": str(win["start"]), "end": str(win["end"])}
    if isinstance(win, (list, tuple)) and len(win) == 2 and win[0] and win[1]:
        return {"start": str(win[0]), "end": str(win[1])}
    return None


def _sample_indices(count: int, limit: int) -> list[int]:
    if count <= 0:
        return []
    limit = max(1, int(limit))
    if count <= limit:
        return list(range(count))
    if limit == 1:
        return [0]
    return sorted({int(round(i * (count - 1) / (limit - 1))) for i in range(limit)})


def _downsample(points: list[dict], max_points: int) -> list[dict]:
    return [points[i] for i in _sample_indices(len(points), max_points)]


def _spectrum_kind(spectrum: dict, alert_metric: str = "") -> str:
    metric = str(spectrum.get("metric") or "").lower()
    if metric in {"power", "occupancy"}:
        return metric
    sid = str(spectrum.get("id") or "")
    if alert_metric in {"power", "occupancy"}:
        return alert_metric
    return "occupancy" if sid.endswith("-occupancy") else "power"


def _alert_kind(alert: dict) -> str:
    sid = str(alert.get("spectrumId") or "")
    aid = str(alert.get("id") or "")
    if sid.endswith("-occupancy") or "occupancy" in sid or "-cong" in aid:
        return "occupancy"
    if sid.endswith("-power") or "weak" in aid:
        return "power"
    return "unknown"


def _threshold_for_metric(metric: str):
    if metric == "power":
        return {"metric": "power", "value": V2_WEAK_POWER_DBM, "unit": "dBm",
                "operator": "lt", "label": "弱覆盖阈值"}
    if metric == "occupancy":
        return {"metric": "occupancy", "value": V2_CONGESTION_OCC_PCT, "unit": "%",
                "operator": "gt", "label": "拥塞阈值"}
    return None


def _normalize_alert(alert: dict) -> dict:
    metric = _alert_kind(alert)
    threshold = _threshold_for_metric(metric)
    type_label = {"power": "弱覆盖风险", "occupancy": "拥塞风险"}.get(metric, "越阈风险")
    return {
        "id": str(alert.get("id") or ""),
        "target": str(alert.get("target") or ""),
        "type": {"power": "weak_coverage", "occupancy": "congestion"}.get(metric, "unknown"),
        "type_label": type_label,
        "title": str(alert.get("title") or ""),
        "summary": str(alert.get("summary") or ""),
        "severity": str(alert.get("severity") or "unknown"),
        "start": alert.get("start"),
        "end": alert.get("end"),
        "risk_state": str(alert.get("riskState") or alert.get("risk_state") or "predicted"),
        "spectrum_id": alert.get("spectrumId") or alert.get("spectrum_id"),
        "band_ids": list(alert.get("bandIds") or alert.get("band_ids") or []),
        "threshold": threshold,
        "observed_at": alert.get("observedAt") or alert.get("observed_at"),
        "observed_consecutive_minutes": alert.get("observedConsecutiveMinutes",
                                                     alert.get("observed_consecutive_minutes")),
        "required_consecutive_minutes": alert.get("requiredConsecutiveMinutes",
                                                   alert.get("required_consecutive_minutes")),
        "segment": alert.get("segment"),
        "segment_count": alert.get("segmentCount", alert.get("segment_count")),
    }


def _spectrum_points(spectrum: dict, metric: str, band_count: int, max_points: int) -> dict:
    threshold = _threshold_for_metric(metric)
    threshold_value = threshold["value"] if threshold else None
    operator = threshold["operator"] if threshold else "lt"

    def aggregate(frames) -> list[dict]:
        points = []
        for frame in frames or []:
            if not isinstance(frame, dict):
                continue
            values = [v for v in (_finite(x) for x in (frame.get("values") or [])) if v is not None]
            mean = round(sum(values) / len(values), 2) if values else None
            breach_ratio = None
            if threshold_value is not None and band_count > 0:
                hits = sum(1 for v in values
                           if (v < threshold_value if operator == "lt" else v > threshold_value))
                breach_ratio = round(hits / band_count, 4)
            points.append({
                "time": str(frame.get("start") or frame.get("time") or ""),
                "value": mean,
                "breach_ratio": breach_ratio,
            })
        return points

    # 统计量基于完整帧序列计算；max_points 只限制返回给图表展示的点数。
    history_all = aggregate(spectrum.get("history"))
    predicted_all = aggregate(spectrum.get("predicted"))
    hist_values = [p["value"] for p in history_all if p["value"] is not None]
    pred_values = [p["value"] for p in predicted_all if p["value"] is not None]
    pred_ratios = [p["breach_ratio"] for p in predicted_all if p["breach_ratio"] is not None]
    history = _downsample(history_all, max_points)
    predicted = _downsample(predicted_all, max_points)
    return {
        "history": history,
        "predicted": predicted,
        "history_mean": _round_opt(sum(hist_values) / len(hist_values)) if hist_values else None,
        "predicted_mean": _round_opt(sum(pred_values) / len(pred_values)) if pred_values else None,
        "predicted_min": min(pred_values) if pred_values else None,
        "predicted_max": max(pred_values) if pred_values else None,
        "predicted_peak_breach_ratio": max(pred_ratios) if pred_ratios else None,
        "history_frames": len(spectrum.get("history") or []),
        "predicted_frames": len(spectrum.get("predicted") or []),
    }


def _impact_points(impact: dict, max_points: int) -> dict:
    history = []
    for point in impact.get("history") or []:
        if not isinstance(point, dict):
            continue
        history.append({"time": str(point.get("time") or ""),
                        "value": _round_opt(point.get("value"))})
    predicted = []
    for point in impact.get("predicted") or []:
        if not isinstance(point, dict):
            continue
        predicted.append({
            "time": str(point.get("time") or ""),
            "value": _round_opt(point.get("value")),
            "lower": _round_opt(point.get("lower")),
            "upper": _round_opt(point.get("upper")),
        })
    history_all = history
    predicted_all = predicted
    hist_values = [p["value"] for p in history_all if p["value"] is not None]
    pred_values = [p["value"] for p in predicted_all if p["value"] is not None]
    history = _downsample(history_all, max_points)
    predicted = _downsample(predicted_all, max_points)
    return {
        "history": history,
        "predicted": predicted,
        "history_mean": _round_opt(sum(hist_values) / len(hist_values)) if hist_values else None,
        "predicted_mean": _round_opt(sum(pred_values) / len(pred_values)) if pred_values else None,
        "predicted_min": min(pred_values) if pred_values else None,
        "predicted_max": max(pred_values) if pred_values else None,
        "history_points": len(impact.get("history") or []),
        "predicted_points": len(impact.get("predicted") or []),
    }


def _extract_plans_payload(plans_payload) -> dict:
    if isinstance(plans_payload, list):
        return {"plans": plans_payload}
    if isinstance(plans_payload, dict):
        if isinstance(plans_payload.get("data"), dict):
            return plans_payload["data"]
        return plans_payload
    return {}


def build_forecast_summary(preview: dict, *, plans_payload=None,
                           target_window: dict | None = None,
                           max_points: int = 60) -> dict:
    """把一轮预测预览整理为 V2 可直接消费的结构化预测证据。"""
    data = preview if isinstance(preview, dict) else {}
    plans_doc = _extract_plans_payload(plans_payload)
    forecast_id = str(data.get("forecast_id") or data.get("id") or "")
    scenario = str(data.get("scenario") or "")
    base_time = data.get("base_time") or data.get("baseTime")
    history_window = _window_dict(data.get("history_window") or data.get("history"))
    forecast_window = _window_dict(data.get("forecast_window") or data.get("forecast"))
    target = _window_dict(target_window or data.get("target_window") or data.get("targetWindow"))
    horizon_minutes = data.get("horizon_minutes", data.get("horizonMinutes"))
    if horizon_minutes is None and forecast_window:
        try:
            horizon_minutes = int((
                datetime.strptime(forecast_window["end"], "%Y-%m-%d %H:%M:%S")
                - datetime.strptime(forecast_window["start"], "%Y-%m-%d %H:%M:%S")
            ).total_seconds() // 60)
        except (TypeError, ValueError):
            horizon_minutes = None

    spectra = [s for s in (data.get("spectra") or []) if isinstance(s, dict)]
    impacts = [i for i in (data.get("impacts") or []) if isinstance(i, dict)]
    raw_alerts = [a for a in (data.get("alerts") or []) if isinstance(a, dict)]
    alerts = [_normalize_alert(a) for a in raw_alerts]
    provided_status = str(data.get("status") or "").lower()
    provided_data_status = str(data.get("data_status") or "").lower()
    insufficient = (provided_status in {"insufficient_data", "unavailable"}
                    or provided_data_status in {"insufficient_data", "no_data"})
    if not insufficient and not spectra and not impacts and not data.get("series"):
        insufficient = True
    status = "insufficient_data" if insufficient else "ready"
    message = str(data.get("message") or data.get("reply") or "").strip()
    if insufficient and not message:
        message = "历史窗口内没有足够的频谱/网络采样，暂无法给出可靠预测。"

    severity = "none"
    for alert in alerts:
        sev = alert.get("severity") if alert.get("severity") in _RISK_ORDER else "medium"
        if _RISK_ORDER.get(sev, 0) > _RISK_ORDER.get(severity, 0):
            severity = sev
    if insufficient:
        risk_level = "unknown"
    elif alerts:
        risk_level = severity
    else:
        risk_level = "none"

    if insufficient:
        risk_summary = message
    elif alerts:
        names = "、".join(
            f"{a.get('target') or '对象未明确'} {a.get('type_label') or '越阈风险'}"
            for a in alerts[:3])
        if len(alerts) > 3:
            names += f" 等 {len(alerts)} 项"
        level_cn = {"high": "高风险", "medium": "中风险", "low": "低风险"}.get(risk_level, "风险")
        risk_summary = f"预测窗口内检出 {len(alerts)} 条越阈风险，最高为{level_cn}：{names}。"
    else:
        risk_summary = "预测窗口内未命中越阈风险；按当前趋势外推，不代表未来一定正常。"
    risk = {
        "level": risk_level,
        "alert_count": len(alerts),
        "alerts": alerts,
        "summary": risk_summary,
        "criteria": {
            "weak_power_dbm": V2_WEAK_POWER_DBM,
            "congestion_occupancy_pct": V2_CONGESTION_OCC_PCT,
            "min_crossing_ratio": V2_MIN_CROSSING_RATIO,
            "min_crossing_minutes": V2_MIN_CROSSING_MINUTES,
        },
    }

    metrics: list[dict] = []
    series: list[dict] = []
    all_alerts_by_spectrum: dict[str, list[str]] = {}
    for a in alerts:
        sid = str(a.get("spectrum_id") or "")
        if sid:
            all_alerts_by_spectrum.setdefault(sid, []).append(str(a.get("id") or ""))

    max_band_count = 0
    for spectrum in spectra:
        metric = _spectrum_kind(spectrum)
        ap = str(spectrum.get("observationId") or spectrum.get("observation_id")
                 or spectrum.get("observationLabel") or "")
        sid = str(spectrum.get("id") or f"{ap}-{metric}")
        bands = spectrum.get("bands") or []
        band_count = len(bands)
        max_band_count = max(max_band_count, band_count)
        threshold = _threshold_for_metric(metric)
        points = _spectrum_points(spectrum, metric, band_count, max_points)
        label = "频谱功率" if metric == "power" else "频谱占用率"
        unit = str(spectrum.get("unit") or ("dBm" if metric == "power" else "%"))
        related = sorted(set(all_alerts_by_spectrum.get(sid, [])))
        if not related:
            related = sorted({str(a.get("id") or "") for a in alerts
                              if str(a.get("target") or "") == ap and _alert_kind(a) == metric
                              and a.get("id")})
        series.append({
            "id": f"forecast-series-{sid}",
            "kind": "forecast_coverage",
            "object_type": "ap" if ap else "network",
            "object_id": ap or scenario or "network",
            "metric": label,
            "unit": unit,
            "source": f"spectrum:{metric}",
            "threshold": threshold,
            "criterion": {"min_ratio": V2_MIN_CROSSING_RATIO,
                          "min_minutes": V2_MIN_CROSSING_MINUTES},
            "band_count": band_count,
            "related_alert_ids": related,
            "priority": 0 if related else 2,
            "history": points["history"],
            "predicted": points["predicted"],
            "forecast_window": forecast_window,
        })
        metrics.append({
            "key": f"spectrum_{metric}",
            "source": "spectrum",
            "object_type": "ap" if ap else "network",
            "object_id": ap or scenario or "network",
            "label": label,
            "unit": unit,
            "threshold": threshold,
            "history_mean": points["history_mean"],
            "predicted_mean": points["predicted_mean"],
            "predicted_min": points["predicted_min"],
            "predicted_max": points["predicted_max"],
            "predicted_peak_breach_ratio": points["predicted_peak_breach_ratio"],
            "history_frames": points["history_frames"],
            "predicted_frames": points["predicted_frames"],
            "band_count": band_count,
        })

    for impact in impacts:
        key = str(impact.get("id") or "")
        label = str(impact.get("label") or key or "指标")
        unit = str(impact.get("unit") or "")
        target_label = str(impact.get("targetLabel") or impact.get("target_label") or "全网")
        points = _impact_points(impact, max_points)
        object_type = "network" if target_label in {"全网", "network", ""} else "ap"
        object_id = (scenario or "network") if object_type == "network" else target_label
        has_interval = any(p.get("lower") is not None or p.get("upper") is not None
                           for p in points["predicted"])
        series.append({
            "id": f"forecast-series-{key or label}",
            "kind": "forecast_trend",
            "object_type": object_type,
            "object_id": object_id,
            "target_label": target_label,
            "metric": label,
            "unit": unit,
            "source": "impact",
            "threshold": None,
            "has_interval": has_interval,
            "related_alert_ids": [],
            "priority": 1,
            "history": points["history"],
            "predicted": points["predicted"],
            "forecast_window": forecast_window,
        })
        metrics.append({
            "key": key,
            "source": "impact",
            "object_type": object_type,
            "object_id": object_id,
            "target_label": target_label,
            "label": label,
            "unit": unit,
            "history_mean": points["history_mean"],
            "predicted_mean": points["predicted_mean"],
            "predicted_min": points["predicted_min"],
            "predicted_max": points["predicted_max"],
            "has_interval": has_interval,
            "history_points": points["history_points"],
            "predicted_points": points["predicted_points"],
        })

    series.sort(key=lambda item: (item.get("priority", 9), item.get("id") or ""))
    impact_has_interval = any(bool(m.get("has_interval")) for m in metrics
                              if m.get("source") == "impact")

    uncertainty = {
        "probability_available": False,
        "risk_is_probability": False,
        "spectrum_interval_available": False,
        "impact_interval_available": impact_has_interval,
        "impact_interval_level": "approx_1.96_sigma_empirical" if impact_has_interval else None,
        "confidence_note": (
            "预警等级由历史趋势外推和越阈判据得到，不代表风险发生概率；"
            "频谱未来帧没有统计置信区间；SINR/吞吐量区间为历史拟合残差经验区间，非校准置信度。"
        ),
    }

    plans = plans_doc.get("plans") if isinstance(plans_doc.get("plans"), list) else []
    plan_absent_reason = str(plans_doc.get("plan_absent_reason") or plans_doc.get("message") or "").strip()
    if not plans:
        if insufficient:
            plan_absent_reason = "预测数据不足，未生成处置方案。"
        elif not alerts:
            plan_absent_reason = "预测窗口未命中越阈风险，按规则不生成处置方案。"
        elif not plan_absent_reason:
            plan_absent_reason = "本轮预测尚未返回可用处置方案。"

    history_frames = max((m.get("history_frames") or 0 for m in metrics), default=0)
    predicted_frames = max((m.get("predicted_frames") or 0 for m in metrics), default=0)
    data_quality = {
        "data_status": "insufficient_data" if insufficient else "ok",
        "reason": message if insufficient else "",
        "effective_window": history_window,
        "history_window": history_window,
        "forecast_window": forecast_window,
        "sample_count": data.get("sample_count"),
        "history_frame_count": history_frames,
        "predicted_frame_count": predicted_frames,
        "spectrum_series_count": len(spectra),
        "impact_series_count": len(impacts),
        "band_count": max_band_count,
    }

    limitations: list[str] = []
    if insufficient:
        limitations.append(message)
        limitations.append("预测数据不足，不能据此判断未来一定没有风险。")
    else:
        limitations.append("预测结果基于基准时刻前的历史频谱与网络指标外推，不是未来实测。")
        limitations.append("频谱风险按阻尼趋势外推与连续越阈判据给出，预警等级不代表发生概率。")
        if spectra:
            limitations.append("频谱未来帧未提供统计置信区间，不能据此给出风险发生概率。")
        if impact_has_interval:
            limitations.append("SINR/吞吐量预测区间为历史拟合残差经验区间，不是校准后的置信度。")
        if not alerts:
            limitations.append("预测窗口未命中越阈风险不代表未来一定正常。")
        if plans:
            basis_window = plans_doc.get("basisWindow") or plans_doc.get("basis_window")
            if isinstance(basis_window, dict) and basis_window.get("start") and basis_window.get("end"):
                limitations.append(
                    f"方案效应基于基准前实测窗口 {basis_window['start']} ~ {basis_window['end']} 等效测算，"
                    "不是未来时段实测结果。")
            else:
                limitations.append("方案效应基于基准前实测窗口等效测算，不是未来时段实测结果。")
        if plans_doc.get("disclaimer"):
            limitations.append(str(plans_doc["disclaimer"]))

    return {
        "forecast_id": forecast_id,
        "scenario": scenario,
        "status": status,
        "data_status": "insufficient_data" if insufficient else "ok",
        "message": message,
        "base_time": base_time,
        "horizon_minutes": horizon_minutes,
        "history_window": history_window,
        "forecast_window": forecast_window,
        "target_window": target,
        "effective_window": history_window,
        "method": str(data.get("method") or "阻尼趋势外推"),
        "method_note": "频谱/影响指标采用历史趋势外推；越阈判据与 V1 预测预警一致。",
        "risk": risk,
        "uncertainty": uncertainty,
        "metrics": metrics,
        "series": series,
        "plans": plans,
        "plan_absent_reason": plan_absent_reason,
        "plan_basis": plans_doc.get("basis") if isinstance(plans_doc.get("basis"), dict) else None,
        "plan_disclaimer": plans_doc.get("disclaimer"),
        "data_quality": data_quality,
        "limitations": limitations,
    }
