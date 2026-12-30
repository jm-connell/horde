/** The ends of a name that is an address without "https://" too. Not every one
 *  there is: "Node.js" and "e.g." are words. */
const ENDS =
  "com|net|org|tv|gg|io|co|ly|app|dev|link|bio|shop|store|site|online|info|biz|xyz|social|club|blog|fm|cc|edu|gov|uk|eu|jp|ca|au|nz";
/** Those that are words, after a full stop without its space: only with a path. */
const WORD_ENDS =
  "to|be|me|ee|fi|live|space|art|ie|de|at|ch|fr|es|it|pt|nl|pl|se|no|dk|cz|ru|ua|in|kr|cn|br|mx|za|us";
/** What closes a sentence or a bracket is not the address's. */
const TAIL = `\\S*[^\\s.,;:!?)\\]>"”’]`;
/** An address in running text: with https://, or as people type them ("youtu.be/x",
 *  "www.site.org", "shop.example.com"); a mail address goes the same way. */
const ADDRESS = new RegExp(
  `(?:https?://|www\\.)${TAIL}|(?:[\\w.+-]+@)?(?:[a-z0-9-]+\\.)+(?:(?:${ENDS})(?![\\w-])(?:[/?#:]${TAIL}|/)?|(?:${WORD_ENDS})/(?:${TAIL})?)`,
  "gi"
);
/** Longer than any word: only looked at for a dot, as the search above takes the
 *  square of its length. */
const LONG_WORD = 1000;
const withoutAddress = (word: string) =>
  word.length > LONG_WORD
    ? word.includes(".")
      ? ""
      : word
    : word.replace(ADDRESS, "");
/** A line that ends with one of these said what the address was. */
const LABEL_END = /(?:[:\-–—|>►▶→➡»⇒•👉👇🔗]\uFE0F?)$/u;
/** What an address leaves behind in the middle of a sentence. */
const EMPTY_BRACKETS = /\( ?\)|\[ ?\]|< ?>/g;

/**
 * `text` without the addresses in it, for an account that must not get out of
 * Horde: not as text either, which could be copied. A line that was only an
 * address and what it is ("Instagram: …") goes as a whole, and so does the
 * heading of a list of them ("Follow me:").
 */
export function withoutLinks(text: string): string {
  /** null: a line that went. */
  const lines = text.split("\n").map((line) => {
    const rest = line.replace(/\S+/g, withoutAddress);
    if (rest === line) return line;
    const kept = rest
      .replace(EMPTY_BRACKETS, "")
      .replace(/\s+/g, " ")
      .replace(/ ([,.;:!?])/g, "$1")
      .trim();
    const label = LABEL_END.test(kept) || kept.split(" ").length < 3;
    return label ? null : kept;
  });
  const headsNothing = (at: number) => {
    let end = at + 1;
    while (lines[end] === null) end += 1;
    return end > at + 1 && !lines[end]?.trim();
  };
  return lines
    .filter(
      (line, i) => line !== null && !(/:\s*$/.test(line) && headsNothing(i))
    )
    .join("\n")
    .replace(/\n{3,}/g, "\n\n");
}
