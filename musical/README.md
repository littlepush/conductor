# musical

musical（**乐谱**）是 conductor 的 **Web 界面**子项目——指挥家看到的画面，与 [conductor](../README.md)（指挥家）、[baton](../baton/README.md)（指挥棒）、[podium](../podium/README.md)（讲台）同属一个音乐主题命名体系，是仓库的第四个成员。

一句话职责：**用 React + Vite 构建 Web 界面，把构建出的静态资源作为 Python 包内容安装到 `conductor/musical/` 路径下，由 podium 托管**。

## 定位

- musical 是仓库 uv workspace 的成员，与 baton / podium 同级：单独目录、单独打包（hatchling 出 wheel）；
- 运行时没有 Python 逻辑：包内容就是前端构建出的静态文件（html / js / css / 图标），加一个只有版本号的 `__init__.py`；
- podium 启动时扫描 `sys.path`，找到第一个含 `index.html` 的 `conductor/musical` 目录作为界面目录，全部静态资源挂在 `/web/` 路径前缀下；浏览器打开 `/` 会跳转到 `/web/`。

## 目录结构

```
musical/
├── pyproject.toml                # workspace 成员；hatchling 打包（sources 前缀重写）
├── README.md                     # 本文件
├── frontend/                     # npm 工程（React + TypeScript + Vite）——后续阶段建立
│   ├── package.json
│   ├── vite.config.ts            # base '/web/'；构建输出到 ../src/conductor/musical
│   └── ...
├── src/conductor/musical/        # 构建输出目录（提交进 git），同时也是 wheel 的打包内容
│   ├── __init__.py               # 只有版本号与定位说明
│   └── index.html                # 首页（当前为占位页）
└── tests/
    └── test_web_assets.py        # 布局校验：输出目录必须含 index.html
```

两个目录的分工：

| 目录 | 职责 |
| --- | --- |
| `musical/frontend/` | 前端源码（React + TypeScript + Vite），只在开发前端时需要 Node ≥ 20.19 |
| `musical/src/conductor/musical/` | 前端构建出的静态文件，**提交进 git**；`uv sync`、wheel 打包、PyInstaller 打包都不需要 Node |

## 与 podium 的路径约定

- 前端构建时 `base` 固定为 `/web/`，产物内的资源引用全部带 `/web/` 前缀；
- podium 的 webroot 查找顺序：显式 `--webroot` / `PODIUM_WEBROOT` → `$PODIUM_HOME/share/web` → 扫描 `sys.path` 找含 `index.html` 的 `conductor/musical`（musical 命中这里）→ 都找不到则不挂载界面；
- 界面内部用 hash 路由（`#/session/...`、`#/settings/...`），不同页面有各自独立的完整 URL，可以直接打开；hash 部分不会发送到服务器。

## 开发流程（前端）

> frontend 目录在后续阶段建立，此处先约定流程。

```bash
cd musical/frontend

# 安装依赖（package-lock.json 入库，用 npm ci 保证可复现）
npm ci

# 开发：双终端
uv run podium serve            # 终端 1：podium :4099
npm run dev                    # 终端 2：Vite :5173，/api /ws 代理到 4099
# 浏览器打开 http://localhost:5173/web/

# 类型检查
npm run check

# 构建（输出到 src/conductor/musical/，并恢复 __init__.py）
npm run build
```

## 构建与提交纪律

- **源码与构建输出同一提交**：改了前端源码，`npm run build` 之后连同输出目录一起提交，保证下游（`uv sync`、wheel、PyInstaller）不需要 Node 也能拿到完整界面；
- 输出目录不被 `.gitignore` 忽略（`musical/frontend/node_modules/` 被忽略，构建输出目录不忽略）；
- `musical/tests/test_web_assets.py` 从第一天起保护输出目录不被误删、误忽略。

## 版本同步纪律

版本号在 `pyproject.toml` 与 `frontend/package.json` 各自维护，**靠人工保持一致**（发布时两边同步改）。musical 没有命令行入口，wheel 内部版本号以 `pyproject.toml` 为准。

## 字体文件说明

界面字体（JetBrains Mono / Inter / Noto Sans SC）本期**不入库**，设计变量先按系统字体回退栈处理；字体子集化策略在 WebUI 实现阶段确定。
