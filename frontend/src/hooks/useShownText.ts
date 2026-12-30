import { useAuth } from "../context/AuthContext";
import { withoutLinks } from "../utils/withoutLinks";

const asItIs = (text: string) => text;

/**
 * Makes text from outside (a description, a comment, a chapter's name) what this
 * account may see: where parental controls hide links, without the addresses.
 */
export function useShownText(): (text: string) => string {
  return useAuth().user?.hide_youtube_links ? withoutLinks : asItIs;
}
