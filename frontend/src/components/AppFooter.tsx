import { useAuth } from "../context/AuthContext";
import { useHealth } from "../queries/health";
import { bugReportUrl, REPO_URL } from "./bugReport";
import { withBase } from "../basePath";

const LINK =
  "rounded-sm text-muted underline-offset-2 hover:text-accent hover:underline";

/** A release (`v1.5.1`) has notes to link to; a commit or a dev build does not. */
const RELEASE = /^v\d+\.\d+\.\d+$/;

/** The quiet strip under every page: docs, where to report bugs, the version. */
export default function AppFooter() {
  // Read once per visit, for the bug report link and the version.
  const version = useHealth().data?.horde_version ?? null;
  const known = version && version !== "unknown" ? version : null;
  // The docs lead out of Horde as well.
  if (useAuth().user?.hide_youtube_links) return null;
  return (
    // No z-index: above the background (earlier, z-0) but below <main>'s
    // layer, which holds fixed bars such as the library's bulk actions.
    <footer
      data-horde="footer"
      className="relative mx-auto mt-auto flex w-full max-w-[1920px] flex-wrap items-center justify-center gap-x-5 gap-y-2 border-t border-ink-800 px-3 pb-[max(1.5rem,env(safe-area-inset-bottom))] pt-5 text-xs md:px-6"
    >
      <a
        href={withBase("/wiki/")}
        target="_blank"
        rel="noreferrer"
        className={LINK}
      >
        Docs
      </a>
      <a
        href={bugReportUrl(version)}
        target="_blank"
        rel="noreferrer"
        className={LINK}
      >
        Report a bug or idea
      </a>
      <a href={REPO_URL} target="_blank" rel="noreferrer" className={LINK}>
        Source on GitHub
      </a>
      {known &&
        (RELEASE.test(known) ? (
          <a
            href={`${REPO_URL}/releases/tag/${known}`}
            target="_blank"
            rel="noreferrer"
            className={`${LINK} tabular-nums`}
          >
            Horde {known}
          </a>
        ) : (
          <span className="text-muted tabular-nums">Horde {known}</span>
        ))}
    </footer>
  );
}
