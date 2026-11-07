// 图标集：内联 SVG，颜色 currentColor 随 accent 变化。
// 图形来自 lucide（ISC 协议，与本项目场景兼容），与设计稿使用的图标一致
// （Penpot conductor-web 文件的 icon 节点全部引用 lucide 库）。
// 用 <Icon name="chevron-down" size={11} /> 调用，尺寸默认 16（S0.3 图标按钮规范）。

import type { ReactNode } from "react";

const Activity = (
  <>
    <path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2" />
  </>
);

const ArrowDown = (
  <>
    <path d="M12 5v14" /> <path d="m19 12-7 7-7-7" />
  </>
);

const ArrowLeft = (
  <>
    <path d="m12 19-7-7 7-7" /> <path d="M19 12H5" />
  </>
);

const ArrowRight = (
  <>
    <path d="M5 12h14" /> <path d="m12 5 7 7-7 7" />
  </>
);

const Bot = (
  <>
    <path d="M12 8V4H8" /> <rect width="16" height="12" x="4" y="8" rx="2" /> <path d="M2 14h2" /> <path d="M20 14h2" /> <path d="M15 13v2" /> <path d="M9 13v2" />
  </>
);

const Check = (
  <>
    <path d="M20 6 9 17l-5-5" />
  </>
);

const ChevronDown = (
  <>
    <path d="m6 9 6 6 6-6" />
  </>
);

const ChevronRight = (
  <>
    <path d="m9 18 6-6-6-6" />
  </>
);

const ChevronUp = (
  <>
    <path d="m18 15-6-6-6 6" />
  </>
);

const ChevronsLeft = (
  <>
    <path d="m11 17-5-5 5-5" /> <path d="m18 17-5-5 5-5" />
  </>
);

const ChevronsRight = (
  <>
    <path d="m6 17 5-5-5-5" /> <path d="m13 17 5-5-5-5" />
  </>
);

const Copy = (
  <>
    <rect width="14" height="14" x="8" y="8" rx="2" ry="2" /> <path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />
  </>
);

const Database = (
  <>
    <ellipse cx="12" cy="5" rx="9" ry="3" /> <path d="M3 5V19A9 3 0 0 0 21 19V5" /> <path d="M3 12A9 3 0 0 0 21 12" />
  </>
);

const Download = (
  <>
    <path d="M12 15V3" /> <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /> <path d="m7 10 5 5 5-5" />
  </>
);

const Ellipsis = (
  <>
    <circle cx="12" cy="12" r="1" /> <circle cx="19" cy="12" r="1" /> <circle cx="5" cy="12" r="1" />
  </>
);

const Eye = (
  <>
    <path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0" /> <circle cx="12" cy="12" r="3" />
  </>
);

const FileDiff = (
  <>
    <path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" /> <path d="M9 10h6" /> <path d="M12 13V7" /> <path d="M9 17h6" />
  </>
);

const FileText = (
  <>
    <path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" /> <path d="M14 2v4a2 2 0 0 0 2 2h4" /> <path d="M10 9H8" /> <path d="M16 13H8" /> <path d="M16 17H8" />
  </>
);

const Folder = (
  <>
    <path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z" />
  </>
);

const FolderOpen = (
  <>
    <path d="m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2" />
  </>
);

const Funnel = (
  <>
    <path d="M10 20a1 1 0 0 0 .553.895l2 1A1 1 0 0 0 14 21v-7a2 2 0 0 1 .517-1.341L21.74 4.67A1 1 0 0 0 21 3H3a1 1 0 0 0-.742 1.67l7.225 7.989A2 2 0 0 1 10 14z" />
  </>
);

const GripVertical = (
  <>
    <circle cx="9" cy="12" r="1" /> <circle cx="9" cy="5" r="1" /> <circle cx="9" cy="19" r="1" /> <circle cx="15" cy="12" r="1" /> <circle cx="15" cy="5" r="1" /> <circle cx="15" cy="19" r="1" />
  </>
);

const Hand = (
  <>
    <path d="M18 11V6a2 2 0 0 0-2-2a2 2 0 0 0-2 2" /> <path d="M14 10V4a2 2 0 0 0-2-2a2 2 0 0 0-2 2v2" /> <path d="M10 10.5V6a2 2 0 0 0-2-2a2 2 0 0 0-2 2v8" /> <path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15" />
  </>
);

