# Review screenshots (not code)

Screenshots for reviewing the `claude/liquid-glass` and `claude/ui-effects`
branches. Taken in Chromium against Horde's seeded test library; the striped
background is a test image so effects that bend or blur what is behind them
are visible.

## Liquid glass

| # | Element | Screenshot |
|---|---------|------------|
| 1 | Phone tab bar | ![](liquid-glass/01-tab-bar.png) |
| 1 | Tab bar: before / iPhone (frosted) / Android-Chrome (bends) | ![](liquid-glass/01-tab-bar-before-iphone-android.png) |
| 2 | Top bar (phone) | ![](liquid-glass/02-top-bar-phone.png) |
| 2 | Top bar (desktop) | ![](liquid-glass/02-top-bar-desktop.png) |
| 3 | Phone menu | ![](liquid-glass/03-phone-menu.png) |
| 4 | Video menu | ![](liquid-glass/04-video-menu.png) |
| 4 | Account menu | ![](liquid-glass/04-account-menu.png) |
| 6 | Selection bar | ![](liquid-glass/06-selection-bar.png) |
| 7 | Confirm dialog | ![](liquid-glass/07-confirm-dialog.png) |
| 8 | Ask panel | ![](liquid-glass/08-ask-panel.png) |
| 9 | Pull-to-refresh mark | ![](liquid-glass/09-pull-to-refresh.png) |
| 9 | Swipe-back mark | ![](liquid-glass/09-swipe-back.png) |
| 10 | Tooltip | ![](liquid-glass/10-tooltip.png) |

## UI effects (`claude/ui-effects`)

Numbers match the suggestion list. GIFs are slowed down so the motion is visible.
Stand-in thumbnails were used where the test library's blank ones hid the effect.

| # | Effect | Screenshot |
|---|--------|------------|
| 1 | Download sheen while merging / unknown size | ![](effects/01-download-sheen.gif) |
| 2 | Edge fades on sideways rows | ![](effects/02-row-edge-fades.png) |
| 2 | Trade-off: a fading row loses the frost on its cards (top) vs not (bottom) | ![](effects/02-row-edge-fades-frost-ab.png) |
| 3 | Thumbnail grows into the player | ![](effects/03-thumbnail-to-player.gif) |
| 4 | Rolling digits: History stats | ![](effects/04-rolling-digits.gif) |
| 4 | Rolling digits: Download badge | ![](effects/04-rolling-digits-badge.gif) |
| 5 | Download progress ring (phone) | ![](effects/05-download-ring-phone.png) |
| 5 | Download progress ring (desktop) | ![](effects/05-download-ring-desktop.png) |
| 6 | Tab bar progressive blur: before / after / with liquid glass | ![](effects/06-tab-bar-progressive-blur-compare.png) |
| 7 | Ask reply fading in as it streams | ![](effects/07-ask-stream-fade.gif) |
| 9 | Theme change revealed as a circle | ![](effects/09-theme-reveal.gif) |
| 10 | Spotlight hover | ![](effects/10-spotlight-hover.gif) |
| 11 | Ambient light in theater mode (on) | ![](effects/11-ambient-light.png) |
| 11 | Ambient light (off) | ![](effects/11-ambient-light-off.png) |

## Round 2

| # | Change | Screenshot |
|---|--------|------------|
| 1 | Thinner download bar (10px → 6px) | ![](round2/01-bar-before-after.png) |
| 1 | Thinner bar's moving light: normal / transcoding / merging (real speed) | ![](round2/01-download-sheen-thin.gif) |
| 1 | Light on every running download: normal / transcoding / merging (real speed) | ![](round2/01-download-sheen-running.gif) |
| 5 | Count inside the progress ring (top bar) | ![](round2/05-ring-desktop-combined.png) |
| 5 | Count inside the progress ring (phone menu) | ![](round2/05-ring-phone-menu.png) |
