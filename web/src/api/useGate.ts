import { api } from "./client";
import { useResource } from "./useResource";

/** The agent's booking gate from GET /api/status (config `autonomy.book_min_confidence`); null until known. */
export function useGate(): number | null {
  return useResource(api.status, "status").data?.gate ?? null;
}
