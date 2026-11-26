// Restore the Python package file after Vite clears the build directory.
//
// The build output directory is also a Python package. Vite uses
// emptyOutDir=true, so every build removes __init__.py. Copy the tracked
// template back after each build so repeated builds produce the same result.
//
// npm run build invokes this script automatically.

import { copyFileSync, existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const templatePath = resolve(frontendRoot, "src/python-template/__init__.py");
const targetPath = resolve(frontendRoot, "../src/conductor/musical/__init__.py");

if (!existsSync(templatePath)) {
  console.error(`postbuild: template file does not exist: ${templatePath}`);
  process.exit(1);
}

copyFileSync(templatePath, targetPath);
console.log(`postbuild: restored ${targetPath} from the template`);
