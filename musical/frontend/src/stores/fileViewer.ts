




import { create } from "zustand";

import { splitViewerRoot } from "../lib/filePaths";


export interface FileViewerDiff {
  toolCallId: string;

  text: string;
}





export interface PathTarget {
  kind: "path";
  serverId: string;
  sessionId: string | null;

  path: string;

  workdir: string;

  diff: FileViewerDiff | null;
}



export interface ArtifactTarget {
  kind: "artifact";
  serverId: string;
  sessionId: string;
  name: string;
  content: string;
  workdir: string;
}




export interface AttachmentTarget {
  kind: "attachment";
  serverId: string;
  sessionId: string;
  name: string;
}

export type FileViewerTarget = PathTarget | ArtifactTarget | AttachmentTarget;





export function makePathTarget(
  absolutePath: string,
  workdir: string,
  base: { serverId: string; sessionId: string | null },
  diff: FileViewerDiff | null = null,
): PathTarget {
  const { inside, root, rel } = splitViewerRoot(absolutePath, workdir);
  return {
    kind: "path",
    serverId: base.serverId,
    sessionId: inside ? base.sessionId : null,
    path: rel,
    workdir: inside ? workdir : root,
    diff,
  };
}

interface FileViewerState {
  target: FileViewerTarget | null;
  open: (target: FileViewerTarget) => void;
  close: () => void;
}

export const useFileViewerStore = create<FileViewerState>((set) => ({
  target: null,
  open: (target) => set({ target }),
  close: () => set({ target: null }),
}));
