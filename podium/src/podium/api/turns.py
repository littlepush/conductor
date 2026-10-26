"""turn 接口（设计文档 §8.3，嵌套于 session → turn 层级，评审决策 8-9）。

- POST /api/sessions/{sid}/turns：追加 turn（缺省回退且缺省值固定不刷新，D6）；
- GET /api/sessions/{sid}/turns：会话的 turn 列表（子资源读取，分页倒序）；
- GET /api/sessions/{sid}/turns/{tid}：turn 详情（归属校验，不符 → 404）；
- POST /api/sessions/{sid}/turns/{tid}/cancel：取消（命令优先 / SIGTERM 兜底）；
- GET /api/sessions/{sid}/turns/{tid}/transitions：转移评估记录（W8，审计
  只读，分页）；
- messages / tool_calls / events 历史查询在 api/history.py（S3 起数据源 =
  聚合器落库的归一化消息与工具调用快照）。
"""

from __future__ import annotations

import json
import logging

from aiohttp import web

from podium.api import history
from podium.api.errors import bad_request, error_response, not_found, parse_json_body, parse_paging
from podium.api.serializers import (
    extract_turn_params,
    resolve_step_providers,
    resolve_workdir,
    turn_to_api,
)
from podium.appkeys import KEY_STORE, KEY_TURN_MANAGER
from podium.conductor.human_request import (
    WAIT_KIND_AGENT_QUESTION,
    WAIT_KIND_DECLARED,
    choice_allowed,
)
from podium.ids import now_ts
from podium.serializers import (
    artifact_to_api,
    job_to_api,
    job_transition_to_api,
    waiting_request_to_api,
)
from podium.turn_manager import (
    InvalidPromptBlock,
    OrchestrationPublishError,
    ProviderMissing,
    PublishEnqueued,
    SessionNotFound,
    StagingFileMissing,
)
from podium.uploads import UploadNameConflict

logger = logging.getLogger("podium.api.turns")


async def _owned_turn(store, session_id: str, turn_id: str) -> dict | None:
    """归属校验：turn 存在且属于该会话（路径即归属断言，不符 → None → 404）。"""
    row = await store.get_turn(turn_id)
    if row is None or row["session_id"] != session_id:
        return None
    return row


async def append_turn(request: web.Request) -> web.Response:
    """POST /api/sessions/{sid}/turns：追加 turn（404 / 缺省回退；忙时入队）。"""
    session_id = request.match_info["session_id"]
    body = await parse_json_body(request)
    if body is None:
        return bad_request("请求体不是合法 JSON 对象")
    params, err = extract_turn_params(body, require_all=False)
    if err is not None:
        return err

    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    # 查无会话 → 404（优先于缺省解析；最终一致性仍由 publish 锁内校验兜底，D13）
    session = await store.get_session(session_id)
    if session is None:
        return not_found(f"session 不存在：{session_id}")
    # 缺省回退：provider / workdir 缺省取会话缺省值（显式传入仅覆盖本 turn，
    # 缺省值固定不刷新——D6，会话行创建后不再改写）
    provider = params["provider"] or session.get("default_provider")
    try:
        # publish 锁内校验会话存在（SessionNotFound）——与 DELETE 互斥（D13）
        if params["conductor_template"]:
            # 编排发布（§4.5）：模板读取 + 步骤 provider 解析检查（先于
            # workdir 校验，保证「缺少 provider 的步骤名」指名 400 优先）
            template_row = await store.get_template(params["conductor_template"])
            if template_row is None:
                return not_found(f"模板不存在：{params['conductor_template']}")
            template_body = json.loads(template_row["body_json"])
            missing = resolve_step_providers(template_body, provider)
            if missing:
                return bad_request(f"以下步骤缺少 provider（会话也无缺省值）：{', '.join(missing)}")
        workdir, err = resolve_workdir(params["workdir"], session.get("default_workdir"))
        if err is not None:
            return err
        # 统一发布入口（设计 §4.3）：空闲直接执行；忙（或队列非空）→ 入队。
        # provider / workdir 的缺省回退与编排步骤 provider 检查保持在本层
        # 预先完成（权威路径）；publish_or_enqueue 内的解析仅是防御性兜底。
        result = await turn_manager.publish_or_enqueue(
            session_id=session_id,
            provider=provider,
            workdir=workdir,
            prompt_blocks=params["blocks"],
            agent=params["agent"],
            thought_level=params["thought_level"],
            template_row=template_row if params["conductor_template"] else None,
            default_provider=provider,
        )
    except (
        InvalidPromptBlock,
        OrchestrationPublishError,
        ProviderMissing,
        StagingFileMissing,
    ) as exc:
        return bad_request(str(exc))
    except UploadNameConflict as exc:
        # 会话目录内重名去重连续失败（目录异常，非请求本身的问题）
        return error_response(500, "internal", str(exc))
    except SessionNotFound:
        return not_found(f"session 不存在：{session_id}")
    # 双形态响应（§4.9）：直接执行 → pending 形态（既有客户端兼容）；入队 → queued 形态
    if isinstance(result, PublishEnqueued):
        return web.json_response({"status": "queued", "queue_id": result.queue_id}, status=202)
    return web.json_response({"turn_id": result.ctx.turn_id, "status": "pending"}, status=202)


