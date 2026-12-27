import { useRuntime } from "../../queries/health";

/** Where the library is, in a few words. The desktop app has no "server". */
export function useLibraryDetail(): string {
  return useRuntime() === "desktop" ? "In Horde’s folder" : "On your server";
}