// 图标说明：info（设置导航 ABOUT 项）与 chart-column（设置导航 STATISTICS 项）
// 是走查批 G13/G18 新增的导航图标（lucide 同名图形，2026-11-01）。
const Info = (
  <>
    <circle cx="12" cy="12" r="10" /> <path d="M12 16v-4" /> <path d="M12 8h.01" />
  </>
);

const ChartColumn = (
  <>
    <path d="M3 3v16a2 2 0 0 0 2 2h16" /> <path d="M18 17V9" /> <path d="M13 17V5" /> <path d="M8 17v-3" />
  </>
);

const Blocks = (
  <>
    <rect x="3" y="3" width="7" height="7" rx="1" /> <rect x="14" y="3" width="7" height="7" rx="1" />{" "}
    <rect x="3" y="14" width="7" height="7" rx="1" /> <path d="M17.5 14.5v6" /> <path d="M14.5 17.5h6" />
  </>
);

const Maximize = (
  <>
    <path d="M8 3H5a2 2 0 0 0-2 2v3" /> <path d="M21 8V5a2 2 0 0 0-2-2h-3" /> <path d="M3 16v3a2 2 0 0 0 2 2h3" /> <path d="M16 21h3a2 2 0 0 0 2-2v-3" />
  </>
);

const Mic = (
  <>
    <path d="M12 19v3" /> <path d="M19 10v2a7 7 0 0 1-14 0v-2" /> <rect x="9" y="2" width="6" height="13" rx="3" />
  </>
);

const Minus = (
  <>
    <path d="M5 12h14" />
  </>
);

const Palette = (
  <>
    <path d="M12 22a1 1 0 0 1 0-20 10 9 0 0 1 10 9 5 5 0 0 1-5 5h-2.25a1.75 1.75 0 0 0-1.4 2.8l.3.4a1.75 1.75 0 0 1-1.4 2.8z" /> <circle cx="13.5" cy="6.5" r=".5" fill="currentColor" /> <circle cx="17.5" cy="10.5" r=".5" fill="currentColor" /> <circle cx="6.5" cy="12.5" r=".5" fill="currentColor" /> <circle cx="8.5" cy="7.5" r=".5" fill="currentColor" />
  </>
);

const PanelRightClose = (
  <>
    <rect width="18" height="18" x="3" y="3" rx="2" /> <path d="M15 3v18" /> <path d="m8 9 3 3-3 3" />
  </>
);

const PanelRightOpen = (
  <>
    <rect width="18" height="18" x="3" y="3" rx="2" /> <path d="M15 3v18" /> <path d="m10 15-3-3 3-3" />
  </>
);

const Paperclip = (
  <>
    <path d="m16 6-8.414 8.586a2 2 0 0 0 2.829 2.829l8.414-8.586a4 4 0 1 0-5.657-5.657l-8.379 8.551a6 6 0 1 0 8.485 8.485l8.379-8.551" />
  </>
);

const Pencil = (
  <>
    <path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z" /> <path d="m15 5 4 4" />
  </>
);

const PenLine = (
  <>
    <path d="M12 20h9" /> <path d="M16.376 3.622a1 1 0 0 1 3.002 3.002L7.368 18.635a2 2 0 0 1-.855.506l-2.872.838a.5.5 0 0 1-.62-.62l.838-2.872a2 2 0 0 1 .506-.854z" />
  </>
);

const Play = (
  <>
    <polygon points="6 3 20 12 6 21 6 3" />
  </>
);

const Plug = (
  <>
    <path d="M12 22v-5" /> <path d="M9 8V2" /> <path d="M15 8V2" /> <path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z" />
  </>
);

const Plus = (
  <>
    <path d="M5 12h14" /> <path d="M12 5v14" />
  </>
);

const RefreshCw = (
  <>
    <path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8" /> <path d="M21 3v5h-5" /> <path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16" /> <path d="M8 16H3v5" />
  </>
);

const Save = (
  <>
    <path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z" /> <path d="M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7" /> <path d="M7 3v4a1 1 0 0 0 1 1h7" />
  </>
);

const Search = (
  <>
    <path d="m21 21-4.34-4.34" /> <circle cx="11" cy="11" r="8" />
  </>
);

