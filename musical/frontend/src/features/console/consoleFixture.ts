





import type { MetadataEnvelope, QueueItem, SessionItem, Template, FsListResponse, FsContentResponse } from "../../lib/api/types";
import type { FixtureHealth } from "../settings/hooks";
import type { Draft } from "../../stores/draft";
import type { TurnTimeline } from "./timeline/model";


export interface InspectorFixtureData {

  status: { label: string; tone: "ok" | "warn" | "err" | "dim" };
  turnId: string;
  template: string;
  started: string;
  duration: string;

  usage: { input: number; output: number } | null;
}

export interface ConsoleFixture {
  health: Record<string, FixtureHealth>;
  sessionsByServer: Record<string, SessionItem[]>;
  metadata: MetadataEnvelope;
  templates: Template[];
  draft: Draft | null;
  inspector: InspectorFixtureData | null;




  draftTemplateChip: string | null;

  composerPlaceholder: string | null;

  timeline: TimelineFixtureData | null;

  fileViewer: FileViewerFixtureData | null;


  terminal: TerminalFixtureData | null;

  toast: string | null;
}



export interface FileViewerFixtureData {

  path: string;

  workdir: string;

  chip: string;

  tree: Record<string, FsListResponse>;

  contents: Record<string, FsContentResponse>;


  blobs?: Record<string, string>;
}


export interface TerminalSegment {
  text: string;
  tone: "accent" | "info" | "err" | "primary" | "secondary" | "dim";
}

export interface TerminalFixtureData {

  label: string;

  serverChip: string;

  lines: TerminalSegment[][];
}


export interface TimelineFixtureData {

  sessionId: string;
  turns: TurnTimeline[];
  queue: QueueItem[];

  now: string | null;

  hints?: Partial<import("./timeline/store").UiHints>;
}
