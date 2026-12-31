import Collapse from "../../components/Collapse";
import { useHelpChat } from "../../context/HelpChatContext";
import {
  CSS_SELECTORS,
  CSS_VARIABLES,
  CUSTOM_CSS_MAX_CHARS,
  CUSTOM_CSS_PLACEHOLDER,
  cssMissesBase,
} from "../../customCss";
import { PANEL_BTN } from "./constants";
import { Section, Toggle } from "./ui";
import { useSettingsPage } from "./context";
import { BASE_PATH, withBase } from "../../basePath";

export default function CustomCssSection() {
  const { q, match, settings, update } = useSettingsPage();
  const helpChat = useHelpChat();
  const length = settings.customCss.length;
  const missesBase = cssMissesBase(settings.customCss);

  return (
    <Section
      anchor="custom-css"
      title="Custom CSS"
      action={
        <Toggle
          label="Enable custom CSS"
          checked={settings.customCssEnabled}
          onChange={() =>
            update({ customCssEnabled: !settings.customCssEnabled })
          }
        />
      }
      hidden={
        !!q &&
        !match(
          "custom css",
          "variables",
          "data-horde",
          "data-page",
          "css",
          "stylesheet",
          "selector",
          "theme css",
          "jellyfin",
          "enable custom css",
          "nocss"
        )
      }
    >
      <p className="mt-2 text-xs text-muted">
        {helpChat.available ? (
          <button
            type="button"
            className="text-accent underline underline-offset-2"
            onClick={() => helpChat.setOpen(true)}
          >
            Ask
          </button>
        ) : (
          "Ask"
        )}{" "}
        can write it for you. If it hides the page, add{" "}
        <span className="font-mono text-gray-400">?nocss</span> to the address
        in a browser tab.
      </p>
      <Collapse open={settings.customCssEnabled}>
        <div className="space-y-3 pt-4">
          {BASE_PATH && (
            <p
              role="status"
              className={`text-xs ${missesBase ? "text-warning" : "text-muted"}`}
            >
              {missesBase
                ? `An address in this CSS leaves out ${BASE_PATH}, so its picture or font will not load. Write it as `
                : `Write the address of a picture or font from Horde as `}
              <span className="font-mono text-gray-400">
                url({BASE_PATH}/api/…)
              </span>
              .
            </p>
          )}
          <textarea
            value={settings.customCss}
            onChange={(e) => update({ customCss: e.target.value })}
            spellCheck={false}
            wrap="off"
            rows={14}
            maxLength={CUSTOM_CSS_MAX_CHARS}
            placeholder={CUSTOM_CSS_PLACEHOLDER}
            aria-label="Custom CSS"
            className="horde-scrollbar ui-panel w-full min-h-64 resize-y rounded-lg border border-ink-700 bg-ink-900 px-3 py-2 font-mono text-[13px] leading-relaxed text-gray-100 outline-hidden focus:border-accent"
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs tabular-nums text-muted">
              {length.toLocaleString()} /{" "}
              {CUSTOM_CSS_MAX_CHARS.toLocaleString()}
            </p>
            <button
              type="button"
              className={PANEL_BTN}
              disabled={!settings.customCss}
              onClick={() => update({ customCss: "" })}
            >
              Clear
            </button>
          </div>
          <p className="text-xs text-muted">
            Colors are space-separated RGB:{" "}
            <span className="font-mono text-gray-400">
              --accent: 255 120 40;
            </span>
          </p>
          <details className="rounded-lg border border-ink-700 bg-ink-950 px-3 py-2">
            <summary className="cursor-pointer text-sm text-gray-300 hover:text-gray-100">
              Selector reference
            </summary>
            <div className="mt-3 space-y-4 text-xs text-gray-400">
              <p>
                <a
                  href={withBase("/wiki/settings/custom-css/")}
                  className="text-accent underline underline-offset-2"
                >
                  Custom CSS wiki
                </a>
              </p>
              <div>
                <p className="mb-1 font-medium uppercase tracking-wide text-muted">
                  Variables
                </p>
                <ul className="space-y-1">
                  {CSS_VARIABLES.map((row) => (
                    <li key={row.selector}>
                      <code className="text-gray-300">{row.selector}</code>
                      <span className="text-muted"> — </span>
                      {row.meaning}
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <p className="mb-1 font-medium uppercase tracking-wide text-muted">
                  Selectors
                </p>
                <ul className="space-y-1">
                  {CSS_SELECTORS.map((row) => (
                    <li key={row.selector}>
                      <code className="text-gray-300">{row.selector}</code>
                      <span className="text-muted"> — </span>
                      {row.meaning}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </details>
        </div>
      </Collapse>
    </Section>
  );
}
