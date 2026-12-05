import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

const TEMPLATE_DIR = "/opt/template";
const SRC_IN_DIR = "/workspace/src_in";
const DIST_OUT_DIR = "/workspace/dist_out";
const WORK_DIR = "/tmp/work";
const TMP_DIST_DIR = "/tmp/dist";

const ALLOWED_INPUT_PATHS = new Set([
  "index.html",
  "src/App.tsx",
  "src/design-spec.json",
]);
const ALLOWED_OUTPUT_EXTENSIONS = new Set([
  ".html",
  ".js",
  ".css",
  ".json",
  ".txt",
  ".woff2",
  ".png",
  ".webp",
]);
const MAX_INPUT_FILE_BYTES = 1024 * 1024;
const MAX_OUTPUT_FILE_BYTES = 2 * 1024 * 1024;
const MAX_OUTPUT_TOTAL_BYTES = 10 * 1024 * 1024;
const MAX_OUTPUT_FILES = 64;

function assertNoSymlinkTree(rootDir, currentDir = rootDir) {
  for (const entry of fs.readdirSync(currentDir, { withFileTypes: true })) {
    const full = path.join(currentDir, entry.name);
    const stat = fs.lstatSync(full);
    if (stat.isSymbolicLink()) {
      throw new Error(`Symlink rejected: ${full}`);
    }
    if (stat.isDirectory()) {
      assertNoSymlinkTree(rootDir, full);
    }
  }
}

function walkRegularFiles(rootDir, currentDir = rootDir, acc = []) {
  for (const entry of fs.readdirSync(currentDir, { withFileTypes: true })) {
    const full = path.join(currentDir, entry.name);
    const stat = fs.lstatSync(full);
    if (stat.isSymbolicLink()) {
      throw new Error(`Symlink rejected: ${full}`);
    }
    const rel = path.relative(rootDir, full).split(path.sep).join("/");
    if (stat.isDirectory()) {
      walkRegularFiles(rootDir, full, acc);
    } else if (stat.isFile()) {
      acc.push({ rel, full, size: stat.size });
    }
  }
  return acc;
}

fs.rmSync(WORK_DIR, { recursive: true, force: true });
fs.rmSync(TMP_DIST_DIR, { recursive: true, force: true });
fs.mkdirSync(WORK_DIR, { recursive: true });
for (const entry of ["package.json", "package-lock.json", "tsconfig.json", "vite.config.ts", "index.html", "src"]) {
  fs.cpSync(path.join(TEMPLATE_DIR, entry), path.join(WORK_DIR, entry), { recursive: true });
}
// Keep pinned package files read-only on rootfs (native .node/esbuild stay off noexec /tmp),
// while keeping node_modules directory writable for Vite's .vite-temp scratch directory.
const workNodeModules = path.join(WORK_DIR, "node_modules");
const templateNodeModules = path.join(TEMPLATE_DIR, "node_modules");
fs.mkdirSync(workNodeModules, { recursive: true });
for (const pkgEntry of fs.readdirSync(templateNodeModules)) {
  fs.symlinkSync(path.join(templateNodeModules, pkgEntry), path.join(workNodeModules, pkgEntry));
}

assertNoSymlinkTree(SRC_IN_DIR);
const inputFiles = walkRegularFiles(SRC_IN_DIR);
for (const file of inputFiles) {
  if (!ALLOWED_INPUT_PATHS.has(file.rel)) {
    throw new Error(`Disallowed untrusted input file: ${file.rel}`);
  }
  if (file.size > MAX_INPUT_FILE_BYTES) {
    throw new Error(`Input file exceeds byte budget: ${file.rel}`);
  }
  const dest = path.resolve(WORK_DIR, file.rel);
  if (!dest.startsWith(`${path.resolve(WORK_DIR)}${path.sep}`)) {
    throw new Error(`Path traversal rejected: ${file.rel}`);
  }
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.copyFileSync(file.full, dest);
}

const cleanEnv = {
  NODE_ENV: "production",
  PATH: process.env.PATH || "/usr/local/bin:/usr/bin:/bin",
  HOME: "/tmp",
};

execFileSync(
  "node",
  [path.join(WORK_DIR, "node_modules/typescript/bin/tsc"), "--noEmit"],
  { cwd: WORK_DIR, env: cleanEnv, stdio: "inherit" },
);

execFileSync(
  "node",
  [
    path.join(WORK_DIR, "node_modules/vite/bin/vite.js"),
    "build",
    "--outDir",
    TMP_DIST_DIR,
    "--emptyOutDir",
  ],
  { cwd: WORK_DIR, env: cleanEnv, stdio: "inherit" },
);

const outFiles = walkRegularFiles(TMP_DIST_DIR);
if (outFiles.length === 0 || outFiles.length > MAX_OUTPUT_FILES) {
  throw new Error(`Invalid output file count: ${outFiles.length}`);
}

let totalOutBytes = 0;
for (const file of outFiles) {
  const ext = path.extname(file.rel).toLowerCase();
  if (!ALLOWED_OUTPUT_EXTENSIONS.has(ext) || path.basename(file.rel).startsWith(".")) {
    throw new Error(`Disallowed output artifact: ${file.rel}`);
  }
  if (file.size > MAX_OUTPUT_FILE_BYTES) {
    throw new Error(`Output artifact too large: ${file.rel}`);
  }
  totalOutBytes += file.size;
  if (totalOutBytes > MAX_OUTPUT_TOTAL_BYTES) {
    throw new Error("Total build output exceeds bundle limit");
  }
  const target = path.resolve(DIST_OUT_DIR, file.rel);
  if (!target.startsWith(`${path.resolve(DIST_OUT_DIR)}${path.sep}`)) {
    throw new Error(`Output path escape: ${file.rel}`);
  }
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.copyFileSync(file.full, target);
}
