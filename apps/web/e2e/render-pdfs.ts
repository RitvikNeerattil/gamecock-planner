import { execFileSync } from "node:child_process";
import path from "node:path";

/** Draws the made-up transcripts as PDFs. Git ignores every PDF, so they are made for each run. */
export default function renderPdfs(): void {
  execFileSync(
    process.env.PYTHON ?? "python",
    ["-m", "tools.transcripts.render", path.resolve("e2e/pdf")],
    { cwd: path.resolve("../.."), stdio: "inherit" },
  );
}
