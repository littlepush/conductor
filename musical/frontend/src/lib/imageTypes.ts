




const IMAGE_MIME_TYPES: Record<string, string> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  gif: "image/gif",
  webp: "image/webp",
  bmp: "image/bmp",
  ico: "image/x-icon",
  avif: "image/avif",
  svg: "image/svg+xml",
};


function baseName(path: string): string {
  const index = path.lastIndexOf("/");
  return index >= 0 ? path.slice(index + 1) : path;
}


export function isImageName(name: string): boolean {
  const dot = baseName(name).lastIndexOf(".");
  if (dot <= 0 || dot === baseName(name).length - 1) {
    return false;
  }
  return baseName(name).slice(dot + 1).toLowerCase() in IMAGE_MIME_TYPES;
}


export function mimeForImageName(name: string): string | null {
  const dot = baseName(name).lastIndexOf(".");
  if (dot <= 0 || dot === baseName(name).length - 1) {
    return null;
  }
  return IMAGE_MIME_TYPES[baseName(name).slice(dot + 1).toLowerCase()] ?? null;
}
