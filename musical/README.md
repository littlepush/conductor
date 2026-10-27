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
├── frontend/                     # npm 工程（React + TypeScript + Vite）
│   ├── package.json              # engines: node >= 20.19；dev / build / check 三条命令
│   ├── package-lock.json         # 提交，npm ci 可复现安装
│   ├── vite.config.ts            # base '/web/'；构建输出到 ../src/conductor/musical
│   ├── tsconfig.json
│   ├── index.html                # Vite 入口（图标显式指向 /web/favicon.ico）
│   ├── public/                   # 原样拷贝的静态文件（favicon.ico）
│   ├── scripts/
│   │   └── postbuild.mjs         # vite 清空输出目录后恢复 __init__.py
│   └── src/
│       ├── python-template/__init__.py   # __init__.py 模板（postbuild 恢复用，须与产物内逐字一致）
│       ├── main.tsx              # 入口：挂载 + 应用本地存储的皮肤
│       ├── router.tsx            # createHashRouter 路由表（hash 路由）
│       ├── styles/
│       │   ├── tokens.css        # 设计变量 → CSS 自定义属性（terminal / phantom / paper 三皮肤）
│       │   └── base.css          # 全局基础样式（字号字阶、重置）
│       ├── app/
│       │   ├── AppShell.tsx      # 应用外壳占位（顶栏 + 内容区）
│       │   └── SkinSwitcher.tsx  # 皮肤切换占位（写 localStorage 并应用 data-skin）
│       └── pages/                # 占位页：任务执行台 + 设置中心 7 个子页
├── src/conductor/musical/        # 构建输出目录（提交进 git），同时也是 wheel 的打包内容
│   ├── __init__.py               # 只有版本号与定位说明（postbuild 恢复）
│   ├── index.html                # 首页（vite 输出）
│   ├── favicon.ico               # vite public 拷贝
│   └── assets/                   # vite 输出（带哈希的 js / css）
└── tests/
    └── test_web_assets.py        # 布局校验：输出目录必须含 index.html、__init__.py、assets/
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

## 路由表

`src/router.tsx` 用 react-router 的 `createHashRouter`，全部界面走 `#/` 开头的 hash 路径：

| hash 路由 | 页面 |
| --- | --- |
| `#/` | 任务执行台空白 draft 空态（S2.4） |
| `#/session/:sid` | 任务执行台（显示会话标识，后续接 `/api/sessions/{sid}`） |
| `#/settings` | 无独立页面：**替换当前历史记录**重定向到 `#/settings/appearance`（浏览器后退不多出一步）。重定向只表示「默认打开第一个子页」，将来 settings 有了独立首页，去掉重定向挂自己的页面即可 |
| `#/settings/appearance` | 设置中心 - 外观（S3，占位） |
| `#/settings/servers` | 设置 - 服务器管理（S3.1，占位） |
| `#/settings/templates` | 设置 - 模板列表（S3.2，占位） |
| `#/settings/templates/:name` | 设置 - 编排画布（S3.3，占位） |
| `#/settings/providers` | 设置 - Providers（S3.4，占位） |
| `#/settings/storage` | 设置 - 存储（S3.5，占位） |
| `#/settings/about` | 设置 - 关于（S3.6，占位） |

皮肤切换写浏览器本地存储（键 `conductor.skin`），存 `terminal` / `phantom` / `paper`，通过 `<html data-skin="...">` 属性即时生效，服务端不参与。

## 开发流程（前端）

需要 Node ≥ 20.19（Vite 7 的硬性要求）。依赖用 `npm ci` 安装（`package-lock.json` 入库，保证可复现）。

```bash
cd musical/frontend
npm ci

# 开发：双终端（热更新即时生效，不需要重建产物、不需要重启 podium）
uv run podium serve            # 终端 1：podium :4099
npm run dev                    # 终端 2：Vite :5173，/api /ws 代理到 4099
# 浏览器打开 http://localhost:5173/web/

# 类型检查
npm run check

# 构建：vite build 清空并输出到 src/conductor/musical/，postbuild 恢复 __init__.py
npm run build
```

## 构建与提交纪律

- **源码与构建输出同一提交**：改了前端源码，`npm run build` 之后连同输出目录（`src/conductor/musical/`）一起提交，保证下游（`uv sync`、wheel、PyInstaller）不需要 Node 也能拿到完整界面；
- **首次构建产物已提交**：`frontend/` 建立后的第一次 `npm run build` 产物（index.html、assets/、favicon.ico）随源码同一提交入库，之后每次源码变更都重新构建并提交新产物；
- `npm run build` 幂等：连续跑任意次输出一致；`__init__.py` 由 `scripts/postbuild.mjs` 从 `frontend/src/python-template/__init__.py` 模板恢复，模板与产物内的 `__init__.py` 必须逐字一致；
- 输出目录不被 `.gitignore` 忽略（`musical/frontend/node_modules/` 被忽略，构建输出目录不忽略）；
- `musical/tests/test_web_assets.py` 从第一天起保护输出目录不被误删、误忽略（M2 起增加 `assets/` 存在断言）。

## 版本同步纪律

版本号在 `pyproject.toml` 与 `frontend/package.json` 各自维护，**靠人工保持一致**（发布时两边同步改）。musical 没有命令行入口，wheel 内部版本号以 `pyproject.toml` 为准。

## 字体文件说明

界面字体（JetBrains Mono / Inter / Noto Sans SC）本期**不入库**，设计变量先按系统字体回退栈处理；字体子集化策略在 WebUI 实现阶段确定。
