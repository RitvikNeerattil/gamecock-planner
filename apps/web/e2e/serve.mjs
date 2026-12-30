/** Serve the production build the way the Docker image does. Run `npm run build` first. */
import { cpSync } from "node:fs";

cpSync(".next/static", ".next/standalone/.next/static", { recursive: true });
process.env.HOSTNAME ??= "127.0.0.1";
await import("../.next/standalone/server.js");
