import { useMemo, useSyncExternalStore } from "react";
import type { ChatReplayItem } from "../../../types";

/**
 * Messages a chat panel shows that change often (live chat shows them one by
 * one, up to ten times a second): the panel reads them itself, so the watch
 * page around it does not render again for each.
 */
export type ChatItemsStore = {
  get: () => ChatReplayItem[];
  subscribe: (onChange: () => void) => () => void;
};

export function chatItemsStore(): ChatItemsStore & {
  set: (items: ChatReplayItem[]) => void;
} {
  let items: ChatReplayItem[] = [];
  const listeners = new Set<() => void>();
  return {
    get: () => items,
    set: (next) => {
      if (next === items) return;
      items = next;
      for (const listener of listeners) listener();
    },
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

/** A list that does not change. */
export function fixedChatItems(items: ChatReplayItem[]): ChatItemsStore {
  return { get: () => items, subscribe: () => () => {} };
}

/** The messages to show: a list as it is, or a store's as they change. */
export function useChatItems(
  items: ChatReplayItem[] | ChatItemsStore
): ChatReplayItem[] {
  const store = useMemo(
    () => (Array.isArray(items) ? fixedChatItems(items) : items),
    [items]
  );
  return useSyncExternalStore(store.subscribe, store.get);
}
