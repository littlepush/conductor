"""排队队列接口（设计文档 §4.9，嵌套于 session → queue 层级）。

- GET /api/sessions/{sid}/queue：队列查询（FIFO 队首在前，全量返回、
  无分页——本地单用户前提，队列长度受输入频率自然约束）；
- POST /api/sessions/{sid}/queue/{queue_id}/run：立刻执行（空闲直接发布；
  忙时抢占——取消当前 turn，选中项在其终态后优先出队）；
- DELETE /api/sessions/{sid}/queue/{queue_id}：撤销（204；已出队 / 查无
  → 404；历史中不留任何记录）。

修改排队任务不提供接口——约定前端模式为「撤销 → 回填输入框 → 编辑 →
重新发布」（GET 列表的 item 含完整 prompt 块，为用户原始输入）。
"""

from __future__ import annotations

from aiohttp import web

from podium.api.errors import not_found
from podium.appkeys import KEY_QUEUE_MANAGER, KEY_STORE
from podium.serializers import queued_task_to_api


async def list_queue(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/queue：队列查询（FIFO 顺序，全量、无分页）。

    item 含完整 prompt 块（前端回填输入框的数据源）与 preferred（该项是否
    被立刻执行选中——QueueManager 内存态在此合并）。
    """
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    queue_manager = request.app[KEY_QUEUE_MANAGER]
    if not await store.session_exists(session_id):
        return not_found(f"session 不存在：{session_id}")
    rows = await store.list_queued_tasks(session_id)
    preferred = queue_manager.preferred_next(session_id)
    items = []
    for row in rows:
        item = queued_task_to_api(row)
        item["preferred"] = row["queue_id"] == preferred
        items.append(item)
    return web.json_response({"items": items, "total": len(items)})


async def run_queued(request: web.Request) -> web.Response:
    """POST /api/sessions/{sid}/queue/{queue_id}/run：立刻执行（§4.5 抢占语义）。

    响应三形态（均 202）：
    - 空闲直接发布成功：{"queue_id", "turn_id", "status": "pending"}；
    - 忙时抢占：{"queue_id", "status": "preempting", "preempting_turn_id"}
      （排队行保留到真正出队，期间仍可撤销；连续 run 后点优先）；
    - 空闲发布失败（turn 已按 dequeue_failed 收尾）：{"queue_id", "turn_id",
      "status": "failed"}——如实告知失败，客户端按 turn 详情展示失败原因，
      不当作 pending 透传。
    排队行查无或不属于该会话 → 404 not_found。
    """
    session_id = request.match_info["session_id"]
    queue_id = request.match_info["queue_id"]
    queue_manager = request.app[KEY_QUEUE_MANAGER]
    result = await queue_manager.run_now(session_id, queue_id)
    if result["status"] == "not_found":
        return not_found(f"排队任务不存在或已出队：{queue_id}")
    body: dict = {"queue_id": result.get("queue_id", queue_id), "status": result["status"]}
    if "turn_id" in result:
        body["turn_id"] = result["turn_id"]
    if "preempting_turn_id" in result:
        body["preempting_turn_id"] = result["preempting_turn_id"]
    return web.json_response(body, status=202)


async def withdraw_queued(request: web.Request) -> web.Response:
    """DELETE /api/sessions/{sid}/queue/{queue_id}：撤销 → 204；已出队 / 查无 → 404。

    排队行从未产生 turn / 消息，撤销后历史中不留任何记录——支撑前端
    「撤销 → 回填 → 编辑 → 重发」的修改模式。
    """
    session_id = request.match_info["session_id"]
    queue_id = request.match_info["queue_id"]
    queue_manager = request.app[KEY_QUEUE_MANAGER]
    if not await queue_manager.withdraw(session_id, queue_id):
        return not_found(f"排队任务不存在或已出队：{queue_id}")
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """挂排队队列路由（/api/sessions/{sid}/queue 层级）。"""
    app.router.add_get("/api/sessions/{session_id}/queue", list_queue)
    app.router.add_post("/api/sessions/{session_id}/queue/{queue_id}/run", run_queued)
    app.router.add_delete("/api/sessions/{session_id}/queue/{queue_id}", withdraw_queued)
