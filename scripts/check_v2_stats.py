"""在项目根目录执行，--llm 使用项目配置的模型。"""
from pathlib import Path
import argparse,sys,os,asyncio,json
from unittest.mock import patch
sys.path.insert(0,str(Path.cwd()))
from check_v2_case_live import post_chat

def run(live):
    print("真实模型" if live else "离线模拟，模型选择由测试桩代替")
    if not live:
        os.environ["NETTUNE_ENABLE_LLM"]="0"
    import main,llm_agent
    from fastapi import FastAPI
    from agent_v2 import api
    from contextlib import ExitStack
    app=FastAPI()
    app.include_router(api.router)
    def fixed(system_prompt,user_message,temperature):
        obj=json.loads(user_message)
        if "observation" in obj:
            return json.dumps(dict(reason="spread" if "分布" in obj["question"] else "consistent"))
        return '{"method":"median"}'
    with ExitStack() as stack:
        if not live:
            stack.enter_context(patch.object(main,"ENABLE_LLM",True))
            stack.enter_context(patch.object(llm_agent,"LLM_API_KEY","offline"))
            stack.enter_context(patch.object(llm_agent,"call_llm_chat",fixed))
        for q,debug in [("请为 AP-01 吞吐量选择合适的统计方法描述典型水平，避免极端值干扰，并复核一次。",True),
                        ("请根据分布特征为 AP-01 吞吐量选择统计口径，描述不易受极端值干扰的典型水平。",True),
                        ("AP-01 时延 P95 是多少？",False)]:
            status,r=asyncio.run(post_chat(app,dict(message=q,scenario="校园",include_debug=debug,
                window_start="2026-01-03 09:00:00",window_end="2026-01-03 10:00:00")))
            d=r.get("data") or {}
            trace=d.get("stat_review",{})
            print(q,status,r.get("code"),(trace.get("selection") if live else "模拟") if debug else "普通响应",trace.get("review",""),trace.get("suspicion",""))
            print(d.get("answer") or d.get("answer_validation") or r.get("message"))
            facts=(d.get("presentation") or {}).get("facts") or []
            ok=status==200 and r.get("code")==0 and facts and d["answer_validation"]["ok"]
            if debug:
                need="复核" in q or trace.get("suspicion")!="consistent"
                n=2 if need else 1
                ok=(ok and trace.get("selection")=="llm" and trace.get("suspicion")
                    and trace.get("review")==("confirmed" if need else "not_needed")
                    and len(d["evidence"])==n and all(e["cited"] for e in d["evidence"])
                    and trace.get("method") in ("median","p50")
                    and len(trace["observations"])==n and d["answer_validation"]["metrics"]["checked"]==n)
            else:
                ok=ok and "stat_review" not in d and "P95" in d["answer"]
            if not ok:
                raise SystemExit("[待检查] 未满足验收要求")
            print("[通过]",facts[0].get("label"),facts[0].get("value"))
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--llm",action="store_true")
    run(p.parse_args().llm)