const SendHorizontal = (
  <>
    <path d="M3.714 3.048a.498.498 0 0 0-.683.627l2.843 7.627a2 2 0 0 1 0 1.396l-2.842 7.627a.498.498 0 0 0 .682.627l18-8.5a.5.5 0 0 0 0-.904z" /> <path d="M6 12h16" />
  </>
);

const Server = (
  <>
    <rect width="20" height="8" x="2" y="2" rx="2" ry="2" /> <rect width="20" height="8" x="2" y="14" rx="2" ry="2" /> <line x1="6" x2="6.01" y1="6" y2="6" /> <line x1="6" x2="6.01" y1="18" y2="18" />
  </>
);

const Settings = (
  <>
    <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" /> <circle cx="12" cy="12" r="3" />
  </>
);

const Sparkles = (
  <>
    <path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z" /> <path d="M20 3v4" /> <path d="M22 5h-4" /> <path d="M4 17v2" /> <path d="M5 18H3" />
  </>
);

const Square = (
  <>
    <rect width="18" height="18" x="3" y="3" rx="2" />
  </>
);

const Terminal = (
  <>
    <path d="M12 19h8" /> <path d="m4 17 6-6-6-6" />
  </>
);

const Trash2 = (
  <>
    <path d="M3 6h18" /> <path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6" /> <path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2" /> <line x1="10" x2="10" y1="11" y2="17" /> <line x1="14" x2="14" y1="11" y2="17" />
  </>
);

const UserCheck = (
  <>
    <path d="m16 11 2 2 4-4" /> <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /> <circle cx="9" cy="7" r="4" />
  </>
);

const Workflow = (
  <>
    <rect width="8" height="8" x="3" y="3" rx="2" /> <path d="M7 11v4a2 2 0 0 0 2 2h4" /> <rect width="8" height="8" x="13" y="13" rx="2" />
  </>
);

const X = (
  <>
    <path d="M18 6 6 18" /> <path d="m6 6 12 12" />
  </>
);

export const ICON_NAMES = ["activity", "arrow-down", "arrow-left", "arrow-right", "blocks", "bot", "chart-column", "check", "chevron-down", "chevron-right", "chevron-up", "chevrons-left", "chevrons-right", "copy", "database", "download", "ellipsis", "eye", "file-diff", "file-text", "folder", "folder-open", "funnel", "grip-vertical", "hand", "info", "maximize", "mic", "minus", "palette", "panel-right-close", "panel-right-open", "paperclip", "pencil", "pen-line", "play", "plug", "plus", "refresh-cw", "save", "search", "send-horizontal", "server", "settings", "sparkles", "square", "terminal", "trash-2", "user-check", "workflow", "x"] as const;
export type IconName = (typeof ICON_NAMES)[number];

const PATHS: Record<IconName, ReactNode> = {
  "activity": Activity,
  "arrow-down": ArrowDown,
  "arrow-left": ArrowLeft,
  "arrow-right": ArrowRight,
  "bot": Bot,
  "check": Check,
  "chevron-down": ChevronDown,
  "chevron-right": ChevronRight,
  "chevron-up": ChevronUp,
  "chevrons-left": ChevronsLeft,
  "chevrons-right": ChevronsRight,
  "copy": Copy,
  "database": Database,
  "download": Download,
  "ellipsis": Ellipsis,
  "eye": Eye,
  "file-diff": FileDiff,
  "file-text": FileText,
  "folder": Folder,
  "folder-open": FolderOpen,
  "funnel": Funnel,
  "grip-vertical": GripVertical,
  "hand": Hand,
  "info": Info,
  "blocks": Blocks,
  "chart-column": ChartColumn,
  "maximize": Maximize,
  "mic": Mic,
  "minus": Minus,
  "palette": Palette,
  "panel-right-close": PanelRightClose,
  "panel-right-open": PanelRightOpen,
  "paperclip": Paperclip,
  "pencil": Pencil,
  "pen-line": PenLine,
  "play": Play,
  "plug": Plug,
  "plus": Plus,
  "refresh-cw": RefreshCw,
  "save": Save,
  "search": Search,
  "send-horizontal": SendHorizontal,
  "server": Server,
  "settings": Settings,
  "sparkles": Sparkles,
  "square": Square,
  "terminal": Terminal,
  "trash-2": Trash2,
  "user-check": UserCheck,
  "workflow": Workflow,
  "x": X,
};


export function Icon({ name, size = 16, className }: { name: IconName; size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      {PATHS[name]}
    </svg>
  );
}
