// MermaidDiagram：```mermaid``` 围栏的图渲染（2026-11-03 用户反馈：消息区需要
// mermaid 支持）。mermaid 包体积大，动态 import 独立 chunk——首屏不加载，页面
// 里出现第一个 mermaid 块才拉取。主题跟随皮肤（terminal / phantom 暗 → dark，
// paper 亮 → neutral），皮肤切换即时重渲染。解析失败回退原文代码块 + 行内错
// 误提示（模型生成的图定义不保证合法）。
//
// 渲染容器必须是下面的视口外宿主（getRenderHost）：mermaid.render 不传容器时，
// 会把装着整张图的临时 div 直接挂到 document.body 末尾、以普通文档流参与布局，
// 渲染期间（解析 + 布局 + 绘制，几十上百毫秒）把 body 顶出页面级原生滚动条。
// 流式输出时围栏内容每个增量 chunk 都在长、每个 chunk 触发一次渲染，滚动条反
// 复出现 / 消失改变视口宽度，整页疯狂横抖（2026-11-09 用户录屏，Issue #86）；
// 切走会话仍抖——隐藏实例的订阅还在流式驱动 render，body 上的临时 div 不受
// display:none 影响。传容器后临时 div 落在宿主里、渲染完由 mermaid 自己移除，
// 文档滚动完全不受渲染过程影响。

import { useEffect, useId, useState } from "react";

import { useUiStore } from "../stores/ui";
import { HorizontalScroll } from "./HorizontalScroll";
import styles from "./MermaidDiagram.module.css";

/** 流式增量的渲染去抖：chunk 密集时（每秒可达十几个）每个 chunk 的围栏内容
    都在长，不合并就每个 chunk 都跑一次完整渲染（解析 + 布局 + 序列化，大图
    单次上百毫秒，mermaid 的全局串行渲染队列越积越多）。收尾触发 200ms：把连
    续 chunk 合并成一次，输出停顿或围栏闭合后很快落定；上一份结果保留不闪回
    pending（见 state 注释），去抖期间用户看到的是旧图。 */
const STREAM_DEBOUNCE_MS = 200;

/** mermaid 渲染宿主（模块级单例，所有实例共用，即 mermaid.render 的第三参
    容器）。为什么不放在组件树里：会话页是多实例常驻架构，隐藏实例
    （display:none）的子树不参与布局，mermaid 收尾用 getBBox 量 SVG 尺寸会量
    出 0，产出坏 viewBox 的图；挂在 body 的 fixed 定位元素永远有布局，量得准。
    为什么不占布局：fixed 定位不参与文档滚动溢出，0×0 + overflow hidden 保证
    渲染中的临时内容零占位、零绘制、零滚动条。多实例共用一份是安全的：mermaid
    内部把 render 调用串行排队，同一时刻只有一个渲染在宿主里，且每个渲染开头
    会清空宿主、结尾移除自己的临时 div。 */
let renderHost: HTMLDivElement | null = null;
const getRenderHost = (): HTMLDivElement => {
  if (!renderHost) {
    renderHost = document.createElement("div");
    renderHost.setAttribute("aria-hidden", "true");
    const style = renderHost.style;
    style.position = "fixed";
    style.top = "0";
    style.left = "0";
    style.width = "0";
    style.height = "0";
    style.overflow = "hidden";
    style.pointerEvents = "none";
    document.body.appendChild(renderHost);
  }
  return renderHost;
};

export function MermaidDiagram({ code }: { code: string }) {
  const skin = useUiStore((s) => s.skin);
  // mermaid 的渲染 id 只接受字母数字（useId 含冒号，先清掉）
  const domId = useId().replace(/[^a-zA-Z0-9]/g, "");
  // 渲染状态机：pending → ok / error。code / 皮肤变化时保留上一份结果直到新
  // 渲染完成（不闪回 pending）；只在异步完成时更新，effect 体内不同步 setState
  type RenderState = { kind: "pending" } | { kind: "ok"; svg: string } | { kind: "error"; message: string };
  const [state, setState] = useState<RenderState>({ kind: "pending" });

  useEffect(() => {
    let cancelled = false;
    // 收尾去抖（见 STREAM_DEBOUNCE_MS 注释）：卸载 / code 再变时取消未开始的
    // 渲染；已开始的渲染无法中止，靠 cancelled 丢弃过期结果
    const timer = setTimeout(() => {
      import("mermaid")
        .then((mermaid) => {
          if (cancelled) {
            return undefined;
          }
          mermaid.default.initialize({
            startOnLoad: false,
            securityLevel: "strict",
            theme: skin === "paper" ? "neutral" : "dark",
            // mermaid 默认会把解析错误的「炸弹图」直接插进 DOM 且 promise 不落定，
            // 关掉后错误以 reject 抛出，走本组件的回退分支（错误提示 + 原文代码）
            suppressErrorRendering: true,
          });
          return mermaid.default.render(`mermaid${domId}`, code, getRenderHost());
        })
        .then((rendered) => {
          if (!cancelled && rendered) {
            setState({ kind: "ok", svg: rendered.svg });
          }
        })
        .catch((err: unknown) => {
          if (!cancelled) {
            const message = err instanceof Error ? err.message : String(err);
            setState({ kind: "error", message: message.slice(0, 200) });
          }
        });
    }, STREAM_DEBOUNCE_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [code, skin, domId]);

  if (state.kind === "ok") {
    return (
      <HorizontalScroll className={styles.figure}>
        {/* mermaid 渲染结果是 SVG 字符串，包一层注入（.figure svg 的尺寸
            规则按后代选择器匹配，不受影响） */}
        <div dangerouslySetInnerHTML={{ __html: state.svg }} />
      </HorizontalScroll>
    );
  }
  if (state.kind === "error") {
    return (
      <div className={styles.fallback}>
        <div className={styles.error}>✕ Failed to parse the mermaid diagram: {state.message}</div>
        <HorizontalScroll className={styles.code}>{code}</HorizontalScroll>
      </div>
    );
  }
  return <div className={styles.pending}>mermaid …</div>;
}
