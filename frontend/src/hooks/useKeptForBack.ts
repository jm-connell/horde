import { useEffect, useRef, useState, type RefObject } from "react";
import { useLocation } from "react-router-dom";
import { useQueryClient, type QueryKey } from "@tanstack/react-query";

/**
 * What a list showed when its page was left, for Back to it. The browser goes
 * back to where the page was scrolled to, which is the same place only with
 * the same list. Kept by history entry: opened again, the page starts over.
 *
 * Returns what was kept, if anything, and where to put what to keep (set it at
 * each render; `undefined` keeps nothing). `queryKey` needs `gcTime: Infinity`
 * (queries/client.ts).
 */
export function useKeptForBack<T>(
  queryKey: QueryKey
): [T | undefined, RefObject<T | undefined>] {
  const queryClient = useQueryClient();
  const key = [...queryKey, useLocation().key];
  const [kept] = useState(() => queryClient.getQueryData<T>(key));
  const now = useRef<T | undefined>(undefined);
  const keyRef = useRef(key);
  keyRef.current = key;
  useEffect(
    () => () => {
      queryClient.setQueryData(keyRef.current, now.current);
    },
    [queryClient]
  );
  return [kept, now];
}
