import type { ProgramAudit } from "../api/types";
import { Badge } from "./parts";

export function TrustBadge({ trust }: { trust: ProgramAudit["trust"] | "not_yet" }) {
  switch (trust) {
    case "verified":
      return <Badge tone="ok" icon="shield">Verified</Badge>;
    case "ingested":
      return (
        <Badge tone="review" icon="info">Automatically imported, check with your advisor</Badge>
      );
    case "not_yet":
      return <Badge tone="plain" icon="slash">Not available</Badge>;
  }
}
