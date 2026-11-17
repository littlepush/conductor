// S2.6 / S2.8 文件查看抽屉（design-spec §一.5 + §二：顶层右侧全高抽屉、宽 720、
// scrim-soft 背板；Explorer 目录树 + 内容区；只读）。
//
// 数据来源（podium api.md §13，只读）：
// - 列目录 GET …/fs?path=          → Explorer 树（目录在前、同类型按名排序；
//   单层 2000 条截断置 truncated）
// - 读内容 GET …/fs/content?path=  → 内容区（2 MiB 截断置 truncated 不报错；
//   前 8 KiB 含 NUL 判 binary，content 为 null 不预览）
// - 根外文件同样进抽屉（Issue #232，§13.4）：入口以文件所在目录为浏览根
//   （makePathTarget），sessionId=null 走 §13.6 workdir 级端点取数，形态
//   与空白草稿态一致；越出浏览根的相对路径仍 400 path_outside_workdir
//
// 形态（design-spec §语法高亮）：
// - md 文件 = PREVIEW / SOURCE 双模式；PREVIEW = react-markdown + remark-gfm
//   （2026-11-06 用户反馈：表格塌成竖线原文——表格是 GFM 扩展语法，裸
//   react-markdown 不渲染），代码围栏走消息区同一套分流（renderCodeElement：
//   ```mermaid``` → 图渲染、语言围栏 → highlight.js），排版仍是抽屉自己的
//   .markdown 规则（S2.8 像素基线口径，不动）
// - code 文件 = SOURCE / DIFF；DIFF 仅编辑类 tool_call 进入时有数据，否则禁用
// - 图片文件（扩展名白名单）= 图片预览：content 端点对二进制一律 content=null，
//   字节走 fs/raw 端点（api.md §13.7）取 blob 渲染 <img>（2026-11-06 用户
//   反馈：图片文件原先只能看到 "binary file — preview unavailable"）
// - 语法高亮 token 类映射皮肤变量（hljs-theme.css），三皮肤联动
//
// fixture 态（?fixture=s2-6 / s2-8 / s2-9）：fs 数据全部来自 fixture（假服务器
// 没有文件系统），抽屉的打开种子由 SessionConsolePage 完成；图片用 blobs 里的
// dataURL 直接渲染（fixture 态不发请求）。

import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { renderCodeElement } from "../../components/Markdown";
import { Drawer } from "../../components/Drawer";
import { HorizontalScroll } from "../../components/HorizontalScroll";
import { Icon } from "../../components/icons";
import { ScrollViewport } from "../../components/ScrollViewport";
import { showToast } from "../../components/toastStore";
import {
  listFs,
  listWorkdirFs,
  readFsContent,
  readFsRawBlob,
  createFsDownloadUrl,
  createWorkdirFsDownloadUrl,
  readWorkdirFsContent,
  readWorkdirFsRawBlob,
} from "../../lib/api/fs";
import { isImageName } from "../../lib/imageTypes";
import { getAttachmentBlob } from "../../lib/api/uploads";
import { ApiError } from "../../lib/api/request";
import { FILE_VIEWER_WIDTH_KEY } from "../../lib/storage/keys";
import { readJson, writeJson } from "../../lib/storage/json";
import type { FsListResponse } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { highlightCode, languageForFile } from "../../lib/highlight";
import {
  useFileViewerStore,
  type ArtifactTarget,
  type AttachmentTarget,
  type PathTarget,
} from "../../stores/fileViewer";
import { useServersStore } from "../../stores/servers";
import type { ConsoleFixture } from "../console/consoleFixture";
import { parseUnifiedDiff } from "./diff";
import "./hljs-theme.css";
import styles from "./FileViewerDrawer.module.css";

/** 抽屉宽度边界：默认定稿值 720；拖拽放大 / 缩小的上下限（px）。 */
const DRAWER_WIDTH_DEFAULT = 720;
const DRAWER_WIDTH_MIN = 480;
const DRAWER_WIDTH_MAX = 1100;

/** 从本地存储读抽屉宽度记忆（坏数据 / 越界回落默认值）。 */
function loadDrawerWidth(): number {
  const stored = readJson<number>(FILE_VIEWER_WIDTH_KEY, DRAWER_WIDTH_DEFAULT);
  if (typeof stored !== "number" || !Number.isFinite(stored)) {
    return DRAWER_WIDTH_DEFAULT;
  }
  return Math.min(DRAWER_WIDTH_MAX, Math.max(DRAWER_WIDTH_MIN, Math.round(stored)));
}

