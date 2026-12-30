/** An address in running text: with https://, or as people type them ("youtu.be/x",
 *  "www.site.org", "shop.example.com"); a mail address goes the same way. */
const ADDRESS =
  /(?:https?:\/\/|www\.)\S*[^\s.,;:!?)\]>"”’]|(?:[\w.+-]+@)?(?:[a-z0-9-]+\.)+(?:[a-z]{2,}\/(?:\S*[^\s.,;:!?)\]>"”’])?|(?:com|net|org|tv|gg|io|co|me|ly|to|be|app|link|shop|store|site|live|info|edu|gov|uk|de|fr|ca|au|nz|eu|us|jp)\b)/gi;
/** Longer than any word: only looked at for a dot, as the search above takes the
 *  square of its length. */
const LONG_WORD = 1000;
const withoutAddress = (word: string) =>
  word.length > LONG_WORD
    ? word.includes(".")
      ? ""
      : word
    : word.replace(ADDRESS, "");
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
    const label =
      !/[\p{L}\p{N}][.!?…"”)]*$/u.test(kept) || kept.split(/\s+/).length < 3;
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
