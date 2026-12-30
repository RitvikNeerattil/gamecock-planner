import { connection } from "next/server";

import { PlannerApp } from "../src/planner-app";

export default async function Home() {
  // Render per request so Next can apply the CSP nonce to its scripts.
  await connection();
  return <PlannerApp />;
}