/** 字节数 → 设计稿口径（"4.1 kB" / "348 B"，1024 底、一位小数、小写 k）。 */
export function formatSize(size: number): string {
  if (size >= 1024) {
    return `${(size / 1024).toFixed(1)} kB`;
  }
  return `${size} B`;
}

/** ApiError → 内容区错误态文案（§13.3/§13.4 口径）。 */
function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "path_outside_workdir") {
      // Issue #232 起浏览根可以是根外文件的所在目录（不再只会话 workdir），按根表述
      return "path outside the browse root — only files inside the root directory are viewable";
    }
    if (error.code === "not_found") {
      return "file not found";
    }
    if (error.code === "forbidden") {
      return "permission denied";
    }
    return error.message;
  }
  return "failed to load";
}

/** 路径最后一节（posix 口径）。 */
function baseName(path: string): string {
  const index = path.lastIndexOf("/");
  return index >= 0 ? path.slice(index + 1) : path;
}

function isMarkdownName(name: string): boolean {
  return languageForFile(name) === "markdown";
}

/** 单目录取数：fixture 态读固定数据；真实态每目录一个 REST query。
 *  sessionId 为 null（空白草稿态）按 workdir 走 /api/fs/browse（§13.6）。 */
function useFsListing(
  serverId: string,
  sessionId: string | null,
  workdir: string,
  dirPath: string,
  enabled: boolean,
  fixtureFs: ConsoleFixture["fileViewer"],
) {
  const server = useServersStore((s) => s.servers.find((item) => item.id === serverId) ?? null);
  const query = useQuery({
    queryKey: ["fs", serverId, sessionId, dirPath],
    // fixture 态不发起请求；目录未展开也不请求（懒加载）
    enabled: enabled && fixtureFs === null && server !== null,
    retry: false,
    queryFn: () =>
      sessionId !== null
        ? listFs(server as NonNullable<typeof server>, sessionId, dirPath)
        : listWorkdirFs(server as NonNullable<typeof server>, workdir, dirPath),
  });
  if (fixtureFs) {
    return {
      listing: (dirPath in fixtureFs.tree ? fixtureFs.tree[dirPath] : null) as FsListResponse | null,
      failed: !(dirPath in fixtureFs.tree),
    };
  }
  return { listing: query.data ?? null, failed: query.isError };
}

/** 单文件内容取数：fixture 态读固定数据；真实态走 fs/content（会话级）或
 *  /api/fs/content（workdir 级，空白草稿态）。 */
function useFsContent(
  serverId: string,
  sessionId: string | null,
  workdir: string,
  path: string | null,
  fixtureFs: ConsoleFixture["fileViewer"],
) {
  const server = useServersStore((s) => s.servers.find((item) => item.id === serverId) ?? null);
  const query = useQuery({
    queryKey: ["fs-content", serverId, sessionId, path],
    enabled: path !== null && fixtureFs === null && server !== null,
    retry: false,
    queryFn: () =>
      sessionId !== null
        ? readFsContent(server as NonNullable<typeof server>, sessionId, path as string)
        : readWorkdirFsContent(server as NonNullable<typeof server>, workdir, path as string),
  });
  if (fixtureFs) {
    const payload = path !== null && path in fixtureFs.contents ? fixtureFs.contents[path] : null;
    return {
      payload,
      loading: false,
      error: payload ? null : new ApiError(404, "not_found", "file not found"),
    };
  }
  return { payload: query.data ?? null, loading: query.isLoading, error: query.error };
}

// ---------- Explorer 目录树 ----------

interface TreeDirProps {
  serverId: string;
  sessionId: string | null;
  /** 根目录（会话 workdir 或草稿 workdir，workdir 级取数用） */
  workdir: string;
  /** 相对根目录路径（根为 ""） */
  dirPath: string;
  /** 根节点的渲染深度（根的子项从 0 层缩进起） */
  depth: number;
  selectedPath: string | null;
  onSelectFile: (path: string) => void;
  fixtureFs: ConsoleFixture["fileViewer"];
  /** 初始展开的目录集合（选中文件所在路径的祖先链，定稿图形态） */
  defaultExpanded: Set<string>;
}

