#!/usr/bin/env python3
"""baton sync 受控替身：读 --manifest 生成结果信封，供 podium 同步编排测试用。

行为（全部经环境变量控制）：
- FAKE_SYNC_MANIFEST_OUT：把收到的 manifest 原样复制到该路径（断言「podium 生成了
  什么」用）；
- FAKE_SYNC_FAIL_KIND：形如 "opencode.mcp"，让该 (provider, kind) 的目标 action =
  failed（其余照常 written），模拟单 kind 失败的 partial 轮；
- FAKE_SYNC_UNCHANGED_KINDS：逗号分隔的 provider.kind 列表，对应目标报 unchanged；
- FAKE_SYNC_EXIT：进程退出码（默认 0）；
- FAKE_SYNC_STDOUT：直接输出这段文本作为 stdout（默认自动生成结果信封）；
- FAKE_SYNC_SLEEP：先睡若干秒（模拟在途轮）。

默认生成的结果 JSON：先处理 manifest.shared.agents_md，再遍历
manifest.providers 的每个 provider × 四类 kind，
键存在 → action=written（detail 按方式给一句），键缺席 → skipped；
provider 不在 baton 布局表（FAKE_SYNC_KNOWN_PROVIDERS，缺省 opencode,kimi,zcode）
→ ok=false + error 未收录。
"""

from __future__ import annotations

import json
import os
import sys
import time

KINDS = ("agents_md", "mcp", "skills", "agents")


def build_result(manifest: dict, known: set[str]) -> dict:
    failed_kind = os.environ.get("FAKE_SYNC_FAIL_KIND", "")
    unchanged = set(filter(None, os.environ.get("FAKE_SYNC_UNCHANGED_KINDS", "").split(",")))
    shared_result = None
    if "agents_md" in manifest.get("shared", {}):
        shared_action = "written"
        shared_detail = "backup created"
        shared_ok = True
        if failed_kind == "shared.agents_md":
            shared_action, shared_detail, shared_ok = "failed", "injected write failure", False
        elif "shared.agents_md" in unchanged:
            shared_action, shared_detail = "unchanged", ""
        shared_result = {
            "ok": shared_ok,
            "targets": [
                {
                    "kind": "agents_md",
                    "path": "/fake-home/.agents/AGENTS.md",
                    "action": shared_action,
                    "detail": shared_detail,
                }
            ],
            "error": None,
        }
    providers_result = []
    for name, spec in sorted(manifest.get("providers", {}).items()):
        if name not in known:
            providers_result.append(
                {
                    "provider": name,
                    "ok": False,
                    "targets": [],
                    "error": "provider 未收录于 baton 布局表，无法同步",
                }
            )
            continue
        targets = []
        ok = True
        for kind in KINDS:
            path = f"/fake-home/{name}/{kind}"
            if kind not in spec:
                targets.append(
                    {
                        "kind": kind,
                        "path": path,
                        "action": "skipped",
                        "detail": "manifest 本轮无该类内容",
                    }
                )
                continue
            action = "written"
            detail = "备份 → x.conductor-bak"
            if f"{name}.{kind}" == failed_kind:
                action, detail, ok = "failed", "写入失败：注入的测试失败", False
            elif f"{name}.{kind}" in unchanged:
                action, detail = "unchanged", ""
            targets.append({"kind": kind, "path": path, "action": action, "detail": detail})
        providers_result.append({"provider": name, "ok": ok, "targets": targets, "error": None})
    return {
        "baton_version": "0.0.0-fake",
        "generated_at": "2026-11-06T10:00:00+08:00",
        "dry_run": False,
        "shared": shared_result,
        "providers": providers_result,
    }


def main() -> int:
    manifest_path = ""
    argv = sys.argv
    for i, arg in enumerate(argv):
        if arg == "--manifest" and i + 1 < len(argv):
            manifest_path = argv[i + 1]
    manifest = {}
    if manifest_path and os.path.isfile(manifest_path):
        with open(manifest_path, encoding="utf-8") as fh:
            manifest = json.load(fh)
    out_path = os.environ.get("FAKE_SYNC_MANIFEST_OUT")
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, ensure_ascii=False)
    sleep_seconds = float(os.environ.get("FAKE_SYNC_SLEEP", "0"))
    if sleep_seconds > 0:
        time.sleep(sleep_seconds)
    known = set(
        filter(None, os.environ.get("FAKE_SYNC_KNOWN_PROVIDERS", "opencode,kimi,zcode").split(","))
    )
    stdout_text = os.environ.get("FAKE_SYNC_STDOUT")
    if stdout_text is None:
        stdout_text = json.dumps(build_result(manifest, known), ensure_ascii=False)
    sys.stdout.write(stdout_text)
    sys.stdout.flush()
    return int(os.environ.get("FAKE_SYNC_EXIT", "0"))


if __name__ == "__main__":
    raise SystemExit(main())
