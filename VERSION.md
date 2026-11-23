# 版本方案

## 统一版本原则

- conductor / baton / podium / musical / conductor-service 五个包**共用一个版本号**，恒等于发布 tag 版本（vX.Y.Z 的 X.Y.Z）。
  单仓库、单流水线、单安装包，用户升级以安装包为单位，组件各自的版本号没有外部消费者；
  Release 描述、二进制 `--version`、`.musical-version` 标记、Info.plist 全部是同一个数。
- 版本号的唯一权威来源是 git tag；仓库内的全部版本定义点在每次发版时统一改写成 tag 版本。
- 协议兼容性版本与产品版本无关，各自独立维护：podium 的 `PROTOCOL_VERSION`、baton 上报协议的版本。

## 版本定义点

每个包的 pyproject.toml 都是 dynamic version（hatchling 从源码读），版本号只写在一处——各自 `__init__.py` 的 `__version__`：

| 包 | 版本所在文件 |
|---|---|
| conductor（根） | `src/conductor/__init__.py` |
| baton | `baton/src/baton/__init__.py` |
| podium | `podium/src/podium/__init__.py` |
| musical | `musical/src/conductor/musical/__init__.py` |
| conductor-service | `conductor/src/conductor_service/__init__.py` |

另有三处跟随统一版本：`musical/frontend/package.json` 的顶层 version、`musical/frontend/src/python-template/__init__.py`（生成给用户项目的模板）、`musical/frontend/package-lock.json` 的两处根版本字段。

## 发版流程

- 发版动作：在本地 main 分支运行 `./ci/bump-tag.sh`。它按下面的顺序推导下一个版本，然后依次做四件事：
  1. 从 main 拉独立发版分支 `chore/release-vX.Y.Z`；
  2. 调 `ci/sync-versions.sh` 把全部版本定义点统一改写成目标版本，以 `chore(release): vX.Y.Z` 生成发版提交并推到发版分支；
  3. 创建 MR 并 squash 合入 main（发版提交和其他变更一样走 MR，不直接落在 main；发版分支不触发检查流水线，合入 main 也不触发流水线）；
  4. 用 glab 在合入提交上创建 tag，随后持续打印 tag 流水线的链接与状态。
- 也可以直接指定版本：`./ci/bump-tag.sh 0.2.0`；自动推导时可以用 `--major` / `--minor` / `--patch`（默认 patch）指定升哪一位；加 `--dry-run` 只做检查、推导与版本统一的改动预览，不提交不打 tag。
- tag 创建后流水线自动开始，mac 和 linux 两个 job 用这个版本打包，随后自动创建同版本的 GitLab Release（描述直接写统一版本，不再逐个抄组件版本），把 DMG 和 tar.gz 挂到 Release 页——安装包从 Releases 页下载，永久保存。mac job 产出的 DMG 为已签名并公证的产物（凭证常驻 mac 构建机，见 stand/README 的「签名与公证的一次性准备」）。
- 所有流水线（合并请求 / tag / 触发令牌）里的 job 全部自动执行，没有任何需要人工点击的节点；检查只在合并请求流水线做，main 分支不创建流水线（代码经 MR 检查通过后才合入），发版分支 `chore/release-*` 例外——不创建任何流水线，整条发版链路只有 tag 流水线；「手动」指的是手动创建流水线这个动作（建 tag），不是流水线里等人点的 job。

## 版本推导顺序

1. 命令行参数指定了版本（如 0.2.0）就用它；
2. 否则看 GitLab releases 里最新的版本（如 v0.1.1），按 `--major` / `--minor` / `--patch`（默认 patch）指定的位加一，更低的位归零 → v0.1.2；
3. 一个 release 都没有（首次发版）就用根包 `__version__`，不做加一，直接当第一个发布版本。

## 手动统一版本（不发版）

只对齐版本、不发版时用 `./ci/sync-versions.sh <版本> [--dry-run]`：改写全部版本定义点、跑一次 `uv lock` 做一致性检查，只改文件不提交。正常情况下不需要手动跑——发版时 `bump-tag.sh` 会自动调它。

## 防漂移检查

`tests/test_version.py` 断言五个包的 `__version__` 完全相等——合并请求流水线阶段就会拦住「只改了部分包版本」的不同步提交。

## 发错了怎么办

删掉 tag（GitLab 的 tags 页可删，或 glab 调 DELETE /projects/:id/repository/tags/:name）与对应 Release（项目 Releases 页可删），修正后重推重跑；流水线里的 artifacts 只是中间产物，7 天自动过期，正式下载入口永远是 Releases 页。历史 Release 描述里的旧组件版本数字是当时的事实，不做回改。