function TreeDir({ serverId, sessionId, workdir, dirPath, depth, selectedPath, onSelectFile, fixtureFs, defaultExpanded }: TreeDirProps) {
  const [expanded, setExpanded] = useState(dirPath === "" || defaultExpanded.has(dirPath));
  const { listing, failed } = useFsListing(serverId, sessionId, workdir, dirPath, expanded, fixtureFs);

  return (
    <>
      {dirPath !== "" && (
        <button
          type="button"
          className={styles.treeRow}
          style={{ paddingLeft: 8 + depth * 16 }}
          onClick={() => setExpanded((value) => !value)}
        >
          <span className={styles.treeChevron}>
            <Icon name={expanded ? "chevron-down" : "chevron-right"} size={11} />
          </span>
          <span className={styles.treeIcon}>
            <Icon name={expanded ? "folder-open" : "folder"} size={13} />
          </span>
          <span className={styles.treeName}>{baseName(dirPath)}/</span>
        </button>
      )}
      {expanded && listing && (
        <>
          {listing.entries.map((entry) => {
            const childPath = dirPath ? `${dirPath}/${entry.name}` : entry.name;
            if (entry.type === "dir") {
              return (
                <TreeDir
                  key={childPath}
                  serverId={serverId}
                  sessionId={sessionId}
                  workdir={workdir}
                  dirPath={childPath}
                  depth={dirPath === "" ? depth : depth + 1}
                  selectedPath={selectedPath}
                  onSelectFile={onSelectFile}
                  fixtureFs={fixtureFs}
                  defaultExpanded={defaultExpanded}
                />
              );
            }
            const selected = selectedPath === childPath;
            return (
              <button
                key={childPath}
                type="button"
                className={`${styles.treeRow} ${selected ? styles.treeRowSelected : ""}`}
                style={{ paddingLeft: 8 + (dirPath === "" ? depth + 1 : depth + 1) * 16 }}
                onClick={() => onSelectFile(childPath)}
              >
                <span className={styles.treeChevron} />
                <span className={`${styles.treeIcon} ${selected ? styles.treeIconSelected : ""}`}>
                  <Icon name="file-text" size={13} />
                </span>
                <span className={`${styles.treeName} ${selected ? styles.treeNameSelected : ""}`}>{entry.name}</span>
              </button>
            );
          })}
          {failed && <div className={`${styles.treeNote} text-note`}>failed to load</div>}
          {listing.truncated && <div className={`${styles.treeNote} text-note`}>truncated · 2000 entries</div>}
        </>
      )}
    </>
  );
}

// ---------- 内容区 ----------

type ViewMode = "preview" | "source" | "diff";

interface ContentPayload {
  name: string;
  size: number;
  binary: boolean;
  encoding: string | null;
  lines: number;
  truncated: boolean;
  content: string | null;
}

function Notice({ children }: { children: React.ReactNode }) {
  return <div className={styles.notice}>{children}</div>;
}

/** md PREVIEW 的渲染体（export 供测试直接断言渲染形态）：remark-gfm 解析
    GFM 扩展（表格 / 删除线 / 任务列表 / 自动链接）；代码围栏走消息区同一套
    分流（renderCodeElement）；pre / table 不替换容器，只在外面包一层
    HorizontalScroll 承接横向滚动（覆盖式滑块、原生滚动条隐藏，Issue #222），
    块级排版仍由 .markdown 的 pre / pre code / table 规则接管（S2.8 基线
    口径，排版零改动）。 */
export function MarkdownPreview({ text }: { text: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        code({ className, children }) {
          return renderCodeElement(className, children);
        },
        pre({ children }) {
          return <HorizontalScroll><pre>{children}</pre></HorizontalScroll>;
        },
        table({ children }) {
          return <HorizontalScroll><table>{children}</table></HorizontalScroll>;
        },
      }}
    >
      {text}
    </ReactMarkdown>
  );
}

