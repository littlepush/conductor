

//








//











//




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


const DRAWER_WIDTH_DEFAULT = 720;
const DRAWER_WIDTH_MIN = 480;
const DRAWER_WIDTH_MAX = 1100;


function loadDrawerWidth(): number {
  const stored = readJson<number>(FILE_VIEWER_WIDTH_KEY, DRAWER_WIDTH_DEFAULT);
  if (typeof stored !== "number" || !Number.isFinite(stored)) {
    return DRAWER_WIDTH_DEFAULT;
  }
  return Math.min(DRAWER_WIDTH_MAX, Math.max(DRAWER_WIDTH_MIN, Math.round(stored)));
}


export function formatSize(size: number): string {
  if (size >= 1024) {
    return `${(size / 1024).toFixed(1)} kB`;
  }
  return `${size} B`;
}


function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "path_outside_workdir") {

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


function baseName(path: string): string {
  const index = path.lastIndexOf("/");
  return index >= 0 ? path.slice(index + 1) : path;
}

function isMarkdownName(name: string): boolean {
  return languageForFile(name) === "markdown";
}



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



interface TreeDirProps {
  serverId: string;
  sessionId: string | null;

  workdir: string;

  dirPath: string;

  depth: number;
  selectedPath: string | null;
  onSelectFile: (path: string) => void;
  fixtureFs: ConsoleFixture["fileViewer"];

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




  const normalized = useMemo(() => content.replace(/\r\n?/g, "\n"), [content]);
  const highlighted = useMemo(() => highlightCode(normalized, language), [normalized, language]);
  const lineCount = normalized.split("\n").length;
  return (
    <ScrollViewport className={styles.codeScrollHost}>
      <div className={styles.codeScroll}>
        <pre className={styles.codeGutter} aria-hidden>
          {Array.from({ length: lineCount }, (_, index) => index + 1).join("\n")}
        </pre>
        {}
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

  diffText: string | null;

  title?: string;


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

  const mode = modeOverride ?? (isMarkdown ? "preview" : "source");




  const imageServer = useServersStore((s) =>
    imageContext ? (s.servers.find((item) => item.id === imageContext.serverId) ?? null) : null,
  );
  const imageQuery = useQuery({
    queryKey: ["fs-raw", imageContext?.serverId, imageContext?.sessionId, imageContext?.path],
    enabled: isImage && imageContext !== null && imageContext.fixtureUrl === null && imageServer !== null,
    retry: false,
    queryFn: () => {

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
    ? []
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
        {
}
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


function saveBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  URL.revokeObjectURL(url);
}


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



interface DrawerBodyProps {
  target: PathTarget | ArtifactTarget | AttachmentTarget;
  serverName: string;
  fixtureFs: ConsoleFixture["fileViewer"];
}




function AttachmentView({ target }: { target: AttachmentTarget }) {
  const server = useServersStore((s) => s.servers.find((item) => item.id === target.serverId) ?? null);
  const query = useQuery({
    queryKey: ["attachment", target.serverId, target.sessionId, target.name],
    enabled: server !== null,
    retry: false,
    queryFn: () => getAttachmentBlob(server as NonNullable<typeof server>, target.sessionId, target.name),
  });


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


export function DrawerBody({ target, serverName, fixtureFs }: DrawerBodyProps) {

  const [selectedPath, setSelectedPath] = useState(target.kind === "path" ? target.path : null);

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
        {}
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
      {}
      <DrawerBody
        key={`${target.kind}:${target.kind === "path" ? target.path : target.name}:${target.sessionId}`}
        target={target}
        serverName={server?.name ?? target.serverId}
        fixtureFs={fixtureFs}
      />
    </Drawer>
  );
}
