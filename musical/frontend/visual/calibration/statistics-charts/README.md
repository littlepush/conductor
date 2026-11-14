# S3.7 统计页视觉对比（Issues #192、#196）

2026-11-14 已在 Penpot 的 `conductor-web` 文件更新 S3.7 画板，并重新导出 `designs/web/screens/S3.7-settings-statistics.png`。画板展示 7 天窗口、四个 provider、49 亿 token 的总量、五类 token 柱图与每日趋势。测试数据同步改为相同窗口和数量级。统计页的 provider 列表随页面展开，只由设置内容区的 `ScrollViewport` 滚动。

旧基准图没有新图表，Issue #192 临时设置的 9.0% 差异线和 380px 包围盒容差已删除。新基准与当前实现对比：差异 4.548%（58,948 像素），低于本次重新记录的 5.0% 差异线；包围盒四边在 8px 容差内。对比图中的大块图表区域已对齐，剩余差异集中在小字笔画、环形图边缘和柱图边缘。复核文件由 `npm run visual -- --milestone issue196-scroll-interaction` 写入 `$HOME/.agents/tmp/visual/issue196-scroll-interaction/`，包括实际截图和差异图。

同一次浏览器验证还检查：设置内容区只有一个滚动容器，原生滚动条隐藏，provider 列表没有独立滚动；浮动拇指在悬停时显示并可拖动，拖动前后内容宽度不变，分类数值没有被裁切；30 天切换后显示 30 根趋势柱；820px 宽度下图表改为单列且没有横向溢出；paper 皮肤使用设计变量。`npm run test` 中的 `check:design-css` 检查本次涉及的样式文件。文档对 Penpot 前置步骤、CSS 变量和滚动容器的要求已与代码一起更新。
