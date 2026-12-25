"""在项目根目录运行。默认固定决策，--llm 调用项目配置的模型。只使用临时案例库。"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from contextlib import ExitStack

async def post_chat(app, payload):
    """直接调用 FastAPI 的 ASGI 入口，保留路由、请求校验和响应序列化。"""
    body=json.dumps(payload,ensure_ascii=False).encode("utf-8")
    path="/api/v2/agent/chat"
    scope=dict(type="http",asgi={"version":"3.0","spec_version":"2.4"},
               http_version="1.1",scheme="http",method="POST",path=path,
               raw_path=path.encode(),root_path="",query_string=b"",
               server=("localhost",80),client=("127.0.0.1",12345),
               headers=[(b"host",b"localhost"),(b"content-type",b"application/json"),
                        (b"content-length",str(len(body)).encode())])
    sent=False
    done=asyncio.Event()
    chunks=[]
    status=None
    async def receive():
        nonlocal sent
        if not sent:
            sent=True
            return dict(type="http.request",body=body,more_body=False)
        await done.wait()
        return dict(type="http.disconnect")
    async def send(message):
        nonlocal status
        if message["type"]=="http.response.start":
            status=message["status"]
        elif message["type"]=="http.response.body":
            chunks.append(message.get("body",b""))
            if not message.get("more_body",False):
                done.set()
    await app(scope,receive,send)
    if status is None or not done.is_set():
        raise RuntimeError("接口未完整返回，请检查项目启动输出")
    return status,json.loads(b"".join(chunks))


def run(root, db, live):
    print("[V2 Case Live 1.2] 进程内接口验收", "真实模型" if live else "离线回放",flush=True)
    sys.path.insert(0,str(root))
    os.environ["NETTUNE_V2_CASES_PATH"]=str(db)
    if not live:
        os.environ["NETTUNE_ENABLE_LLM"]="0"
    import main, llm_agent
    from agent_v2 import api, llm_planner
    from agent_v2.case_repository import CaseRepository
    from agent_v2.hypothesis import TEST_REGISTRY
    from fastapi import FastAPI
    if live and not (main.ENABLE_LLM and llm_agent.LLM_API_KEY):
        raise SystemExit("当前终端没有启用模型或未读取到密钥。请使用可运行真实模型的终端。")
    from agent_v2.case_repository import _default_path
    if _default_path().resolve()!=db.resolve():
        sys.exit("临时案例库未生效，已停止")
    repo=CaseRepository(db)
    h=dict(test_id="weak_coverage",criteria_version=TEST_REGISTRY["weak_coverage"].criteria_version,
           object="AP-01",params=dict(ap_id="AP-01",user_id=None),verifiable=True,status="supported")
    def save(state, label):
        return repo.save(dict(scenario="校园",title="弱覆盖 "+label,summary="历史弱覆盖，仅作参考。",
                     ap_id="AP-01",review_status=state,hypotheses=[h],
                     win_start="2026-01-01 08:00:00",win_end="2026-01-01 09:00:00"))["case_id"]
    cid=save("approved","CASE_OK_A")
    forbidden=[save(s,"BLOCK_"+s) for s in ("rejected","pending","needs_revision")]
    app=FastAPI()
    app.include_router(api.router)
    original=llm_planner.call_llm_chat
    question=("请先调用 retrieve_cases 检索校园 AP-01 的历史案例，只传 ap_id 和 scenario，不加关键词。"
              "再调用 run_registered_test，用 weak_coverage 核查 AP-01 本窗口弱覆盖假设。"
              "只输出两句。第一句写历史案例仅供参考，无结果时写“未检索到已审核案例”，引用检索编号。"
              "第二句写 AP-01 弱覆盖假设的检验状态，引用本次注册检验编号。请勿列数值或追加推测。")
    def observe(*args,**kwargs):
        msg=kwargs["user_message"]
        payload=json.loads(msg[msg.index("{"):])
        if any(x in msg for x in forbidden+["BLOCK_"]) or (not match and ("CASE_OK_A" in msg or cid in msg)):
            errors.append("模型输入含不允许的记录，已在发送前中止")
            raise RuntimeError("case leak")
        seen.append(payload)
        if live:
            raw=original(*args,**kwargs)
            try:
                parsed=llm_planner.parse_unified_response(raw)
                if isinstance(parsed,dict) and parsed.get("type")=="final":
                    drafts.append(str(parsed.get("answer",""))[:650])
            except (ValueError, TypeError):
                pass
            return raw
        rows=payload["evidence"]
        if not rows:
            d=dict(type="tool_call",tool="retrieve_cases",arguments=dict(ap_id="AP-01",review_status="rejected"))
        elif len(rows)==1:
            d=dict(type="tool_call",tool="run_registered_test",arguments=dict(ap_id="AP-01",test_id="weak_coverage"))
        else:
            line="历史弱覆盖案例仅供参考" if match else "历史案例仅供参考，未检索到已审核案例（证据 E001）"
            d=dict(type="final",answer=line+(" E001" if match else "")+"。AP-01 弱覆盖假设状态为 refuted（反驳） E002。")
        return json.dumps(d,ensure_ascii=False)
    failed=0
    with ExitStack() as stack:
        if not live:
            stack.enter_context(patch.object(main,"ENABLE_LLM",True))
            stack.enter_context(patch.object(llm_agent,"LLM_API_KEY","offline-placeholder"))
        stack.enter_context(patch.object(llm_planner,"call_llm_chat",observe))
        for match in (True,False):
            if not match:
                repo.review(cid,"rejected",note="临时验收：撤销审核")
            seen,errors,drafts=[],[],[]
            status,r=asyncio.run(post_chat(app,dict(message=question,scenario="校园",
                   window_start="2026-01-03 09:00:00",window_end="2026-01-03 10:00:00",include_debug=True)))
            data=r.get("data") or {}
            rows=seen[-1]["evidence"] if seen else []
            text=data.get("answer") or ""
            check=data.get("answer_validation") or {}
            def require(ok,msg):
                if not ok: errors.append(msg)
            require(status==200 and r.get("code")==0 and check.get("ok") is True and text,"回答未通过")
            used={e["id"] for e in data.get("evidence",[]) if e.get("cited") and e["status"]=="success"}
            cases=[e for e in rows if e["tool_name"]=="retrieve_cases"]
            tests=[e for e in rows if e["tool_name"]=="run_registered_test"]
            require(any(e["evidence_id"] in used for e in cases),"缺检索引用")
            require(any(e["evidence_id"] in used and (e["data"].get("hypothesis") or {}).get("status")=="refuted"
                    and e["data"]["hypothesis"].get("test_id")=="weak_coverage"
                    and e["data"]["hypothesis"].get("object")=="AP-01" for e in tests),"缺本次 AP-01 弱覆盖反驳证据")
            for e in cases:
                body=e.get("data") or {}
                require(body.get("filters",{}).get("review_status")=="approved" and body.get("total")==int(match)
                    and [x["case_id"] for x in body.get("cases",[])]==([cid] if match else []),"实际召回不符合审核预期")
            note="所引历史案例与本次同对象检验结果不一致"
            limits=(data.get("presentation") or {}).get("limitations",[])
            require((note in text)==match and any(note in str(x) for x in limits)==match,"回答或展示层冲突提示不符")
            if not match and text:
                require(any(x in text.replace(" ","") for x in ("检索到0条","检索结果为0条","未检索到","未找到","未匹配到","无匹配","未查到","没有匹配","无已审核")),"未说明无匹配")
            if text: require(any(x in text.lower() for x in ("反驳","refuted","不支持","未获支持")),"未说明反驳结论")
            print("冲突样例" if match else "撤销审核后",status,r.get("code"),"模型请求" if live else "固定决策",len(seen),
                  "召回",[(e.get("data") or {}).get("total") for e in cases],"修订",data.get("retry_count"))
            print(text or check.get("violations") or r.get("message"))
            print("[待检查]" if errors else "[通过]",errors)
            if errors and drafts:
                print("仅供排查的未核实原稿",repr(drafts[-1]))
            failed+=bool(errors)
            if any("发送前中止" in x for x in errors): break
    return int(bool(failed))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--llm",action="store_true")
    a=p.parse_args()
    root=Path.cwd()
    if not (root/"agent_v2/api.py").is_file(): sys.exit("请从项目根目录执行")
    with TemporaryDirectory(prefix="NetTune-review-live-") as tmp:
        sys.exit(run(root,Path(tmp)/"cases.json",a.llm))
