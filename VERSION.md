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

## Updating the version

Run `./tools/sync-versions.sh <version> [--dry-run]` from the repository root.
The command updates every version source and runs `uv lock`. It changes files
only and does not create a commit or tag. Release automation is maintained
outside the public product repository.

## 防漂移检查

`tests/test_version.py` 断言五个包的 `__version__` 完全相等——合并请求流水线阶段就会拦住「只改了部分包版本」的不同步提交。
