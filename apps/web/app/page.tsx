import { connection } from "next/server";

import { HomeShell } from "./home-shell";

export default async function Home() {
  // Render per request so Next can apply the CSP nonce to its scripts.
  await connection();
  return <HomeShell />;
}
