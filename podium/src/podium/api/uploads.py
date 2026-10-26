"""附件上传接口（W11）：POST /api/uploads。

multipart/form-data，一次可传多个文件（字段名不限，只看带文件名的部分）→
201 ``{"items": [{"name", "size", "uri"}]}``。文件写入
``$PODIUM_HOME/uploads/staging/<upload_id>/``（暂存区，发布前归属未定）；
返回的 uri 即前端构造 resource_link 块的数据源，发布时经
``uploads.UploadStore.claim`` 归属到会话目录并把块里的 uri 重写为最终路
径（见 podium/uploads.py 与 api.md §15）。

- 单文件上限 50 MiB（超出 400 bad_request，消息指名文件；整个请求一起
  拒绝，已写入的暂存文件一并清理——响应不带 uri，留下就是孤儿）；
- 文件名只保留最后一段（去路径分隔符），重名追加短随机后缀；
- 鉴权同对外 API（access_control 中间件统一处理，本模块不特殊对待）。
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from urllib.parse import unquote

from aiohttp import web

from podium.api.errors import bad_request
from podium.appkeys import KEY_CONFIG
from podium.ids import new_upload_id
from podium.uploads import (
    MAX_UPLOAD_BYTES,
    UploadNameConflict,
    UploadStore,
    sanitize_filename,
    unique_name,
)

logger = logging.getLogger("podium.api.uploads")


class _BadFileName(Exception):
    """文件名去掉路径后为空（转 400 bad_request）。"""

    def __init__(self, raw: str) -> None:
        self.raw = raw


class _FileTooLarge(Exception):
    """单文件超出 50 MiB 上限（转 400 bad_request）。"""

    def __init__(self, name: str) -> None:
        self.name = name


async def create_upload(request: web.Request) -> web.Response:
    """POST /api/uploads：multipart 多文件上传 → 暂存区（201）。"""
    if request.content_type != "multipart/form-data":
        return bad_request("请求必须是 multipart/form-data（一次可传多个文件）")
    store = UploadStore(Path(request.app[KEY_CONFIG].home) / "uploads")
    upload_id = new_upload_id()
    target_dir = store.staging_dir / upload_id
    items: list[dict] = []
    taken: set[str] = set()
    try:
        reader = await request.multipart()
        async for part in reader:
            filename = getattr(part, "filename", None)
            if not filename:
                continue  # 普通表单字段（无文件名）直接跳过
            # 部分客户端（aiohttp 等）把文件名百分号编码后放进
            # Content-Disposition，这里先解码再清洗；原始文件名（浏览器 /
            # curl 直发）不含 %XX 序列时 unquote 原样返回
            name = sanitize_filename(unquote(filename))
            if not name:
                raise _BadFileName(filename)
            name = unique_name(name, taken)
            target_dir.mkdir(parents=True, exist_ok=True)
            path = target_dir / name
            size = await _save_part(part, path)
            taken.add(name)
            items.append({"name": name, "size": size, "uri": path.resolve().as_uri()})
    except _FileTooLarge as exc:
        shutil.rmtree(target_dir, ignore_errors=True)
        return bad_request(f"文件超过 {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB 上限：{exc.name}")
    except _BadFileName as exc:
        shutil.rmtree(target_dir, ignore_errors=True)
        return bad_request(f"文件名不合法（去掉路径后为空）：{exc.raw!r}")
    except UploadNameConflict as exc:
        # 暂存目录内重名去重连续失败（目录异常，非请求本身的问题）
        shutil.rmtree(target_dir, ignore_errors=True)
        logger.error("%s", exc)
        return web.json_response({"error": {"code": "internal", "message": str(exc)}}, status=500)
    except Exception as exc:
        # 解析期异常统一转 400：aiohttp 对畸形 boundary / 截断包体抛
        # ValueError，其他未预见的类型同理按客户端请求 malformed 处理；
        # 日志留痕（带异常类型），编程错误不会无声消失
        shutil.rmtree(target_dir, ignore_errors=True)
        logger.warning("multipart 解析失败（%s）：%s", type(exc).__name__, exc)
        return bad_request(f"multipart 解析失败：{exc}")
    if not items:
        return bad_request("未收到任何文件（multipart 里至少一个带文件名的字段）")
    return web.json_response({"items": items}, status=201)


async def _save_part(part: web.BodyPartReader, path: Path) -> int:
    """把分块流写入 path 并计数；超上限立即抛 _FileTooLarge（残留由调用方清理）。"""
    size = 0
    with path.open("wb") as f:
        while True:
            chunk = await part.read_chunk()
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                raise _FileTooLarge(path.name)
            f.write(chunk)
    return size


def register_routes(app: web.Application) -> None:
    """挂上传路由（/api/uploads）。"""
    app.router.add_post("/api/uploads", create_upload)
