import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { NAV_BAR_LABELS } from "../navBar";
import { queryKeys } from "../queries/keys";
import { usePlaylists } from "../queries/playlists";
import { videoDetailQuery } from "../queries/videos";
import type { StreamPreviewMeta } from "../types";

const APP = "Horde";

/** Pages that always have the same name, by the first part of their path. */
const PAGES: Record<string, string | undefined> = {
  ...NAV_BAR_LABELS,
  account: "Account settings",
  logs: "Server log",
};

/**
 * Names the browser's tab after the page: "Kiln fire · Horde", and plain
 * "Horde" at home and until the name is known. Names come from the address and
 * from what the page itself has loaded (`enabled: false`: nothing is asked for
 * here), and leave with the account (sign-out, a session that ran out).
 */
export function usePageTitle(): void {
  const { pathname, search } = useLocation();
  const params = new URLSearchParams(search);
  const [, page, id] = pathname.split("/");

  const video = useQuery({
    ...videoDetailQuery((page === "watch" && Number(id)) || 0),
    enabled: false,
    select: (loaded) => loaded.title,
  });
  const stream = useQuery<StreamPreviewMeta, Error, string | null>({
    queryKey: queryKeys.preview.meta(params.get("url") ?? ""),
    enabled: false,
    select: (loaded) => loaded.title ?? null,
  });
  const { playlists } = usePlaylists(false);

  let name: string | null | undefined = PAGES[page];
  if (pathname === "/") {
    const query = params.get("q")?.trim();
    const tag = params.get("tag");
    name =
      params.get("channel") ||
      (query && `Search: ${query}`) ||
      (tag && `#${tag}`);
  } else if (page === "watch") {
    name = id ? video.data : stream.data;
  } else if (page === "playlists") {
    const open = Number(params.get("open"));
    name = playlists.find((p) => p.id === open)?.name ?? name;
  }

  const title = name ? `${name} · ${APP}` : APP;
  useEffect(() => {
    document.title = title;
  }, [title]);
  useEffect(
    () => () => {
      document.title = APP;
    },
    []
  );
}
