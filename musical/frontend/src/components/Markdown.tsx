// 消息区 markdown 渲染（2026-11-03 用户反馈：think / message / user input /
// final response 都要 markdown 渲染，并支持 mermaid 图）：
// - react-markdown + remark-gfm（表格 / 删除线 / 任务列表 / 自动链接）；
// - 围栏代码块走 highlight.js（lib/highlight 的 token 类映射皮肤变量，与文件
//   查看器同一口径，见 features/file-viewer/hljs-theme.css）；
// - ```mermaid``` 围栏走 MermaidDiagram（懒加载，按皮肤选主题，解析失败回退
//   原文代码块 + 错误提示——模型生成的图定义不保证合法，不能让一颗坏图把消
//   息流渲染打断）；
// - 排版约束见 Markdown.module.css 头注释：p 外边距 0，单段纯文本渲染与原实
//   现逐像素一致（像素对比不漂移）。字体字号行高颜色继承调用方的包装类。
//
// 分流结构：react-markdown 先渲染 code 分支、再把渲染结果作为 pre 分支的
// children 传进来（拿不到原始元素类型）——所以块级/行内/mermaid 的分流在
// code 分支完成（语言类名在这里才拿得到）；pre 分支统一换成 HorizontalScroll
// 滚动容器（浏览器默认 pre 有 1em 外边距会破坏间距体系；横向超出按设计规范走
// 覆盖式滚动条，不出现原生滚动条；代码块的白名单高亮、mermaid 图、回退原文
// 块都落在同一个面板容器里）。

import { memo } from "react";
import type { ReactNode } from "react";
import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";

import { filePathFromHref } from "../lib/filePaths";
import { highlightCode } from "../lib/highlight";
import { HorizontalScroll } from "./HorizontalScroll";
import { MermaidDiagram } from "./MermaidDiagram";
import styles from "./Markdown.module.css";

// hljs token 类 → 皮肤变量的映射表（全局 css，与文件查看器共用一份）
import "../features/file-viewer/hljs-theme.css";

/** 围栏语言名 → lib/highlight 注册语言名；不在表内的交给 highlightCode
    原样转义（它内部会查 hljs.getLanguage 兜底）。 */
const FENCE_ALIASES: Record<string, string> = {
  js: "javascript",
  jsx: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  ts: "typescript",
  tsx: "typescript",
  py: "python",
  json: "json",
  md: "markdown",
  markdown: "markdown",
  sh: "bash",
  bash: "bash",
  shell: "bash",
  zsh: "bash",
  console: "bash",
  yml: "yaml",
  yaml: "yaml",
  html: "xml",
  htm: "xml",
  svg: "xml",
  xml: "xml",
  css: "css",
  toml: "ini",
  ini: "ini",
  cfg: "ini",
};

interface MarkdownProps {
  text: string;
  /** 流式态行尾光标（CSS ::after 挂在最后一个顶层块行尾） */
  trailingCursor?: boolean;
  /** 文件路径链接点击（Issue #232）：传入时，指向服务器文件的链接（`/` 绝对、
   *  `~` 家目录写法、`file://` 本地 URI）渲染为打开文件查看抽屉的链接，其余
   *  链接维持默认 `<a>` 行为；不传（用户消息、抽屉内文件预览）全部默认渲染。
   *  回调引用需保持稳定——本组件 memo，引用变化即整体重新解析重渲染。 */
  onFileLink?: (path: string) => void;
}

/** react-markdown code 元素的分流渲染（消息区与文件查看器共用，2026-11-06
    文件查看器 PREVIEW 接入同一套能力）：无语言类名 = 行内代码
    （inlineClassName 是调用方的样式钩子，块级无语言代码也落到这里、由调用方
    的 pre 容器规则归一）；```mermaid``` → MermaidDiagram（懒加载，失败回退
    原文代码块）；其余语言围栏 → highlight.js token HTML。返回的 code 由
    调用方的 pre / 容器样式排版。 */
export function renderCodeElement(
  className: string | undefined,
  children: unknown,
  inlineClassName?: string,
): ReactNode {
  const raw = String(children ?? "");
  const match = /language-([\w-]+)/.exec(className ?? "");
  if (!match) {
    return <code className={inlineClassName}>{raw}</code>;
  }
  const fence = match[1].toLowerCase();
  if (fence === "mermaid") {
    return <MermaidDiagram code={raw.replace(/\n$/, "")} />;
  }
  const language = FENCE_ALIASES[fence] ?? fence;
  return <code dangerouslySetInnerHTML={{ __html: highlightCode(raw, language) }} />;
}

/** memo 隔离（2026-11-09 Issue #86 性能项）：props 是原始值，text 不变就跳过
 *  重渲染——react-markdown 每次重渲染都会全量重新解析文本、重建元素树，是
 *  时间线流式增量的最贵隐藏成本之一。上层（行组件）已按引用隔离，这一层是保护
 *  性补充，也覆盖行级 memo 未触及的调用路径。 */
export const Markdown = memo(function Markdown({ text, trailingCursor = false, onFileLink }: MarkdownProps) {
  return (
    <div className={`${styles.body} ${trailingCursor ? styles.cursorTrailing : ""}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        // file:// 本地链接放行（Issue #232：文件链接判定需要原始 href；默认
        // 清洗只留 http(s) 等协议，file:// 会被清成空串）。其余 URL 仍走
        // react-markdown 默认的安全清洗
        urlTransform={(url) => (url.startsWith("file://") ? url : defaultUrlTransform(url))}
        components={{
          pre({ children }) {
            return <HorizontalScroll className={styles.codeBlock}>{children}</HorizontalScroll>;
          },
          // Wide tables get the same treatment as code blocks: local
          // horizontal scrolling (overlay scrollbar) without widening the
          // message body (a 20-column table once gave the main message
          // viewport a horizontal scroll range and moved the whole column,
          // Issue #277 item 8, 2026-11-20)
          table({ children }) {
            return (
              <HorizontalScroll className={styles.tableScroll}>
                <table>{children}</table>
              </HorizontalScroll>
            );
          },
          code({ className, children }) {
            return renderCodeElement(className, children, styles.inlineCode);
          },
          // Issue #232：指向服务器文件的链接改开文件查看抽屉（不写 href，避免
          // 浏览器按同源相对路径跳 404）；判定与过滤见 lib/filePaths。键盘可达
          // （role=button + Enter/Space），与 toolFileLink 同一交互口径。
          a({ href, children }) {
            const path = onFileLink ? filePathFromHref(href) : null;
            if (path !== null) {
              return (
                <a
                  className={styles.fileLink}
                  role="button"
                  tabIndex={0}
                  onClick={() => onFileLink?.(path)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      onFileLink?.(path);
                    }
                  }}
                >
                  {children}
                </a>
              );
            }
            return <a href={href}>{children}</a>;
          },
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
});
