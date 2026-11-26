









//







import { memo } from "react";
import type { ReactNode } from "react";
import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";

import { filePathFromHref } from "../lib/filePaths";
import { highlightCode } from "../lib/highlight";
import { HorizontalScroll } from "./HorizontalScroll";
import { MermaidDiagram } from "./MermaidDiagram";
import styles from "./Markdown.module.css";


import "../features/file-viewer/hljs-theme.css";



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

  trailingCursor?: boolean;




  onFileLink?: (path: string) => void;
}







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





export const Markdown = memo(function Markdown({ text, trailingCursor = false, onFileLink }: MarkdownProps) {
  return (
    <div className={`${styles.body} ${trailingCursor ? styles.cursorTrailing : ""}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}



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
