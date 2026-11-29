import { existsSync } from "node:fs";
import { spawnSync } from "node:child_process";

const candidates = [
  process.env.PYTHON,
  ".venv/Scripts/python.exe",
  ".venv/bin/python",
  "python3",
  "python",
].filter(Boolean);

const py = candidates.find((p) => (p.includes("/") || p.includes("\\") ? existsSync(p) : true));
const res = spawnSync(py, process.argv.slice(2), { stdio: "inherit" });
process.exit(res.status ?? 1);
