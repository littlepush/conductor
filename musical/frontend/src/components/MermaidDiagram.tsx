// MermaidDiagram：```mermaid``` 围栏的图渲染（2026-11-03 用户反馈：消息区需要
// mermaid 支持）。mermaid 包体积大，动态 import 独立 chunk——首屏不加载，页面
// 里出现第一个 mermaid 块才拉取。主题跟随皮肤（terminal / phantom 暗 → dark，
// paper 亮 → neutral），皮肤切换即时重渲染。解析失败回退原文代码块 + 行内错
// 误提示（模型生成的图定义不保证合法）。

import { useEffect, useId, useState } from "react";

import { useUiStore } from "../stores/ui";
import { HorizontalScroll } from "./HorizontalScroll";
import styles from "./MermaidDiagram.module.css";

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
        return mermaid.default.render(`mermaid${domId}`, code);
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
    return () => {
      cancelled = true;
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
        <div className={styles.error}>✕ mermaid 图解析失败：{state.message}</div>
        <HorizontalScroll className={styles.code}>{code}</HorizontalScroll>
      </div>
    );
  }
  return <div className={styles.pending}>mermaid …</div>;
}