export function SourceView({ content, name }: { content: string; name: string }) {
  const language = languageForFile(name);
  // 断行形式归一（2026-11-05 用户反馈：行号数到中途消失、与实际行数对不上）：
  // 文件里混入裸 \r / \r\n 断行时，浏览器 pre 会把 \r 也当换行渲染，而
  // split("\n") 数不出来——行号槽按 \n 计数比正文渲染行数少，行号在文件
  // 中后段整体消失。归一后再计数 + 高亮，行号与正文行数口径恒一致。
  const normalized = useMemo(() => content.replace(/\r\n?/g, "\n"), [content]);
  const highlighted = useMemo(() => highlightCode(normalized, language), [normalized, language]);
  const lineCount = normalized.split("\n").length;
  return (
    <ScrollViewport className={styles.codeScrollHost}>
      <div className={styles.codeScroll}>
        <pre className={styles.codeGutter} aria-hidden>
          {Array.from({ length: lineCount }, (_, index) => index + 1).join("\n")}
        </pre>
        {/* hljs 输出的 HTML 由本进程生成（转义在 lib/highlight.ts 内完成），无注入面 */}
        <pre className={`${styles.codeBody} hljs`}>
          <code dangerouslySetInnerHTML={{ __html: highlighted }} />
        </pre>
      </div>
    </ScrollViewport>
  );
}

function DiffView({ diffText }: { diffText: string }) {
  const lines = useMemo(() => parseUnifiedDiff(diffText), [diffText]);
  return (
    <ScrollViewport className={styles.codeScrollHost}>
      <div className={styles.codeScroll}>
        <pre className={styles.diffBody}>
          {lines.map((line, index) => (
            <div key={index} className={`${styles.diffLine} ${styles[`diff-${line.kind}`]}`}>
              {line.text}
            </div>
          ))}
        </pre>
      </div>
    </ScrollViewport>
  );
}

interface ContentViewProps {
  payload: ContentPayload | null;
  loading: boolean;
  error: unknown;
  /** 编辑类 tool_call 携带的 diff；null = DIFF 页签禁用 */
  diffText: string | null;
  /** 头标题：fs 形态 = 相对路径（含目录），artifact 形态 = 产物名 */
  title?: string;
  /** 图片文件的取字节上下文（2026-11-06 图片预览；仅 path 形态给出）：
   *  fixtureUrl 非 null = fixture 态（dataURL 直接渲染，不发请求） */
  imageContext: {
    serverId: string;
    sessionId: string | null;
    workdir: string;
    path: string;
    fixtureUrl: string | null;
  } | null;
}