async def list_turns(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns：会话的 turn 列表（分页，创建时间倒序）。

    过滤语义（§4.5）：?provider= 只匹配单一 turn（编排 turn 的 provider 为
    NULL，不参与该过滤）；?mode=single|orchestrated 按模式过滤。
    """
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    if not await store.session_exists(session_id):
        return not_found(f"session 不存在：{session_id}")
    limit, offset = parse_paging(request)
    provider = request.query.get("provider") or None
    mode = request.query.get("mode") or None
    if mode is not None and mode not in ("single", "orchestrated"):
        return bad_request("mode 只允许 single / orchestrated")
    rows, total = await store.list_turns(session_id, limit, offset, provider=provider, mode=mode)
    return web.json_response({"items": [turn_to_api(row) for row in rows], "total": total})


async def get_turn(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}：turn 详情（归属校验）。

    C3 扩展（§4.5）：附 jobs（全部 job 行）与 deliverables（模板声明的交付
    key 清单；单一 turn 为空列表）。
    等待期间（§4.4）：turn 保持 running，另给 wait_kind 与 waiting_request
    ——客户端据此判断「需要人工介入」（判据看 job 的等待类型，不是 turn
    状态）。
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    row = await _owned_turn(store, session_id, turn_id)
    if row is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    detail = turn_to_api(row)
    detail["jobs"] = [job_to_api(job) for job in await store.list_jobs_by_turn(turn_id)]
    deliverables: list[str] = []
    if row.get("template_json"):
        body = json.loads(row["template_json"])
        deliverables = list(body.get("deliverables") or [])
    detail["deliverables"] = deliverables
    waiting = await store.get_waiting_human_job(turn_id)
    detail["wait_kind"] = (waiting.get("wait_kind") or WAIT_KIND_DECLARED) if waiting else None
    detail["waiting_request"] = (
        waiting_request_to_api(waiting.get("waiting_request_json")) if waiting else None
    )
    return web.json_response(detail)


async def cancel_turn(request: web.Request) -> web.Response:
    """POST /api/sessions/{sid}/turns/{tid}/cancel：取消在途 turn（§6.5）。

    命令优先（活动连接），无连接 SIGTERM 兜底；终态 → 409 turn_not_cancellable。
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    row = await _owned_turn(store, session_id, turn_id)
    if row is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    ctx = turn_manager.active_turn_by_id(turn_id)
    if ctx is None:
        return error_response(
            409,
            "turn_not_cancellable",
            f"turn 已是终态（{row['status']}），不可取消",
        )
    via = await turn_manager.cancel(ctx)
    return web.json_response({"turn_id": turn_id, "cancel_via": via}, status=202)


async def list_jobs(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}/jobs：turn 的 job 列表（seq 升序）。"""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await _owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    jobs = await store.list_jobs_by_turn(turn_id)
    return web.json_response({"items": [job_to_api(job) for job in jobs], "total": len(jobs)})


async def get_job(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}：job 详情（归属校验）。

    ?include=prompt_history 才附加 prompt_history（纠正提示历史，默认不含，
    与 tool_calls 的 ?include=raw 同先例）。
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    job_id = request.match_info["job_id"]
    store = request.app[KEY_STORE]
    if await _owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    job = await store.get_job(job_id)
    if job is None or job["turn_id"] != turn_id:
        return not_found(f"job 不存在：{job_id}")
    include_prompt_history = request.query.get("include") == "prompt_history"
    return web.json_response(job_to_api(job, include_prompt_history=include_prompt_history))


async def list_artifacts(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}/artifacts：turn 的产物列表（按名排序）。"""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await _owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    rows = await store.list_artifacts(turn_id)
    return web.json_response({"items": [artifact_to_api(row) for row in rows], "total": len(rows)})


async def get_artifact(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}/artifacts/{name}：单个产物（无则 404）。"""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    name = request.match_info["name"]
    store = request.app[KEY_STORE]
    if await _owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    row = await store.get_artifact(turn_id, name)
    if row is None:
        return not_found(f"产物不存在：{name}")
    return web.json_response(artifact_to_api(row))


async def list_transitions(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}/transitions：转移评估记录（W8 / G8）。

    数据来自 job_transitions 审计表（编排引擎每次转移评估写一行，含未命
    中规则的逐条明细）；按 id 升序（= 评估顺序）分页返回，detail_json 解
    析为对象。分流 / 并行场景下前端据此显示每条规则的命中与去向。
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await _owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    limit, offset = parse_paging(request)
    rows, total = await store.list_job_transitions_page(turn_id, limit, offset)
    return web.json_response(
        {"items": [job_transition_to_api(row) for row in rows], "total": total}
    )


async def submit_human_input(request: web.Request) -> web.Response:
    """POST /api/sessions/{sid}/turns/{tid}/human-input：人工应答（C5 §4.10 / 维度一）。

    端点按等待类型（jobs.wait_kind）分成两条处理路径：

    - `declared`（模板声明的人工步骤等待）：走现状路径——契约校验 + text
      物化为 origin=human 消息 + job 写 completed + 唤醒等待器；
    - `agent_question`（agent 请求暂停）：走透传路径——choice 必须属于该
      请求的选项（校验 400）+ job 回写 running + 下发 action=answer 的
      决定命令；不物化消息、不做契约校验、不参与转移判定。

    两条路径各自有一个必填字段（declared 要 text、agent_question 要
    choice），这里先做通用校验：两个都没有 → 400。
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    row = await _owned_turn(store, session_id, turn_id)
    if row is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    body = await parse_json_body(request)
    if body is None:
        return bad_request("请求体必须是 JSON 对象")
    choice = body.get("choice")
    text = body.get("text")
    if not _has_content(choice) and not _has_content(text):
        return bad_request("缺少应答内容：模板声明的人工确认要给 text，agent 提问的应答要给 choice")
    verdict = body.get("verdict")
    if verdict is not None and (not isinstance(verdict, str) or not verdict.strip()):
        return bad_request("verdict 必须是非空字符串")

    job = await store.get_waiting_human_job(turn_id)
    if job is None:
        return error_response(409, "not_waiting", "该 turn 没有等待中的人工确认节点")
    # 等待类型（wait_kind）：老数据没有这个字段（NULL）时按 declared 处理
    wait_kind = job.get("wait_kind") or WAIT_KIND_DECLARED
    if wait_kind == WAIT_KIND_AGENT_QUESTION:
        return await _submit_agent_answer(request, store, turn_manager, job, body)
    return await _submit_declared_human_input(request, store, turn_manager, row, job, body)


def _has_content(value: object) -> bool:
    """应答内容是否为非空字符串。"""
    return isinstance(value, str) and bool(value.strip())


async def _submit_declared_human_input(
    request: web.Request, store, turn_manager, row: dict, job: dict, body: dict
) -> web.Response:
    """declared 等待的提交（模板声明的人工步骤）：现状路径。

    - text 必填非空；声明 marker 契约的步骤 verdict 必填且 ∈ 枚举（否则
      400），未声明契约的步骤不允许提交 verdict；
    - 提交成功：text 全文物化为归因于 human job 的消息（role=user /
      origin=human），job completed（契约值 = verdict，无文本提取）；
    - 无等待中的人工确认 → 409（重复 / 迟到提交）。
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    text = body.get("text")
    verdict = body.get("verdict")
    if not isinstance(text, str) or not text.strip():
        return bad_request("text 必填且不能是空白")
    verdict = verdict.strip() if isinstance(verdict, str) else None

    # 契约校验（§4.10.2）：verdict 直接取提交参数，无文本提取
    template_body = json.loads(row["template_json"]) if row.get("template_json") else {}
    step = (template_body.get("steps") or {}).get(job["step_id"]) or {}
    contract = step.get("output")
    output_json = None
    if contract is not None:
        if contract.get("type") != "marker":
            return bad_request("human 步骤只允许 marker 输出契约")
        if verdict is None:
            return bad_request("该步骤声明了输出契约，verdict 必填")
        enums = [part.strip() for part in str(contract.get("pattern", "")).split("|")]
        if verdict not in enums:
            return bad_request(f"verdict 必须是以下取值之一：{enums}")
        output_json = json.dumps({str(contract.get("name")): verdict}, ensure_ascii=False)
    elif verdict is not None:
        return bad_request("该步骤未声明输出契约，不允许提交 verdict")

    now = now_ts()
    if not await store.complete_human_job(job["job_id"], output_json=output_json, finished_at=now):
        return error_response(409, "not_waiting", "该人工确认已提交")
    # 人工输入物化（§4.10.3）：text 全文写入归因于 human job 的消息记录，
    # 下游「上一步骤输出」/ final_response / artifact 统一从该记录取值
    await store.insert_message(
        turn_id=turn_id,
        session_id=session_id,
        message_id=f"hu_{job['job_id']}",
        role="user",
        origin="human",
        content_blocks=[{"type": "text", "text": text}],
        content_text=text,
        started_at=now,
        ended_at=now,
        job_id=job["job_id"],
    )
    payload = {"text": text, "verdict": verdict}
    # T3 多在途：按 job 精确唤醒（并行双人工步骤同时等待时，各次提交
    # 唤醒各自对应的那一个，不靠「turn 内唯一等待器」的歧义推断）
    if not turn_manager.resolve_human_input(turn_id, payload, job_id=job["job_id"]):
        # 无在途等待器（进程重启）：从已提交 job 接续流程
        await turn_manager.resume_orchestrated_turn(turn_id, job["job_id"])
    return web.json_response({"job_id": job["job_id"], "status": "completed"}, status=202)


async def _submit_agent_answer(
    request: web.Request, store, turn_manager, job: dict, body: dict
) -> web.Response:
    """agent_question 等待的提交（agent 请求暂停）：透传路径。

    - choice 必填，且必须属于该请求的选项（否则 400）；text 是可选补充；
    - 提交成功：job 回写 running（等待解除）+ 下发 action=answer 的决定
      命令，把答案送回正在等待的 agent；
    - 不物化消息、不做契约校验、不参与转移判定——答案只给这个 agent；
    - job 已不在等待（重复提交 / 已被取消）→ 409。
    """
    turn_id = request.match_info["turn_id"]
    choice = body.get("choice")
    text = body.get("text")
    if not isinstance(choice, str) or not choice.strip():
        return bad_request("choice 必填且不能是空白")
    choice = choice.strip()
    if text is not None and not isinstance(text, str):
        return bad_request("text 必须是字符串或 null")
    request_payload = _waiting_request_payload(job)
    options = request_payload.get("options") or []
    if not choice_allowed(choice, options):
        return bad_request(f"choice 必须是该请求的选项之一：{options}")
    request_id = str(request_payload.get("request_id") or "")

    # 在途上下文：决定命令要经它下发（没有它 = 这次等待已经失效）。
    # T3 多在途：按 turn + job 精确归属（并行分支各自持有上下文）
    ctx = turn_manager.job_context(turn_id, job["job_id"])
    if ctx is None or ctx.job_id != job["job_id"]:
        return error_response(409, "not_waiting", "该 turn 没有在途的执行上下文，这次等待已失效")
    # 落定：等待解除，job 回到运行中（状态守卫——并发提交只有一个生效）
    if not await store.resume_waiting_agent_job(job["job_id"]):
        return error_response(409, "not_waiting", "该人工请求已被处理")
    answer = {
        "request_id": request_id,
        "choice": choice,
        "text": text or "",
        "delivered": False,
    }
    ctx.human_answer = answer
    delivered = await turn_manager.deliver_human_answer(
        ctx, request_id=request_id, choice=choice, text=text or ""
    )
    if delivered:
        answer["delivered"] = True
        request = ctx.human_request
        if request and request.get("request_id") == request_id:
            request["delivered"] = True
    else:
        # WS 断开：答案暂存在上下文里，baton 重连后补发
        logger.warning("turn %s 的人工回答暂时送不出去（无活动连接），等重连后补发", turn_id)
    return web.json_response({"job_id": job["job_id"], "status": "running"}, status=202)


def _waiting_request_payload(job: dict) -> dict:
    """job 行里等待中的人工请求原文（库里是 JSON 文本）。"""
    raw = job.get("waiting_request_json")
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def register_routes(app: web.Application) -> None:
    """挂 turn 路由（/api/turns 路径不存在——一切经 session 层级导航）。"""
    app.router.add_post("/api/sessions/{session_id}/turns", append_turn)
    app.router.add_get("/api/sessions/{session_id}/turns", list_turns)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}", get_turn)
    app.router.add_post("/api/sessions/{session_id}/turns/{turn_id}/cancel", cancel_turn)
    app.router.add_post(
        "/api/sessions/{session_id}/turns/{turn_id}/human-input", submit_human_input
    )
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/jobs", list_jobs)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}", get_job)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/artifacts", list_artifacts)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/artifacts/{name}", get_artifact)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/transitions", list_transitions)
    app.router.add_get(
        "/api/sessions/{session_id}/turns/{turn_id}/messages", history.get_turn_messages
    )
    app.router.add_get(
        "/api/sessions/{session_id}/turns/{turn_id}/tool_calls",
        history.get_turn_tool_calls,
    )
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/events", history.get_turn_events)
    app.router.add_get("/api/sessions/{session_id}/messages", history.get_session_messages)
