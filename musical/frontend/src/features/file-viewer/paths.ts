// 文件查看抽屉的路径展示小工具。

/**
 * 长路径缩短显示（Issue #40）：绝对路径超过两节时只保留最后两节，前面用 …/ 省略。
 * 标题 chip 宽度有限，完整路径只会截成一串 "…/.oper" 看不出目录名。
 */
export function shortenPath(path: string): string {
  const parts = path.split("/").filter(Boolean);
  if (parts.length <= 2) {
    return path;
  }
  return `…/${parts.slice(-2).join("/")}`;
}
