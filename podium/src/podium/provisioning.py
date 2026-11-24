"""扩展配置的同步编排（设计文档 §4.5 provisioning.py）。

职责边界：podium 负责「该写什么」（统一模型、目标分离、分发范围过滤、删除差集），
baton 负责「怎么写」（路径、格式翻译、备份与原子写，见 baton/docs/provisioning.md）。

一轮同步（_run_once）：
1. 取布局：经 MetadataService（缓存 TTL 300s）读各 provider 的 config_layout，
   得到「每家支持哪些维度」；metadata 采集整体失败 → 本轮 status=failed
   （metadata_failed / metadata_unavailable 语义，message 说明无法确定分发布局）；
2. 计算 manifest（compute_manifest 纯函数）：AGENTS.md 独立目标、MCP 的覆盖机制
   （有覆盖用覆盖，否则用 base）、skills 单一清单、ledger 差集 remove、
   未知 provider 名忽略 + warning、有效范围为空的条目跳过 + warning、
   空配置零目标（全新安装零写入）；
3. 生成暂存目录 staging/<run_id>/（manifest.json + skills/ 文件包），
   材料用完即删，podium 启动时再清理一次残留；
4. spawn `baton sync --manifest … --json`（超时 60s；超时 / 失败分类同
   metadata_service 模式）；
5. 解析结果 → 写 sync_runs（全部 ok=success；部分失败=partial；全失败 /
   无法执行=failed）；按 (provider, kind) 粒度更新 provision_ledger（设计 D12）：
   该 kind 在本轮 manifest 有目标且目标成功（action ∈ written / unchanged /
   removed）才对齐本轮名单；manifest 键缺席保持原样（不按空名单对齐——全部
   条目暂停的一轮不能清掉暂停条目的行，否则之后 DELETE 暂停条目就没有差集
   清理依据）；failed 的 kind 本轮不动 ledger（下一轮全量 entries + 差集
   remove 重算后自动恢复一致，无需补偿逻辑）。

触发（三处）与互斥：API 写操作成功后（schedule("auto")）、podium 启动完成后
（先清 staging 残留；清单全空直接跳过）、POST /api/sync 手动触发
（schedule("manual")）。同一时刻最多一轮 baton sync 在跑；在途期间的新触发只
置「待重跑」标记，当前轮结束后自动补跑一轮（最终一致，不排队堆积）。

敏感值红线：日志只记 run_id / provider / 名字 / 路径；staging 目录在 podium
数据目录内（与 podium.db 同级权限），轮次结束即删（manifest 含令牌明文，
不滞留磁盘）。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
from pathlib import Path

from podium.extensions import ExtensionStore
from podium.ids import new_sync_run_id, now_ts
from podium.metadata_service import MetadataCollectError, MetadataService
from podium.store import Store

logger = logging.getLogger("podium.provisioning")

SYNC_TIMEOUT_SECONDS = 60.0

# ledger 与 manifest 里的三类 kind（与 baton 结果的 kind 词表一致）
KIND_AGENTS_MD = "agents_md"
KIND_MCP = "mcp"
KIND_SKILLS = "skills"

_SHARED_AGENTS_MD_PROVIDER = "global"
_SHARED_AGENTS_MD_LEDGER_NAME = "shared-file"
_PROVIDER_AGENTS_MD_LEDGER_NAME = "provider-section"

# 目标成功（记账）的 action 取值；failed 不记账，skipped 表示键缺席（也不记账）
_LEDGER_ACTIONS = ("written", "unchanged", "removed")


# ---- manifest 计算（纯函数，不碰 IO）----


def compute_manifest(
    *,
    layouts: dict[str, dict],
    mcp_servers: list[dict],
    agents_sections: list[dict],
    skills: list[dict],
    ledger: list[dict],
) -> tuple[dict, list[str]]:
    """计算 manifest（设计 §4.5 计算规则的唯一实现）。

    参数都是 store 行的已解析形态：
        layouts         provider → config_layout 字典（metadata 的静态声明；
                        维度值为 None 表示该家不支持）
        mcp_servers     [{name, base(dict|None), overrides(dict), enabled}]
        agents_sections [{provider, content}]（含 global）
        skills          [{id, name}]（分发名 = name）
        ledger          [{provider, kind, name}]

    返回 (manifest 字典, warnings)。providers 内只含本轮有事可做的维度键；
    全部为空时 providers 为空 dict（baton 零写入，全新安装零副作用）。
    """
    warnings: list[str] = []
    shared_manifest: dict[str, dict] = {}
    providers_manifest: dict[str, dict] = {}

    def support(dim: str) -> list[str]:
        return sorted(
            name for name, layout in layouts.items() if (layout or {}).get(dim) is not None
        )

    mcp_support = support("mcp")
    agents_md_support = support("agents_md")
    skills_support = support("skills")

    known_ledger: dict[tuple[str, str], set[str]] = {}
    for row in ledger:
        known_ledger.setdefault((row["provider"], row["kind"]), set()).add(row["name"])

    # ---- AGENTS.md: shared content and provider sections are separate targets ----
    sections = {row["provider"]: row["content"] for row in agents_sections}
    global_text = sections.get("global", "")
    shared_managed = _SHARED_AGENTS_MD_LEDGER_NAME in known_ledger.get(
        (_SHARED_AGENTS_MD_PROVIDER, KIND_AGENTS_MD), set()
    )
    if global_text:
        shared_manifest[KIND_AGENTS_MD] = {"content": global_text}
    elif shared_managed:
        shared_manifest[KIND_AGENTS_MD] = {"remove": True}

    for provider in agents_md_support:
        provider_text = sections.get(provider, "")
        provider_managed = _PROVIDER_AGENTS_MD_LEDGER_NAME in known_ledger.get(
            (provider, KIND_AGENTS_MD), set()
        )
        if provider_text:
            providers_manifest.setdefault(provider, {})[KIND_AGENTS_MD] = {"content": provider_text}
        elif provider_managed:
            providers_manifest.setdefault(provider, {})[KIND_AGENTS_MD] = {"remove": True}

    # ---- MCP：覆盖机制的有效范围与最终值 ----
    enabled_servers = [row for row in mcp_servers if row["enabled"]]
    disabled_names = {row["name"] for row in mcp_servers if not row["enabled"]}
    per_provider_entries: dict[str, list[dict]] = {name: [] for name in mcp_support}
    for server in enabled_servers:
        base = server["base"]
        overrides = server["overrides"]
        for provider_name in overrides:
            if provider_name not in layouts:
                warnings.append(
                    f"entry {server['name']}: unknown override provider name ignored: {provider_name}"
                )
        if base is not None:
            # 有 base → 分发给全部支持 MCP 的 provider；未覆盖的家用 base
            scope = mcp_support
        else:
            # 无 base → 只分发给 overrides 列名的 provider（未知名字已忽略）
            scope = [name for name in overrides if name in mcp_support]
        if not scope:
            warnings.append(
                f"entry {server['name']} has an empty effective scope, no targets produced this run"
            )
            continue
        for provider in scope:
            value = overrides.get(provider) or base
            per_provider_entries[provider].append({"name": server["name"], **value})
    for provider in mcp_support:
        entries = per_provider_entries[provider]
        entry_names = {entry["name"] for entry in entries}
        remove = sorted(
            known_ledger.get((provider, KIND_MCP), set()) - entry_names - disabled_names
        )
        if entries or remove:
            providers_manifest.setdefault(provider, {})[KIND_MCP] = {
                "entries": entries,
                "remove": remove,
            }

    # ---- skills：单一清单，共享目录由 baton 物理去重 ----
    skill_items = [{"name": row["name"], "source": f"skills/{row['name']}/"} for row in skills]
    skill_names = {item["name"] for item in skill_items}
    for provider in skills_support:
        remove = sorted(known_ledger.get((provider, KIND_SKILLS), set()) - skill_names)
        if skill_items or remove:
            providers_manifest.setdefault(provider, {})[KIND_SKILLS] = {
                "items": skill_items,
                "remove": remove,
            }

    return {
        "manifest_version": 2,
        "generated_at": now_ts(),
        "shared": shared_manifest,
        "providers": providers_manifest,
    }, warnings


def _layouts_from_envelope(envelope: dict) -> dict[str, dict]:
    """从 metadata 信封取各 provider 的 config_layout（缺失条目不计入）。"""
    layouts: dict[str, dict] = {}
    for entry in envelope.get("providers", []):
        if isinstance(entry, dict) and isinstance(entry.get("provider"), str):
            layout = entry.get("config_layout")
            layouts[entry["provider"]] = layout if isinstance(layout, dict) else {}
    return layouts


def _copy_tree(source: Path, target: Path) -> None:
    """复制技能目录树到暂存目录（权限统一：目录 0755 / 文件 0644）。"""
    shutil.copytree(source, target)
    for item in target.rglob("*"):
        if item.is_dir():
            item.chmod(0o755)
        else:
            item.chmod(0o644)
    target.chmod(0o755)


class ProvisioningService:
    """同步编排：互斥（单实例 + 待重跑合并）+ staging 生命周期 + spawn + 记账。"""

    def __init__(
        self,
        store: Store,
        metadata_service: MetadataService,
        extensions: ExtensionStore,
        baton_exec: str,
        *,
        spawn_env: dict[str, str] | None = None,
        timeout: float = SYNC_TIMEOUT_SECONDS,
    ) -> None:
        self._store = store
        self._metadata = metadata_service
        self._extensions = extensions
        self._baton_exec = baton_exec
        self._spawn_env = dict(spawn_env or {})
        self._timeout = timeout
        self._task: asyncio.Task | None = None
        self._rerun = False
        self._current_run_id: str | None = None
        self.last_error: str | None = None

    # ---- 触发入口（异步执行，不等待；结果经 GET /api/sync 查询）----

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def current_run_id(self) -> str | None:
        return self._current_run_id

    def schedule(self, trigger: str, providers: list[str] | None = None) -> tuple[str | None, str]:
        """触发一轮同步。返回 (run_id, status)：空闲 → (本轮 id, "running")；
        在途 → (在途轮 id, "queued")，当前轮结束后自动补跑一轮（合并触发，
        不排队堆积）。providers 限定只对空闲直跑生效；合并补跑恒为全量。
        """
        if self.running:
            self._rerun = True
            return (self._current_run_id, "queued")
        # run id 在调度时生成（API 立即返回它）；sync_runs 行在轮次开始时落库
        run_id = new_sync_run_id()
        self._current_run_id = run_id
        self._task = asyncio.create_task(self._run_round(run_id, trigger, providers))
        return (run_id, "running")

    async def run_now(self, trigger: str, providers: list[str] | None = None) -> None:
        """同步跑一轮（不走任务与互斥；启动钩子用——监听开始前顺序执行）。"""
        run_id = new_sync_run_id()
        self._current_run_id = run_id
        await self._run_once(run_id, trigger, providers)

    async def wait_idle(self) -> None:
        """等待在途轮结束（测试与关停用；无在途轮时立即返回）。"""
        task = self._task
        if task is not None:
            with contextlib.suppress(Exception):
                await task

    # ---- 单轮执行 ----

    async def _run_round(self, run_id: str, trigger: str, providers: list[str] | None) -> None:
        """跑一轮同步；结束时若存在待重跑标记则自动再跑一轮（全量，新 run id）。"""
        while True:
            rerun = False
            try:
                await self._run_once(run_id, trigger, providers)
            except Exception as exc:  # 后台任务不能被异常击穿；状态已落库
                self.last_error = str(exc)
                logger.exception(
                    "sync run terminated by an exception (run_id=%s)", self._current_run_id
                )
            rerun = self._rerun
            self._rerun = False
            if not rerun:
                break
            run_id = new_sync_run_id()
            self._current_run_id = run_id
            trigger = "auto"
            providers = None

    async def _run_once(self, run_id: str, trigger: str, providers: list[str] | None) -> None:
        started_at = now_ts()
        await self._store.insert_sync_run(run_id=run_id, trigger=trigger, started_at=started_at)

        async def _fail(code: str, message: str) -> None:
            self.last_error = message
            logger.warning("sync failed (run_id=%s): %s: %s", run_id, code, message)
            await self._store.finish_sync_run(
                run_id, status="failed", finished_at=now_ts(), result_json=None
            )
            self._extensions.drop_staging_dir(run_id)

        # 1) 取布局（metadata 名单探测失败 → 本轮 failed；collect_full 并发单点
        # 采集全部 provider，失败的 provider 落 ok=false 条目不中断本轮）
        try:
            collected = await self._metadata.collect_full()
        except MetadataCollectError as exc:
            await _fail(
                exc.code,
                f"cannot determine the distribution layout (metadata collection failed): {exc.message}",
            )
            return
        layouts = _layouts_from_envelope(collected.envelope)

        # 2) 计算 manifest
        mcp_servers = []
        for row in await self._store.list_mcp_servers():
            mcp_servers.append(
                {
                    "name": row["name"],
                    "base": json.loads(row["base_json"]) if row["base_json"] else None,
                    "overrides": json.loads(row["overrides_json"] or "{}"),
                    "enabled": row["enabled"],
                }
            )
        manifest, warnings = compute_manifest(
            layouts=layouts,
            mcp_servers=mcp_servers,
            agents_sections=await self._store.list_agents_md_sections(),
            skills=await self._store.list_skills(),
            ledger=await self._store.list_provision_ledger(),
        )
        for warning in warnings:
            logger.info("manifest computation warning (run_id=%s): %s", run_id, warning)

        # 3) 生成暂存材料（manifest + skills 包；用完即删）
        staging = self._extensions.new_staging_dir(run_id)
        manifest_path = staging / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        with contextlib.suppress(OSError):
            manifest_path.chmod(0o600)
        for row in await self._store.list_skills():
            source = self._extensions.skill_dir(row["id"])
            if source.is_dir():
                target = staging / "skills" / row["name"]
                target.parent.mkdir(parents=True, exist_ok=True)
                _copy_tree(source, target)

        # 4) spawn baton sync（不连 server，纯本地文件操作）
        try:
            envelope, exit_code, ok = await self._spawn_sync(manifest_path, providers)
        except TimeoutError:
            await _fail(
                "sync_timeout",
                f"baton sync timed out ({self._timeout:.0f} seconds), child process killed",
            )
            return
        except OSError as exc:
            await _fail(
                "sync_unavailable",
                f"baton unavailable (cannot start the sync child process): {exc}",
            )
            return
        if not ok:
            await _fail("sync_failed", f"baton sync failed (exit={exit_code})")
            return

        # 5) ledger 记账 + 结果入库 + 清理暂存
        status = await self._apply_result(manifest, envelope, started_at)
        await self._store.finish_sync_run(
            run_id,
            status=status,
            finished_at=now_ts(),
            result_json=json.dumps(envelope, ensure_ascii=False),
        )
        self._extensions.drop_staging_dir(run_id)
        logger.info("sync run finished (run_id=%s, status=%s)", run_id, status)

    async def _spawn_sync(
        self, manifest_path: Path, providers: list[str] | None
    ) -> tuple[dict, int | None, bool]:
        """spawn `baton sync --manifest … --json`，返回 (信封或空 dict, exit 码, 是否拿到合法结果)。"""
        argv = [self._baton_exec, "sync", "--manifest", str(manifest_path), "--json"]
        if providers:
            for name in providers:
                argv.extend(["--provider", name])
        env = {**self._spawn_env} if self._spawn_env else None
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), self._timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise
        envelope = None
        try:
            parsed = json.loads(stdout.decode("utf-8", errors="replace"))
            if (
                isinstance(parsed, dict)
                and isinstance(parsed.get("providers"), list)
                and (isinstance(parsed.get("shared"), dict) or parsed.get("shared") is None)
                and "shared" in parsed
            ):
                envelope = parsed
        except json.JSONDecodeError:
            envelope = None
        if envelope is None:
            tail = stderr.decode("utf-8", errors="replace").strip()[-2000:]
            logger.warning(
                "baton sync output has no valid result (exit=%s): %s", proc.returncode, tail
            )
            return {}, proc.returncode, False
        return envelope, proc.returncode, True

    def _applied_names(self, manifest: dict, provider: str, kind: str) -> list[str]:
        """本轮 manifest 里该 (provider, kind) 的 applied 名单（ledger 对齐目标）。

        baton 结果信封只有名字与路径（敏感值红线，不含 entries 明细），名字
        清单以 podium 自己刚生成的 manifest 为准。
        """
        spec = manifest.get("providers", {}).get(provider)
        if not isinstance(spec, dict) or kind not in spec:
            return []
        section = spec[kind]
        if kind == KIND_AGENTS_MD:
            return [_PROVIDER_AGENTS_MD_LEDGER_NAME] if "content" in section else []
        if kind == KIND_MCP:
            return [entry.get("name", "") for entry in section.get("entries", [])]
        return [item.get("name", "") for item in section.get("items", [])]

    async def _apply_result(self, manifest: dict, envelope: dict, started_at: str) -> str:
        """按结果更新 ledger；返回本轮 status（success / partial / failed）。

        粒度规则（设计 D12）：(provider, kind) 有目标且目标 action ∈
        {written, unchanged, removed} → ledger 对齐本轮 applied 名单；
        manifest 键缺席（skipped 且「无该类内容」/「不支持」）→ 保持原样；
        failed 的 kind 本轮不动（下一轮自动恢复一致）。
        """
        providers = envelope.get("providers", [])
        shared = envelope.get("shared")
        if not providers and not isinstance(shared, dict):
            # 空 manifest（清单全空）：baton 零写入，本轮无事可做 = success
            return "success"
        all_ok = True
        any_ok = False
        if isinstance(shared, dict):
            shared_ok = bool(shared.get("ok"))
            all_ok = all_ok and shared_ok
            any_ok = any_ok or shared_ok
            for target in shared.get("targets", []):
                if (
                    target.get("kind") != KIND_AGENTS_MD
                    or target.get("action") not in _LEDGER_ACTIONS
                ):
                    continue
                section = manifest.get("shared", {}).get(KIND_AGENTS_MD, {})
                names = [_SHARED_AGENTS_MD_LEDGER_NAME] if "content" in section else []
                await self._store.ledger_align(
                    _SHARED_AGENTS_MD_PROVIDER,
                    KIND_AGENTS_MD,
                    names,
                    started_at,
                )
        for entry in providers:
            provider = entry.get("provider")
            ok = bool(entry.get("ok"))
            all_ok = all_ok and ok
            any_ok = any_ok or ok
            for target in entry.get("targets", []):
                kind = target.get("kind")
                action = target.get("action")
                if kind is None or action not in _LEDGER_ACTIONS:
                    continue  # 键缺席或 failed → 该 (provider, kind) 本轮不动
                names = self._applied_names(manifest, provider, kind)
                await self._store.ledger_align(provider, kind, names, started_at)
        if all_ok:
            return "success"
        return "partial" if any_ok else "failed"
