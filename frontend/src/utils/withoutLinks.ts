/** An address in running text: with https://, or as people type them ("youtu.be/x",
 *  "www.site.org", "shop.example.com"); a mail address goes the same way. */
const ADDRESS =
  /(?:https?:\/\/|www\.)\S*[^\s.,;:!?)\]>"”’]|(?:[\w.+-]+@)?(?:[a-z0-9-]+\.)+(?:[a-z]{2,}\/(?:\S*[^\s.,;:!?)\]>"”’])?|(?:com|net|org|tv|gg|io|co|me|ly|to|be|app|link|shop|store|site|live|info|edu|gov|uk|de|fr|ca|au|nz|eu|us|jp)\b)/gi;
/** What an address leaves behind in the middle of a sentence. */
const EMPTY_BRACKETS = /\(\s*\)|\[\s*\]|<\s*>/g;

/**
 * `text` without the addresses in it, for an account that must not get out of
 * Horde: not as text either, which could be copied. A line that was only an
 * address and what it is ("Instagram: …") goes as a whole.
 */
export function withoutLinks(text: string): string {
  const lines = text.split("\n").flatMap((line) => {
    const rest = line.replace(ADDRESS, "");
    if (rest === line) return [line];
    const kept = rest
      .replace(EMPTY_BRACKETS, "")
      .replace(/\s+([,.;:!?])/g, "$1")
      .replace(/\s{2,}/g, " ")
      .trim();
    const label =
      !/[\p{L}\p{N}][.!?…"”)]*$/u.test(kept) || kept.split(/\s+/).length < 3;
    return label ? [] : [kept];
  });
  return lines.join("\n").replace(/\n{3,}/g, "\n\n");
}
