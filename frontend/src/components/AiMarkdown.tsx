import {
  createElement,
  Fragment,
  type ReactNode,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import {
  blockParts,
  fadeNode,
  fadeText,
  partFade,
  recordShown,
  SETTLE_MS,
  settleShown,
  type Shown,
  STREAM_FADE,
} from "./aiMarkdownFade";
import { type Block, markdownHref, parseBlocks } from "./aiMarkdownParse";

/**
 * Lightweight, safe markdown for AI summary/chat text.
 * Supports paragraphs, headings, unordered/ordered lists, fenced code, bold,
 * italic, inline code and links (http(s) or a path on this server).
 * Raw HTML is never interpreted.
 */

/** Hooks for a chat that renders more than plain markdown (Ask). */
export interface InlineRenderers {
  /** A `[[kind:...]]` token; without this the token shows as typed. */
  token?: (raw: string, key: string) => ReactNode;
  /** A markdown link; return null for the default (opens in a new tab). */
  link?: (href: string, label: string, key: string) => ReactNode | null;
  /** A `[3]` reference marker (Ask channel answers); without this it shows as typed. */
  cite?: (n: number, key: string) => ReactNode;
}

/** `starts`: where newly arrived text begins in `text` (it fades in). */
function parseInline(
  text: string,
  render: InlineRenderers = {},
  starts: readonly number[] = []
): ReactNode[] {
  const out: ReactNode[] = [];
  const leaf = (str: string, offset: number) => fadeText(str, offset, starts);
  // Tokens, then links, then ** / __ / ` before single * / _.
  const re =
    /(\[\[(?:(?!\]\])[^\n]){1,1000}\]\]|\[[^\]\n]+\]\([^)\s]+\)|\[\d{1,3}\]|\*\*[^*\n]+?\*\*|__[^_\n]+?__|`[^`\n]+?`|\*[^*\n]+?\*|_[^_\n]+?_)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let key = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) {
      out.push(...leaf(text.slice(last, m.index), last));
    }
    const token = m[0];
    const at = m.index;
    const atom = (node: ReactNode) =>
      fadeNode(node, at, at + token.length, starts);
    const link = /^\[([^\]\n]+)\]\(([^)\s]+)\)$/.exec(token);
    const custom = link
      ? render.link?.(link[2], link[1], `l-${key++}`)
      : undefined;
    const cite = /^\[(\d{1,3})\]$/.exec(token);
    if (token.startsWith("[[")) {
      out.push(atom(render.token ? render.token(token, `t-${key++}`) : token));
    } else if (cite) {
      out.push(
        atom(render.cite ? render.cite(Number(cite[1]), `c-${key++}`) : token)
      );
    } else if (custom) {
      out.push(atom(custom));
    } else if (link) {
      const href = markdownHref(link[2]);
      const label = leaf(link[1], at + 1);
      if (href) {
        out.push(
          createElement(
            "a",
            {
              key: `a-${key++}`,
              href,
              target: "_blank",
              rel: "noreferrer",
              className: "text-accent underline underline-offset-2",
            },
            label
          )
        );
      } else {
        out.push(...label);
      }
    } else if (
      (token.startsWith("**") && token.endsWith("**")) ||
      (token.startsWith("__") && token.endsWith("__"))
    ) {
      out.push(
        createElement(
          "strong",
          { key: `b-${key++}`, className: "font-semibold text-gray-200" },
          leaf(token.slice(2, -2), at + 2)
        )
      );
    } else if (token.startsWith("`") && token.endsWith("`")) {
      out.push(
        createElement(
          "code",
          {
            key: `c-${key++}`,
            className:
              "rounded-sm bg-ink-950/80 px-1 py-0.5 font-mono text-[0.85em] text-gray-300",
          },
          leaf(token.slice(1, -1), at + 1)
        )
      );
    } else if (
      (token.startsWith("*") && token.endsWith("*")) ||
      (token.startsWith("_") && token.endsWith("_"))
    ) {
      out.push(
        createElement(
          "em",
          { key: `i-${key++}`, className: "italic text-gray-300" },
          leaf(token.slice(1, -1), at + 1)
        )
      );
    } else {
      out.push(...leaf(token, at));
    }
    last = m.index + token.length;
  }
  if (last < text.length) {
    out.push(...leaf(text.slice(last), last));
  }
  return out.length ? out : [text];
}

interface Props {
  text: string;
  className?: string;
  wrapClassName?: string;
  children?: ReactNode;
  render?: InlineRenderers;
  /**
   * The text is still arriving (a chat reply): what arrives fades in. Stays
   * on once set, because the last burst lands with the end of the stream.
   */
  streaming?: boolean;
}

/** What a streaming reply showed before this render; null when it does not fade. */
function useStreamFade(blocks: Block[], streaming: boolean): Shown | null {
  const [fading, setFading] = useState(streaming);
  if (streaming && !fading) setFading(true);
  const shown = useRef<Shown>(new Map());
  const [, settled] = useReducer((n: number) => n + 1, 0);
  useEffect(() => {
    if (!fading) return;
    shown.current = recordShown(
      shown.current,
      blockParts(blocks),
      performance.now()
    );
    // Nothing new for a while: every fade is over, drop the markup.
    const timer = window.setTimeout(() => {
      shown.current = settleShown(shown.current);
      settled();
    }, SETTLE_MS);
    return () => window.clearTimeout(timer);
  }, [fading, blocks]);
  return fading ? shown.current : null;
}

export default function AiMarkdown({
  text,
  className = "space-y-3 text-sm text-gray-300",
  wrapClassName,
  children,
  render,
  streaming = false,
}: Props) {
  const body = (text || "").trim();
  const blocks = useMemo(() => (body ? parseBlocks(body) : []), [body]);
  const shown = useStreamFade(blocks, streaming);
  if (!body && !children) return null;

  /** A block or list item: its classes, and where its new text starts. */
  const part = (key: string, partText: string, classes: string) => {
    const fade = shown
      ? partFade(shown, key, partText)
      : { element: false, starts: [] };
    return {
      className: fade.element ? `${classes} ${STREAM_FADE}` : classes,
      starts: fade.starts,
    };
  };

  return (
    <div className={wrapClassName || undefined}>
      {blocks.length > 0 && (
        <div className={className}>
          {blocks.map((block, i) => {
            const key = `${block.kind}-${i}`;
            if (block.kind === "p") {
              const look = part(key, block.text, "leading-relaxed");
              return (
                <p key={key} className={look.className}>
                  {parseInline(block.text, render, look.starts)}
                </p>
              );
            }
            if (block.kind === "h") {
              const look = part(
                key,
                block.text,
                "font-semibold leading-relaxed text-gray-200"
              );
              return (
                <p key={key} className={look.className}>
                  {parseInline(block.text, render, look.starts)}
                </p>
              );
            }
            if (block.kind === "code") {
              const look = part(
                key,
                block.text,
                "horde-scrollbar overflow-x-auto rounded-md bg-ink-950/80 px-3 py-2 font-mono text-[0.85em] leading-snug text-gray-300"
              );
              return (
                <pre key={key} className={look.className}>
                  <code>{fadeText(block.text, 0, look.starts)}</code>
                </pre>
              );
            }
            const Tag = block.kind === "ol" ? "ol" : "ul";
            return createElement(
              Tag,
              {
                key,
                className:
                  block.kind === "ol"
                    ? "list-decimal space-y-1.5 pl-5 leading-relaxed marker:text-muted"
                    : "list-disc space-y-1.5 pl-5 leading-relaxed marker:text-muted",
              },
              block.items.map((item, j) => {
                const look = part(`${key}-${j}`, item, "pl-0.5");
                return createElement(
                  "li",
                  { key: j, className: look.className },
                  parseInline(item, render, look.starts)
                );
              })
            );
          })}
        </div>
      )}
      {children ? <Fragment>{children}</Fragment> : null}
    </div>
  );
}