function ContentView({ payload, loading, error, diffText, title, imageContext }: ContentViewProps) {
  const isMarkdown = payload ? isMarkdownName(payload.name) : false;
  const isImage = payload ? isImageName(payload.name) : false;
  const [modeOverride, setMode] = useState<ViewMode | null>(null);
  // md 默认 PREVIEW（S2.8 定稿形态），code 默认 SOURCE
  const mode = modeOverride ?? (isMarkdown ? "preview" : "source");

  // 图片字节取数（真实态走 fs/raw，api.md §13.7；fixture 态不发请求直接用
  // dataURL）。objectURL 派生与回收同 AttachmentView 的口径：useMemo 派生，
  // 卸载 / 换文件的 effect 清理里 revoke。
  const imageServer = useServersStore((s) =>
    imageContext ? (s.servers.find((item) => item.id === imageContext.serverId) ?? null) : null,
  );
  const imageQuery = useQuery({
    queryKey: ["fs-raw", imageContext?.serverId, imageContext?.sessionId, imageContext?.path],
    enabled: isImage && imageContext !== null && imageContext.fixtureUrl === null && imageServer !== null,
    retry: false,
    queryFn: () => {
      // enabled 已保证非空，这里补上类型判断；sessionId = null（空白草稿态）按 workdir 走
      if (imageContext === null || imageServer === null) {
        throw new ApiError(400, "bad_request", "image fetch context missing");
      }
      const { sessionId, workdir, path } = imageContext;
      return sessionId !== null
        ? readFsRawBlob(imageServer, sessionId, path)
        : readWorkdirFsRawBlob(imageServer, workdir, path);
    },
  });
  const imageUrl = useMemo(() => {
    if (imageContext?.fixtureUrl) {
      return imageContext.fixtureUrl;
    }
    return imageQuery.data ? URL.createObjectURL(imageQuery.data) : null;
  }, [imageContext?.fixtureUrl, imageQuery.data]);
  useEffect(() => {
    if (!imageUrl || imageContext?.fixtureUrl) {
      return undefined;
    }
    return () => {
      URL.revokeObjectURL(imageUrl);
    };
  }, [imageUrl, imageContext?.fixtureUrl]);

  const tabs: { key: ViewMode; label: string; disabled?: boolean }[] = isImage
    ? [] // 图片没有 SOURCE / DIFF 形态（二进制无文本），页签组整个不渲染
    : isMarkdown
      ? [
          { key: "preview", label: "PREVIEW" },
          { key: "source", label: "SOURCE" },
        ]
      : [
          { key: "source", label: "SOURCE" },
          { key: "diff", label: "DIFF", disabled: !diffText },
        ];

  const copy = () => {
    if (payload?.content) {
      // 复制反馈统一走全局轻提示（右下角 "✓ copied"，Issue #22 定稿）
      void navigator.clipboard?.writeText(payload.content).then(() => showToast("copied")).catch(() => undefined);
    }
  };
  const [downloading, setDownloading] = useState(false);
  const download = async () => {
    if (downloading) return;
    setDownloading(true);
    try {
      if (imageContext?.fixtureUrl) {
        saveBlob(await dataUrlToBlob(imageContext.fixtureUrl), payload?.name ?? "file");
      } else if (imageContext) {
        if (!imageServer) throw new Error("Server unavailable");
        const { sessionId, workdir, path } = imageContext;
        const url = sessionId !== null
          ? await createFsDownloadUrl(imageServer, sessionId, path)
          : await createWorkdirFsDownloadUrl(imageServer, workdir, path);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = baseName(path);
        anchor.referrerPolicy = "no-referrer";
        document.body.append(anchor);
        anchor.click();
        anchor.remove();
      } else if (payload?.content != null) {
        saveBlob(new Blob([payload.content], { type: "application/octet-stream" }), payload.name);
      }
    } catch (error) {
      showToast(`Download failed: ${errorText(error)}`);
    } finally {
      setDownloading(false);
    }
  };

  return (
    <>
      <div className={styles.contentHeader}>
        <span className={styles.fileName}>{title ?? payload?.name ?? "…"}</span>
        {tabs.length > 0 && (
          <div className={styles.modeTabs} role="tablist">
            {tabs.map((tab) => (
              <button
                key={tab.key}
                type="button"
                role="tab"
                aria-selected={mode === tab.key}
                disabled={tab.disabled}
                className={`${styles.modeTab} ${mode === tab.key ? styles.modeTabActive : ""}`}
                onClick={() => setMode(tab.key)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        )}
        <div className={styles.contentActions}>
          <button
            type="button"
            className={styles.actionBtn}
            aria-label="Copy content"
            disabled={isImage}
            onClick={copy}
          >
            <Icon name="copy" size={13} />
          </button>
          <button type="button" className={styles.actionBtn} aria-label="Download file" disabled={downloading} onClick={() => void download()}>
            <Icon name="download" size={13} />
          </button>
        </div>
      </div>
      <div className={styles.meta}>
        {payload &&
          !error &&
          (isImage
            ? `${formatSize(payload.size)} · IMAGE · READ-ONLY`
            : `${payload.lines} lines · ${formatSize(payload.size)} · ${(payload.encoding ?? "unknown").toUpperCase()} · ${
                isMarkdown ? "MARKDOWN" : "READ-ONLY"
              }`)}
      </div>
      <div className={styles.viewport}>
        {loading && <div className={styles.stateNote}>loading…</div>}
        {Boolean(error) && !loading && <Notice>⚠ {errorText(error)}</Notice>}
        {payload?.binary && !isImage && (
          <Notice>⚠ binary file — preview unavailable (NUL bytes in first 8 KiB)</Notice>
        )}
        {payload?.truncated && !payload.binary && (
          <Notice>⚠ truncated at 2 MiB preview limit · showing first {payload.lines} lines</Notice>
        )}
        {payload?.content != null && !error && mode === "source" && (
          <SourceView content={payload.content} name={payload.name} />
        )}
        {payload?.content != null && !error && mode === "preview" && (
          <ScrollViewport className={styles.mdScrollHost}>
            <div className={styles.mdScroll}>
              <div className={styles.markdown}>
                <MarkdownPreview text={payload.content} />
              </div>
            </div>
          </ScrollViewport>
        )}
        {payload?.content != null && !error && mode === "diff" && diffText && <DiffView diffText={diffText} />}
        {/* 图片预览：等比缩放居中（复用附件预览的容器样式）；raw 取数失败给
            错误文案，与 content 端点同一套错误映射 */}
        {isImage && !loading && !error && payload != null && (
          <>
            {imageQuery.isError && !imageQuery.isLoading && <Notice>⚠ {errorText(imageQuery.error)}</Notice>}
            {imageQuery.isLoading && <div className={styles.stateNote}>loading…</div>}
            {imageUrl && !imageQuery.isError && (
              <div className={styles.attachPreviewHost}>
                <img className={styles.attachImage} src={imageUrl} alt={payload.name} />
              </div>
            )}
          </>
        )}
      </div>
    </>
  );
}

/** Blob → 触发浏览器下载（文本与图片共用的保存出口）。 */
function saveBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  URL.revokeObjectURL(url);
}

/** dataURL → Blob（fixture 态图片下载用；atob 解码不走 fetch）。 */
async function dataUrlToBlob(dataUrl: string): Promise<Blob> {
  const [head, base64 = ""] = dataUrl.split(",");
  const mime = /data:([^;]+)/.exec(head)?.[1] ?? "application/octet-stream";
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return new Blob([bytes], { type: mime });
}

// ---------- 抽屉主体 ----------

interface DrawerBodyProps {
  target: PathTarget | ArtifactTarget | AttachmentTarget;
  serverName: string;
  fixtureFs: ConsoleFixture["fileViewer"];
}

/** 附件预览（2026-11-04 用户反馈：消息里的图片附件要能点开预览）：字节走
    attachments 端点取回，blob objectURL 渲染（卸载 / 换目标时 revoke）。
    入口只在图片缩略图上，非图片回落给出说明文案。 */
function AttachmentView({ target }: { target: AttachmentTarget }) {
  const server = useServersStore((s) => s.servers.find((item) => item.id === target.serverId) ?? null);
  const query = useQuery({
    queryKey: ["attachment", target.serverId, target.sessionId, target.name],
    enabled: server !== null,
    retry: false,
    queryFn: () => getAttachmentBlob(server as NonNullable<typeof server>, target.sessionId, target.name),
  });
  // blob → objectURL 用 useMemo 派生（react-hooks/set-state-in-effect 禁止在
  // effect 里同步 setState）；回收在卸载 / 换目标的 effect 清理里做
  const url = useMemo(() => (query.data ? URL.createObjectURL(query.data) : null), [query.data]);
  useEffect(() => {
    return () => {
      if (url) {
        URL.revokeObjectURL(url);
      }
    };
  }, [url]);

  return (
    <div className={styles.content}>
      {query.isLoading && <div className={styles.stateNote}>loading…</div>}
      {query.isError && !query.isLoading && <Notice>⚠ {errorText(query.error)}</Notice>}
      {url && (
        <div className={styles.attachPreviewHost}>
          <img className={styles.attachImage} src={url} alt={target.name} />
        </div>
      )}
      {!url && !query.isLoading && !query.isError && (
        <Notice>⚠ binary attachment — only image attachments have a preview</Notice>
      )}
    </div>
  );
}

// mobile 全屏文件查看（M4）复用同一内容体，故 export
export function DrawerBody({ target, serverName, fixtureFs }: DrawerBodyProps) {
  // 当前选中的文件（path 形态可在树里换文件；artifact / attachment 形态固定不可换）
  const [selectedPath, setSelectedPath] = useState(target.kind === "path" ? target.path : null);
  // 选中文件的祖先目录链：初始展开（定稿图形态：src▾ conductor▾ routes▾）
  const defaultExpanded = useMemo(() => {
    const set = new Set<string>();
    if (target.kind === "path" && target.path) {
      const parts = target.path.split("/");
      for (let index = 1; index < parts.length; index += 1) {
        set.add(parts.slice(0, index).join("/"));
      }
    }
    return set;
  }, [target]);
  const { payload, loading, error } = useFsContent(
    target.serverId,
    target.kind === "path" ? target.sessionId : null,
    target.kind === "path" ? target.workdir : "",
    target.kind === "path" ? selectedPath : null,
    target.kind === "path" ? fixtureFs : null,
  );
  const diffText = target.kind === "path" && selectedPath === target.path ? (target.diff?.text ?? null) : null;

  // chip：头部空间足够，workdir 全路径展示（2026-11-05 用户反馈，取代
  // Issue #40 的缩短显示）；过长时由 .chip 的 max-width + text-overflow
  // 末尾省略，全路径在 title 悬停提示里保留。
  const chip =
    target.kind === "attachment"
      ? `${serverName} · ${target.name}`
      : fixtureFs && target.kind === "path"
        ? fixtureFs.chip
        : `${serverName} · ${target.workdir}`;

  return (
    <div className={styles.drawerBody}>
      <div className={styles.drawerHeader}>
        <span className={styles.drawerTitleIcon}>
          <Icon name={target.kind === "attachment" ? "paperclip" : "folder-open"} size={14} />
        </span>
        <span className={styles.drawerTitle}>{target.kind === "attachment" ? target.name : "FILES"}</span>
        <span className={styles.chip} title={chip}>
          {chip}
        </span>
        <div className={styles.headerSpacer} />
        {/* 关闭按钮贴抽屉右缘（基准图 X 墨缘右缘距视口右缘 5 物理 px） */}
        <button
          type="button"
          className={styles.closeBtn}
          aria-label="Close file viewer"
          onClick={() => useFileViewerStore.getState().close()}
        >
          ×
        </button>
      </div>
      <div className={styles.drawerMain}>
        {target.kind === "attachment" ? (
          <AttachmentView target={target} />
        ) : target.kind === "artifact" ? (
          <div className={styles.content}>
            <ContentView
              payload={{
                name: target.name,
                size: target.content.length,
                binary: false,
                encoding: "utf-8",
                lines: target.content.split("\n").length,
                truncated: false,
                content: target.content,
              }}
              loading={false}
              error={null}
              diffText={null}
              title={target.name}
              imageContext={null}
            />
          </div>
        ) : (
          <>
            <div className={styles.treePane} data-layout="file-tree">
              <div className={styles.treeRootName}>{baseName(target.workdir) || "workdir"}/</div>
              <ScrollViewport className={styles.treeScrollHost}>
                <div className={styles.treeScroll}>
                  <TreeDir
                    serverId={target.serverId}
                    sessionId={target.sessionId}
                    workdir={target.workdir}
                    dirPath=""
                    depth={0}
                    selectedPath={selectedPath}
                    onSelectFile={setSelectedPath}
                    fixtureFs={fixtureFs}
                    defaultExpanded={defaultExpanded}
                  />
                </div>
              </ScrollViewport>
            </div>
            <div className={styles.treeDivider} />
            <div className={styles.content}>
              <ContentView
                payload={payload}
                loading={loading}
                error={error}
                diffText={diffText}
                title={selectedPath ?? undefined}
                imageContext={
                  target.kind === "path" && selectedPath !== null
                    ? {
                        serverId: target.serverId,
                        sessionId: target.sessionId,
                        workdir: target.workdir,
                        path: selectedPath,
                        // fixture 态图片用 dataURL 直接渲染（假服务器没有文件系统）
                        fixtureUrl: fixtureFs?.blobs?.[selectedPath] ?? null,
                      }
                    : null
                }
              />
            </div>
          </>
        )}
      </div>
    </div>
  );
}

export function FileViewerDrawer() {
  const target = useFileViewerStore((s) => s.target);
  const close = useFileViewerStore((s) => s.close);
  const servers = useServersStore((s) => s.servers);
  const fx = useFixture<ConsoleFixture>();
  const fixtureFs = fx.kind === "on" ? (fx.data.fileViewer ?? null) : null;
  // 抽屉宽度（2026-11-03 用户反馈：左右拖动放大可视区域）：拖动即时生效，
  // 松手持久化（刷新 / 重启保留）；初始从本地存储读记忆值
  const [width, setWidth] = useState(loadDrawerWidth);

  const server = target ? (servers.find((item) => item.id === target.serverId) ?? null) : null;

  if (!target) {
    return null;
  }

  return (
    <Drawer
      open
      onClose={close}
      width={width}
      onWidthDrag={setWidth}
      onResizeEnd={() => writeJson(FILE_VIEWER_WIDTH_KEY, width)}
      minWidth={DRAWER_WIDTH_MIN}
      maxWidth={DRAWER_WIDTH_MAX}
    >
      {/* key = 目标签名：换目标时树展开态 / 页签态 / 选中文件整体复位 */}
      <DrawerBody
        key={`${target.kind}:${target.kind === "path" ? target.path : target.name}:${target.sessionId}`}
        target={target}
        serverName={server?.name ?? target.serverId}
        fixtureFs={fixtureFs}
      />
    </Drawer>
  );
}
