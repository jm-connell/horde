import {
  useId,
  useLayoutEffect,
  useRef,
  type MouseEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { button } from "../../../components/buttons";
import { ArrowIcon, PanelIcon } from "../../../components/icons";
import LoadingIndicator from "../../../components/LoadingIndicator";
import type { ChatReplayItem } from "../../../types";
import { type ChatItemsStore, useChatItems } from "./chatItems";
import type { ChatReplayState } from "./useChatReplay";
import { useChatScroll } from "./useChatScroll";
import { useAuth } from "../../../context/AuthContext";
import { withoutLinks } from "../../../utils/withoutLinks";

export type ChatPanelVariant =
  "sidebar" | "inline" | "sideways" | "beside-player";

const HEIGHT: Record<ChatPanelVariant, string> = {
  // About the player's height beside it.
  sidebar: "h-[min(40rem,calc(100vh-8rem))]",
  inline: "h-96",
  // A third of a phone turned sideways, at most the sidebar's width.
  sideways: "h-full w-[min(24rem,33vw)]",
  // Fills the room the player keeps beside the picture.
  "beside-player": "h-full w-full",
};

/** A card on the page; a flush column inside the player. */
const CARD = "rounded-xl border border-ink-700 ring-1 ring-ink-700";
/**
 * Opening and closing: on the page the panel unfolds and folds (taking the
 * space under it along: the margin below goes with it); beside the picture it
 * slides in from the edge into the room the player makes for it at once (the
 * picture never resizes over time during playback). `still` (the change came
 * from the keyboard) leaves both out.
 */
const MOTION = "duration-250 ease-fluid motion-reduce:transition-none";
const UNFOLD = `transition-[grid-template-rows,opacity,margin] ${MOTION} starting:grid-rows-[0fr] starting:opacity-0 starting:mb-0`;
const SLIDE = `transition-[translate] ${MOTION} starting:translate-x-full`;

/** A new message fades in as the list glides up to it. */
const ENTER = "transition-opacity duration-200 ease-fluid starting:opacity-0";
const FRAME: Record<ChatPanelVariant, string> = {
  sidebar: CARD,
  inline: CARD,
  sideways: CARD,
  "beside-player": "border-l border-ink-700",
};

function errorNote(code: string | null): string {
  if (code === "youtube_rate_limited") {
    return "YouTube is limiting requests right now.";
  }
  if (code === "youtube_unreachable") return "Could not reach YouTube.";
  return "Could not load the live chat.";
}

/** Moves the chat between beside the video and under it. */
/**
 * Takes the focus when `pending` is set: the button pressed to get here
 * (Move, Hide) went away with its panel, and the keyboard should not drop to
 * the top of the page. Checked on every render, since the panel arrived at
 * may be one still folding away from a moment ago, opening again.
 */
function useFocusOnArrival(
  ref: RefObject<HTMLButtonElement | null>,
  pending: RefObject<boolean> | undefined
) {
  useLayoutEffect(() => {
    if (!pending?.current) return;
    pending.current = false;
    ref.current?.focus({ preventScroll: true });
  });
}

/** What moves the chat between beside the video and under it. */
export type ChatMove = {
  below: boolean;
  onMove: (e: MouseEvent<HTMLButtonElement>) => void;
  /** Set when Move was pressed with the keyboard focus on it. */
  focus?: RefObject<boolean>;
};

function MoveButton({
  below,
  onMove,
  focus,
  open,
}: ChatMove & { open: boolean }) {
  const label = below ? "Move beside the video" : "Move under the video";
  const ref = useRef<HTMLButtonElement>(null);
  useFocusOnArrival(ref, open ? focus : undefined);
  return (
    <button
      ref={ref}
      type="button"
      data-chat-move=""
      aria-label={label}
      title={label}
      className={button("quiet", "xs")}
      onClick={onMove}
    >
      <PanelIcon className={`h-4 w-4${below ? "" : " rotate-90"}`} />
    </button>
  );
}

function AuthorName({ item }: { item: ChatReplayItem }) {
  const name = item.author || "Unknown";
  const badges = item.badges ?? [];
  if (badges.includes("owner")) {
    return (
      <span className="rounded-md bg-ink-800 px-1.5 py-0.5 font-medium text-accent">
        {name}
      </span>
    );
  }
  const role = badges.includes("moderator")
    ? "Moderator"
    : badges.includes("member")
      ? "Member"
      : null;
  return (
    <span
      className={
        role === "Moderator"
          ? "font-medium text-accent-soft"
          : role === "Member"
            ? "font-medium text-success"
            : "text-muted"
      }
      title={role ?? undefined}
    >
      {name}
      {role && <span className="sr-only"> ({role})</span>}
      {badges.includes("verified") && (
        <span className="ml-0.5" title="Verified">
          <span aria-hidden>✓</span>
          <span className="sr-only">verified</span>
        </span>
      )}
    </span>
  );
}

function Runs({ item }: { item: ChatReplayItem }) {
  const hideLinks = useAuth().user?.hide_youtube_links;
  return (
    <>
      {(item.runs ?? []).map((run, i) =>
        run.emoji_url ? (
          <img
            // Runs have no id and never reorder within a message.
            key={i}
            src={run.emoji_url}
            alt={run.emoji_alt ?? ""}
            title={run.emoji_alt ?? undefined}
            loading="lazy"
            className="inline h-[1.25em] w-auto align-text-bottom"
          />
        ) : (
          <span key={i}>
            {hideLinks ? withoutLinks(run.text ?? "") : run.text}
          </span>
        )
      )}
    </>
  );
}

function ChatMessage({ item }: { item: ChatReplayItem }) {
  if (item.kind === "paid" || item.kind === "sticker") {
    return (
      <div
        data-id={item.id}
        data-kind={item.kind}
        className={`rounded-r-md border-l-4 border-accent bg-ink-800 px-2 py-1.5 ${ENTER}`}
        // YouTube's tier colour as the accent stripe only.
        style={item.color ? { borderLeftColor: item.color } : undefined}
      >
        <div className="flex flex-wrap items-baseline gap-x-2 text-xs">
          <AuthorName item={item} />
          {item.amount && (
            <span className="font-semibold text-gray-100">{item.amount}</span>
          )}
        </div>
        {item.kind === "sticker" && item.sticker_url ? (
          <img
            src={item.sticker_url}
            alt={item.sticker_alt ?? "Sticker"}
            loading="lazy"
            className="mt-1 h-12 w-auto"
          />
        ) : (
          <p className="mt-0.5 break-words text-gray-200">
            <Runs item={item} />
          </p>
        )}
      </div>
    );
  }
  if (item.kind === "membership" || item.kind === "gift") {
    return (
      <div
        data-id={item.id}
        data-kind={item.kind}
        className={`text-xs text-muted ${ENTER}`}
      >
        <AuthorName item={item} />
        {item.header && <span className="ml-1.5">{item.header}</span>}
        {(item.runs ?? []).length > 0 && (
          <p className="mt-0.5 break-words text-sm text-gray-200">
            <Runs item={item} />
          </p>
        )}
      </div>
    );
  }
  return (
    <div
      data-id={item.id}
      data-kind="text"
      className={`break-words leading-snug ${ENTER}`}
    >
      <span className="mr-1.5 text-xs">
        <AuthorName item={item} />
      </span>
      <span className="text-gray-200">
        <Runs item={item} />
      </span>
    </div>
  );
}

/**
 * A past stream's chat replay, newest message at the bottom. It follows new
 * messages; scrolling up to read pauses that (the list stays put while
 * messages keep arriving) until **Jump to latest** or scrolling back down.
 */
export default function ChatReplayPanel({
  chat,
  variant,
  onHide,
  move,
  open = true,
  still = false,
}: {
  chat: Omit<ChatReplayState, "items"> & {
    items: ChatReplayState["items"] | ChatItemsStore;
    note?: string | null;
  };
  variant: ChatPanelVariant;
  onHide: (e: MouseEvent<HTMLButtonElement>) => void;
  /** Where the viewer chose to have it, and the switch to the other place
   * (only where that place differs in this layout). */
  move?: ChatMove;
  /** False while it animates away (closed, or moved elsewhere). */
  open?: boolean;
  /** Arrives without motion (moved or shown from the keyboard). */
  still?: boolean;
}) {
  const headingId = useId();
  const listRef = useRef<HTMLDivElement>(null);
  const items = useChatItems(chat.items);
  const { status } = chat;
  const listShown = status === "ok" || status === "loading";
  const { paused, jumpToLatest, listProps } = useChatScroll(
    listRef,
    items,
    listShown
  );

  if (status === "idle" || status === "none" || status === "unavailable") {
    return null;
  }

  const beside = variant === "beside-player";
  const panel = (
    <section
      aria-labelledby={headingId}
      data-horde="chat-replay"
      data-variant={variant}
      // The player sizes its room beside the picture by this.
      data-aside-open={beside && open ? "" : undefined}
      // On its way out: out of reach and out of the accessibility tree.
      inert={!open}
      aria-hidden={open ? undefined : true}
      className={`ui-panel flex min-h-0 flex-col bg-ink-900 ${FRAME[variant]} ${HEIGHT[variant]}${
        beside
          ? ` pointer-events-auto${still ? "" : ` ${SLIDE}`}${open ? "" : " translate-x-full"}`
          : ""
      }`}
    >
      {variant === "beside-player" ? (
        // Collapses toward the edge it sits on: an arrow at the picture's side.
        <div className="flex items-center gap-2 border-b border-ink-700 px-2 py-2">
          <button
            type="button"
            aria-label="Hide"
            data-chat-hide=""
            title="Hide live chat"
            className={button("quiet", "xs")}
            onClick={onHide}
          >
            <ArrowIcon className="h-4 w-4 rotate-180" />
          </button>
          <h2
            id={headingId}
            className="flex-1 text-sm font-semibold text-gray-100"
          >
            Live chat
          </h2>
          {move && <MoveButton {...move} open={open} />}
        </div>
      ) : (
        <div className="flex items-center gap-2 border-b border-ink-700 px-4 py-2">
          <h2
            id={headingId}
            className="flex-1 text-sm font-semibold text-gray-100"
          >
            Live chat
          </h2>
          {move && <MoveButton {...move} open={open} />}
          <button
            type="button"
            data-chat-hide=""
            className={button("quiet", "xs")}
            onClick={onHide}
          >
            Hide
          </button>
        </div>
      )}
      {chat.note && (
        <p className="border-b border-ink-700 px-4 py-1.5 text-xs text-muted">
          {chat.note}
        </p>
      )}
      <div className="relative min-h-0 flex-1">
        {status === "error" ? (
          <div className="px-4 py-3 text-sm" role="status">
            <p className="text-warning">{errorNote(chat.errorCode)}</p>
            <button
              type="button"
              className={`${button("secondary", "xs")} mt-2`}
              onClick={chat.retry}
            >
              Retry
            </button>
          </div>
        ) : (
          <div
            ref={listRef}
            role="log"
            // A busy chat would otherwise be read aloud over the video.
            aria-live="off"
            aria-label="Live chat messages"
            data-horde="chat-replay-messages"
            // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrollable region must be keyboard-focusable (axe scrollable-region-focusable)
            tabIndex={0}
            {...listProps}
            // Kept in place by hand as old messages drop off the top.
            className="horde-scrollbar relative h-full space-y-1.5 overflow-y-auto px-4 py-2 text-sm [overflow-anchor:none] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
          >
            {items.map((item) => (
              <ChatMessage key={item.id} item={item} />
            ))}
          </div>
        )}
        {status === "loading" && items.length === 0 && (
          <LoadingIndicator
            label="Loading live chat"
            className="absolute inset-0 py-0"
          />
        )}
        {paused && status !== "error" && (
          <button
            type="button"
            aria-label="Jump to latest"
            title="Jump to latest"
            onClick={jumpToLatest}
            className="ui-interactive absolute bottom-3 left-1/2 flex h-9 w-9 -translate-x-1/2 items-center justify-center rounded-full border border-ink-600 bg-ink-800 text-gray-100 shadow-lg hover:border-accent hover:text-accent"
          >
            <ArrowIcon className="h-4 w-4 -rotate-90" />
          </button>
        )}
      </div>
    </section>
  );
  if (variant !== "sidebar" && variant !== "inline") return panel;
  return (
    <Unfold open={open} still={still}>
      {panel}
    </Unfold>
  );
}

/**
 * Unfolds when it appears and folds away while `open` is false (taking the
 * space after it along), out of reach meanwhile; `still`, it just appears.
 */
export function Unfold({
  open = true,
  still = false,
  children,
}: {
  open?: boolean;
  still?: boolean;
  children: ReactNode;
}) {
  return (
    <div
      inert={!open}
      aria-hidden={open ? undefined : true}
      className={`grid${still ? "" : ` ${UNFOLD}`} ${open ? "grid-rows-[1fr]" : "grid-rows-[0fr] opacity-0 mb-0"}`}
    >
      {/* A pixel of room all round for a card's outer ring. */}
      <div className="-m-px min-h-0 overflow-hidden p-px">{children}</div>
    </div>
  );
}

/**
 * Brings a hidden chat back: a small button at the top of the sidebar or in
 * the Description row, or (`vertical`) a strip beside a sideways video.
 */
export function ShowChatBar({
  onShow,
  vertical = false,
  focus,
}: {
  onShow: (e: MouseEvent<HTMLButtonElement>) => void;
  vertical?: boolean;
  /** Set when Hide was pressed with the focus on it. */
  focus?: RefObject<boolean>;
}) {
  const ref = useRef<HTMLButtonElement>(null);
  useFocusOnArrival(ref, focus);
  return (
    <button
      ref={ref}
      type="button"
      onClick={onShow}
      className={
        vertical
          ? `${button("secondary", "sm")} h-full w-10 justify-center [writing-mode:vertical-rl]`
          : `${button("secondary", "xs")} shrink-0`
      }
    >
      Show live chat
    </button>
  );
}
