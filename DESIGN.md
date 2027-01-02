---
name: Horde
description: A self-hosted video archive that feels like a home screening room.
# Color and font values below are the DEFAULT theme only. Each user can pick
# another theme, custom colors, custom CSS, a different font and font size, so
# what is normative is the role (ink-950, accent, text-muted, the --font-sans
# hook), never the literal value. Radius, spacing, type scale and motion are
# fixed across themes.
colors:
  ink-950: "#08090c"
  ink-900: "#0d0f14"
  ink-800: "#14171f"
  ink-700: "#1c212b"
  ink-600: "#2a313f"
  accent: "#22d3ee"
  accent-soft: "#67e8f9"
  accent-deep: "#0891b2"
  on-accent: "#08090c"
  text-strong: "#f3f4f6"
  text-body: "#e5e7eb"
  text-secondary: "#d1d5db"
  text-muted: "#878a91"
  danger: "#f87171"
  warning: "#fbbf24"
  success: "#34d399"
typography:
  page-title:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 600
  section-label:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 600
    letterSpacing: "0.025em"
  body:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
  label:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 500
rounded:
  sm: "4px"
  md: "6px"
  lg: "8px"
  xl: "12px"
  full: "9999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "24px"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.on-accent}"
    rounded: "{rounded.lg}"
    padding: "8px 16px"
  button-primary-hover:
    backgroundColor: "{colors.accent-soft}"
  button-secondary:
    backgroundColor: "{colors.ink-900}"
    textColor: "{colors.text-body}"
    rounded: "{rounded.lg}"
    padding: "6px 12px"
  button-secondary-hover:
    borderColor: "{colors.accent}"
  panel:
    backgroundColor: "{colors.ink-900}"
    rounded: "{rounded.xl}"
    padding: "16px"
  video-card:
    backgroundColor: "{colors.ink-900}"
    rounded: "{rounded.xl}"
  chip:
    backgroundColor: "{colors.ink-800}"
    textColor: "{colors.text-secondary}"
    rounded: "{rounded.full}"
    padding: "2px 10px"
  menu:
    backgroundColor: "{colors.ink-900}"
    rounded: "{rounded.lg}"
---

# Design System: Horde

## Overview

**Creative North Star: "The Home Screening Room"**

Horde is the room where the household's archive is shown. The lights are low,
the picture is the brightest thing on screen, and everything else (navigation,
controls, panels) sits back in near-black layers until it is needed. One accent
color marks what is live, selected or actionable; it is never decoration.

It is an app people operate every day, so the system favours precision over
atmosphere: dense but calm lists and grids, small type, consistent spacing,
fast quiet motion. Personality comes from the details (the liquid nav pill, the
card rise, the translucent panels over an optional animated background) and from
the user's own choices. Every user can re-theme Horde, change its font and size,
and add custom CSS, so the system is defined in roles, not fixed colors.

**What is fixed and what is not.** Colors and the font family are user
choices: the values in this file are the default theme, shown so the roles have
something concrete to point at. Design against the roles. What does not change
between users is the structure: which role each element uses, the type scale in
`rem` (it scales with the user's font size), radius, spacing, elevation and
motion.

**Key Characteristics:**

- Dark, layered "ink" surfaces with a single accent per theme.
- Thumbnails and the player carry the color; chrome stays neutral.
- Small, dense type (mostly 12–14px) with clear weight steps.
- Rounded but not soft: 8px controls, 12px panels and cards, pills for chips.
- Quick motion on one curve; nothing waits on an animation.

## Colors

A five-step neutral ink scale plus one accent with a soft and a deep variant.
Values above are the default theme; every theme redefines the same roles as RGB
triples on `:root` / `[data-theme]` in `frontend/src/index.css`, and Tailwind
reads them through `@theme inline` (`bg-ink-900`, `text-accent`, `text-muted`).

### Primary

- **Screening Cyan** (#22d3ee, `accent`): the active nav item, selected
  states, primary buttons, progress fills, focus rings, live and "new"
  markers.
- **On Accent** (`on-accent`, `text-on-accent`): text and icons on an accent
  fill. Dark themes, and earthy (whose accent is a dark brown), use the page
  color; light, frozen and mocha use a dark ink; custom themes pick whichever
  reads better. Never use `text-ink-950` on an
  accent fill: on light themes it is near-white.
- **Lit Cyan** (#67e8f9, `accent-soft`): hover state of accent buttons and
  links.
- **Deep Cyan** (#0891b2, `accent-deep`): pressed or low-emphasis accent.

### Neutral

- **Projection Black** (#08090c, `ink-950`): page background and header. Also
  the phone status bar color.
- **Seat Row** (#0d0f14, `ink-900`): panels, cards, menus.
- **Aisle** (#14171f, `ink-800`): secondary buttons, inputs, hovered rows, chips.
- **Rail** (#1c212b, `ink-700`): borders, rings, dividers, progress tracks.
- **Usher** (#2a313f, `ink-600`): hovered borders, strongest neutral.
- **Text**: `gray-100` (#f3f4f6) for headings and titles, `gray-200` (#e5e7eb)
  for body, `gray-300` for secondary, `text-muted` (#878a91, theme-tuned) for
  metadata. The grays go dark on light pages: `index.css` remaps the
  `text-gray-*` classes for the built-in light themes, and for a custom theme
  with a light background (`data-custom-light` on the root) to colors worked
  out to read on it (`applyToDom.ts`).
- **On a video**: the picture and the scrims over it are dark in every theme, so
  text there is `text-white/90` (`/85` and `/65` for less of it) and
  `text-video-accent`, never the grays or `text-accent`, which follow the page.
  A menu or panel opened over the video has a theme surface and theme colors.
- **Status**: three roles, tuned per theme like `text-muted` so they read
  at 4.5:1 as text on every surface (light themes use deep red, brown and
  green): `danger` (#f87171) for failures and destructive actions, `warning`
  (#fbbf24) for waiting, held and warning states, `success` (#34d399) for
  done, connected and healthy. Use `text-danger`, `bg-danger/10`,
  `border-danger/40` and so on, never `text-red-*`/`amber-*`/`emerald-*`.
  Solid destructive buttons are the exception: `bg-red-600` with white text
  (4.8:1) on every theme. Raw red stays for things that sit on video or mean
  "live" (the LIVE badge and dots, player errors).
- **Marked range**: amber-400 ticks with an amber-400/45 span on the seek bar
  for the clip being picked, so it never reads as the accent playback progress.

### Named Rules

**The Theme Role Rule.** Use the role tokens (`ink-*`, `accent*`, `text-muted`,
`danger`, `warning`, `success`),
never raw hex or Tailwind palette colors for surfaces and accents. A color that
only looks right on the default theme is a bug on the other twelve.

**The Muted Contrast Rule.** Secondary text uses `text-muted`, which is tuned per
theme to 4.5:1. Do not reach for `text-gray-500/600`.

**The One Accent Rule.** The accent marks state and the primary action. If a
screen has more than a few accent elements, something is decoration.

## Typography

**Body Font:** whatever the user picks, through `--font-sans` (`font-sans`).
Inter (with system-ui, sans-serif) is the default; there are 11 presets plus
custom Google Fonts, monospace and display faces among them. Never name a font
family in a component. Root size is per user too (16px default, scaled by the
font size setting), so size in `rem` and let layouts tolerate wider glyphs.

**Character:** One family, small sizes, hierarchy by weight and color rather
than by big type.

### Hierarchy

- **Page title** (600, 1.25rem; 1.5rem bold on a few top-level pages):
  one per page, `text-gray-100`.
- **Section label** (600, 0.75rem, uppercase, wide tracking, `text-gray-400`):
  panel headers such as "Up next" and "Continue watching".
- **Title** (500, 0.875rem): card and row titles, clamped to two lines.
- **Body** (400, 0.875rem): descriptions, settings copy.
- **Label / meta** (400–500, 0.75rem, `text-muted`): channel, date, size,
  duration badges (tabular numbers).

### Named Rules

**The Small Type Rule.** Body copy is 14px and metadata 12px; anything smaller
(10–11px) is reserved for badges over thumbnails. Those are written in pixels
(`text-[10px]`) and still follow the user's sizes: `index.css` lists each one,
so a new size needs a line there. Text fields stay at 16px or
more on touch screens so iOS does not zoom.

## Layout

Single-column app shell under a fixed translucent header. Pages sit in a centred
container with a 16px gutter on phones, wider on desktop; settings and forms cap
at `max-w-2xl`, the library grid and watch page use the full width. The library
is a responsive card grid with an optional channel sidebar (one column on phones, then as many columns as fit the grid's own width at 200px or more each, at most five, four beside the open sidebar, both moved by the Card size setting: `.video-grid`, so docking the chat drops a column and never squeezes the cards). Folded, the
sidebar takes no room: its arrow is the first thing in the header row (home,
tag and channel pages alike) and the page starts at its left edge; open, the
arrow is in the sidebar's own heading, in nearly the same place. The watch page puts
the player first with metadata and a related-videos sidebar beside it on wide
screens and below it on narrow ones. Its buttons are under the title, and on a
phone all of them are in the ••• menu that ends the details line (bare dots,
44px to tap, level with the text and flush with its right edge), never on a line
of their own. They never come after the comments, which load more as they are scrolled or tabbed
through; nor does the play queue where it has no column of its own. The sidebar keeps its column from the
start, while the list loads and also when it stays empty (then it says so in
one muted line), and a library video's player has the picture's own shape
before the file is read: the player never changes size once it is there. Sidebar rows are all one height, set by
their 160px 16:9 thumbnail (the duration is its badge), or by the text beside it
at a large Text size: two lines of title, the
channel, then date · views and marks (Live now, Downloaded) on one line. Spacing is a 4px rhythm, mostly 8px
(`gap-2`) inside components and 12–16px between them; panels pad 16–20px.

Theater mode widens the player to the viewport. With **Ambient light** on
(Settings → Playback, off by default) the picture lights the room: a 16×9
copy of the current frame, stretched full bleed from the top of the player
to 64px below it, blurred 56px, dimmed to 40% brightness and at 50% opacity
(so even a white frame leaves muted text under the player at 3:1 and body
text at 4.5:1), sits behind the page
(`-z-10` in the page shell, so text and panels stay over it; `AmbientLight`).
It is the one glow allowed, because it is the content's own light, not
decoration. It follows a playing video every 1.5s and after a seek, each new
light fading in over the last in 0.6s (linear, a fade only, so it stays under
reduced motion); paused, the last light stays. Never on phones, on a light
page (`--ink-950` that dark text reads better on), under reduced
transparency, in picture-in-picture or in a hidden tab. Under it, "More like this"
is one grid of four cards to a row: the comments take the first three columns,
so the cards fill the fourth for as far down as the comments reach, then all
four under them, every card the same size. The comments' scrolling box grows or
shrinks by up to half a card so the column ends level with the last card beside
it (a short list that cannot grow is not padded: that card may reach past it).
The description, chapters and comments boxes all scroll with the overlay accent
thumb, never a native scrollbar. The mini player docks bottom
right and the play queue docks beside it. A quiet footer (centred
`text-muted` links: Docs, Report a bug or idea, Source on GitHub, then the
version, "Horde v1.5.1", linked to its release notes) closes every
page: pinned to the bottom of short pages, set off by an `ink-800` hairline. Respect `env(safe-area-inset-*)` for
the header and anything fixed to an edge.

The installed app (`display-mode: standalone`) on a phone adds a floating tab
island (`BottomTabBar`): a centred `rounded-full` `.ui-panel` pill with an
`ink-700` hairline and a soft drop shadow, sitting just above the home
indicator (12px off the bottom without one). It follows the panel
transparency, blur and tint but never takes `.ui-panel-legible`: it holds
icons, not text; with Liquid glass on it is clear glass (see Elevation &
Depth). Tabs are 44px-tall capsules with 22px line icons (24px grid, 1.9
stroke, round caps and joins); the current tab fills with `accent/15`
and its label opens out beside the icon, the others are icon-only in
`gray-300`. The user picks the tabs and their order (Settings → Appearance →
Tab bar, `src/tabBar.ts`, at most 5). Behind it the page blurs more the
lower it is, as under iOS's bars: a band from 12px above the bar to the
bottom of the screen, two `backdrop-filter` layers (3px, then 12px) masked
into steps (`ProgressiveBlur`, adapted from Magic UI). The band is the
island's sibling, never its ancestor, catches no taps, and is gone under
reduced transparency and, unless Liquid glass is on, while the panel
transparency is 0%. It slides down out of the way, band and all, while
the on-screen keyboard is up, and as the page scrolls down; scrolling up brings
it back, together with the header (`useHiddenOnScroll`). What sits above it
stays where it is on a scroll. Its height (with the home-indicator inset) is `--horde-bottom-bar` on
`<html>` (0 while it is away for the keyboard); anything fixed to the bottom
of the screen (mini player, queue dock, toasts, floating panels, the phone
Ask panel) adds it to its bottom offset. Bottom sheets and the
bulk-select bar cover it instead. A browser tab has no tab bar.

Two gestures stand in for the browser chrome the installed app lacks
(touch screens only). Swiping right from the left edge goes back (iOS,
`EdgeSwipeBack`), and pulling a page down from its top refreshes it
(`PullToRefresh`): a 40px round glass mark (`ink-900/60` with a backdrop
blur and an `ink-600` ring) drops in under the top bar, its refresh icon
turning with the pull (still under reduced motion), and turns accent (icon,
`accent/60` ring, an `accent/15` tint, never a solid fill) once letting go
will refresh. A page reloads unless it handles the `horde:pull-refresh` event
itself; Recommended reshuffles, like its Refresh button.

## Elevation & Depth

Depth is tonal first: page `ink-950`, panels and cards `ink-900` with a 1px
`ink-700` ring, raised controls `ink-800`. With panel transparency on (the
default), panels and cards become translucent with a backdrop blur over the
optional animated background, so layering reads as glass rather than shadow.
Shadows appear only on floating layers (menus, dialogs, the mini player and
docked queue: `shadow-lg` to `shadow-2xl`) and as a response to hover when the
user's hover motion setting asks for it (lift shadow or accent glow). Spotlight
is light rather than lift: a soft accent radial (full accent at the mouse,
fading through `accent/25`) lights only the hovered card's 1px edge where the
mouse is, never its fill or thumbnail, and stands in for the card's own accent
hover ring.

**Liquid glass** (Settings → Appearance → Panels, off by default) turns the
floating layers into glass: the top bar and phone menu, the tab bar, menus,
toasts, the selection bars, the confirmation dialog, the side panels (Ask,
Tune), tooltips, the Recommended loading note, the skip notice in the player
and the gesture marks. Content in the page flow is never glass. The glass is
a layer behind the host's contents (`<LiquidGlass />` inside a `.ui-glass-host`,
which gives up its own fill, ring and blur), so menus hanging out of a glass
bar keep their own blur. It has an `ink-900/70` body under a faint white top
sheen (at most 40px of it, so a tall panel does not turn grey), a lit 1px rim (inset white highlights, brightest along the top) and a
soft drop shadow, frosted with a 14px blur; the legible kind for text is
`ink-900/85` with a 20px blur. A panel whose text all sits on `ink-800/50`
cards or buttons (`cards`: the Download panel) is `ink-900/65` with a 16px
blur, and the dim behind a phone sheet drops from 40% to 20% black: glass over
a darkened page has nothing to show. Over a white or black page, gray-300 text keeps
4.5:1 on the legible kind and on those cards, and icons 3:1 on the clear one, in every built-in
theme but Nord (`liquidGlass.test.ts`). In Chromium the rim also bends what is behind
it like the edge of a lens: an SVG displacement map drawn for the layer's
size and corner radius (`liquidGlass.ts`) is its `backdrop-filter`, with a
1px blur (8px for text). The rim is 20px wide with a 48 bend on a phone, 14px
and 30 on a computer; bars flush with the screen bend only on the side that
faces the page. WebKit and Gecko drop a backdrop-filter that holds an SVG
filter, so they keep the frost; reduced transparency makes the glass solid.
A glass host never fades as a whole (below full opacity it is a backdrop root
and the glass would see nothing): the gesture marks fade their icon instead,
and toasts, the selection bars, the confirmation dialog, the skip notice and
menus fade their contents, glass and all (`.ui-glass-fade`), while a menu's
collapse opens by its height alone (`.ui-glass-collapse`).

### Named Rules

**The Flat-At-Rest Rule.** Surfaces in the page flow carry no shadow at rest.
Shadow means "floating above the page" or "responding to you".

**The No-Nested-Glass Rule.** A blurred menu never sits inside an element that
is a backdrop root (one with a backdrop blur, a filter, opacity below 1, a
mask, a clip-path or a blend mode) when it hangs outside that element: it would
blur only that element, and the page would show through it sharp. Portal such
a menu out (`FlipMenuPanel` in `useFlipMenu.tsx`), or keep the effect off the
ancestor: the top bar blurs from a `::before` layer behind its contents, not
from the `header` itself.

## Shapes

Rounded rectangles throughout. Controls and rows `rounded-lg` (8px), panels and
cards `rounded-xl` (12px), thumbnails inside a card follow the card, small
badges `rounded-sm`, chips, toggles and progress bars `rounded-full`. Borders
are 1px rings in `ink-700`; selection and focus use the accent (2px outline or a
1px accent ring), not thicker borders.

## Components

- **Buttons.** Take the classes from `button(variant, size)` in
  `frontend/src/components/buttons.ts` and add only layout classes after it.
  Primary: accent fill, `on-accent` text, medium weight, `accent-soft` on
  hover; one per view. Secondary: `ui-panel` `ink-900` fill with a 1px `ink-700`
  border, `gray-200` text, accent border on hover. Quiet: text only,
  `text-muted` to `accent` on hover. Danger: `danger` outline and text,
  `danger/10` fill on hover. Danger solid (the confirm of a destructive
  dialog): `red-600` with white text. Sizes: `md` (px-4 py-2, dialogs and
  forms), `sm` (px-3 py-1.5, settings rows and toolbars), `xs` (px-2.5 py-1,
  12px, inline in lists). Disabled is 50% opacity. All pressables scale to
  0.97 on press (80ms) when the button press setting is on, and get
  `ui-interactive` for the user's hover motion.
- **Video card.** Thumbnail with duration badge and a thin accent progress bar
  for watched position; title (one or two lines), channel and facts below.
  Every grid card's text is laid out by `CardCopy` (`components/cardCopyPlan.ts`)
  in 1.25rem lines (a title line, or a 1rem details line with its gap). A card
  asks its row for its title plus the fewest details lines that show every
  detail whole; the row takes its tallest card. A card with spare lines fills
  them a whole line at a time: it splits its details (channel; date · views;
  likes), then moves the resolution to a line of its own, then adds optional
  facts (library cards: views, date added, size; downloaded channel videos:
  "In your library"). The lines run from just under the title to the bottom of
  the card, and anything that cannot be filled is spread evenly between them,
  so there is never a gap under the title or at the bottom. The action (a small
  accent download icon, a success check when downloaded, Upcoming)
  always sits at the bottom right, never on a line of its own. "+ Queue"
  appears on hover or focus and confirms with a check and "Queued". A
  Recommended card's ⋯ menu sits top-left, clear of it, and also has **Add to
  queue**, the dependable way to queue on a touch screen. Small actions
  inside a card (the download icon, a ✕) keep their look but widen what a
  finger can hit with an `::after` inset (44px on coarse pointers where
  there is room). Cards rise in on mount
  with a short stagger.
  A card for a broadcast that is live says so once, with the red LIVE badge on
  its thumbnail: no ring, no second label. Its viewers stay beside the channel
  name in every row ("PGL · 55 watching"), and move to the thumbnail's bottom
  left only when the name leaves them no room. A related video's card has no
  badge, so there "Live now" marks it. The play mark over a hovered thumbnail
  turns accent under the mouse, like "+ Queue". A button laid over a card from
  outside it (⋯, a ✕) shares a `group ui-card-hover-area` box with the card, so
  the card keeps its hover under it.
- **Audio-only file.** The player shows its thumbnail (contained, on black)
  where the picture would be, with an **Audio only** badge: a note icon and
  11px text on `black/80`, `rounded-sm`, top left, or bottom left in the mini
  player, whose buttons are along the top (`AudioCover`). Without a thumbnail
  the badge stands alone. Presses go through to the player.
- **Recommendation source marks.** Off by default (Settings → Library →
  **Color-code Recommended**, `showRecommendedSources`). When on, in Recommended, a
  1px accent outline over each card says where it comes from: solid `accent`
  (downloaded), `accent/35` (not downloaded, from a channel the user follows or
  has indexed), none (a channel new to them). Square on phones' edge-to-edge
  cards. A legend of keys drawn as tiny cards in the same outlines (the
  plain card's key takes the card's `ink-700` hairline) sits beside the home tabs
  from `md` and at the top of the Algorithm panel on phones. Only the
  theme's accent, so the marks follow every theme; why a card is there is
  its hover title, not a line under it. The faded mark is as faint in the
  legend as on the cards; that is the mark's own contrast, kept on purpose.
- **Home tabs and Recommended header.** Library / Recommended is a real
  tablist (`role="tab"`, `aria-selected`, arrow keys, as on Settings), 40px
  tall on coarse pointers. Library's Sort and Select sit on the tabs' row in
  the header's right-hand slot. On phones they take the row under the tabs,
  Sort at its start and Select at its end. Sort is as wide as its longest
  option (`ThemedSelect`'s `fitOptions`), so another choice moves nothing. Recommended's row below it is the category
  row: "For you" and the user's categories as chips that scroll sideways
  (with arrow buttons when they overflow), then a 1px `ink-700` rule and
  Algorithm and Refresh at the right end, as text buttons from `md` and 40px
  icon squares on phones (sliders and refresh icons, the name kept for
  screen readers). The row shows with "For you" alone when there are no
  categories. In a category, the looser matches follow a muted "Further
  afield" heading with a hairline to the right edge, and the end of the list
  is a centred muted line ("That's everything for now."). Below the category
  row, "Looking on YouTube is off" is one muted line with a **Turn it on**
  link for the admin (`?find=discovery`) and a close ✕ remembered on the
  device; live states (looking, backing off) are an unclosable muted line.
  When new picks are ready, **Show new picks** is a centred accent pill
  above the grid, the view's one primary action.
- **Sideways rows.** A row that scrolls sideways (the category chips,
  Continue watching) fades its content out over the last 28px of each side
  that has more to scroll to, so a phone, which may not show the arrow
  buttons, still shows there is more (`.scroll-fade`, a `mask-image`
  gradient whose sides ease in and out over 200ms). A side at its end stays
  sharp, and a row that fits has no mask: the mask makes the row a backdrop
  root, so while it overflows the frosted chips and cards in it show a
  background image or animation through their tint unblurred.
- **Search placeholder card.** Holds a late result's place in a grid (YouTube
  in mixed search results) so nothing moves when it lands: the video card's
  frame, a thumbnail of `accent/15` fading into `ink-800`/`ink-900` with a
  slow light sheen (none with reduced motion), the user's loading mark in the
  middle, and a line saying what it waits for (`SearchPlaceholderCard`). Not a
  grey skeleton. A moment (captions or a description that match) takes the last
  two lines of its card's text box, never more and never below the card, so the
  cards beside it can fill the same lines and a row stays even: an `accent` mono
  timestamp link, then the caption in `text-xs` with the query's words marked.
  One for each card, a spoken one before the description; "Sections" lists them all.
- **Download job card.** Panel with title, status, thumbnail, progress and
  actions. Cards in Active downloads carry an accent bar on the outline: 4px
  down the left edge, fading out a few pixels into the rounded corners (a
  masked overlay span in `DownloadJobCard`). This is intentional and owner-approved: it marks a
  download in progress at a glance. Keep it even though impeccable's
  side-tab rule flags it.
- **Subscription cards.** The Subscriptions page is a grid (1–4 columns)
  of one-row `ui-panel` cards: a 44px round avatar, the name (truncated) over
  a muted `text-xs` line, small `rounded-full` `ink-800` chips for what is on
  (auto-download, Ask, cleanup) on the same line as the video count, and a
  quiet ⋯ icon button (named
  "Settings for <channel>") that opens the channel settings sheet over the
  page. Cards are tight (8px vertical padding, 40px avatar), up to 4 columns. Channels you do not subscribe to
  sit below as plain hover rows. The add box (a panel from `sm`; on phones no box,
  straight on the page and level with the cards) is one input and a primary
  **Subscribe** that stays disabled until a channel is found; a small spinner
  sits inside the input's right edge while it looks, search results list
  under it as hover rows (32px avatar, name, muted subscriber count), and the
  found channel opens below a hairline (`Collapse`) as a card-like row with
  `Toggle` switches for its options. **Download new uploads** shows a compact
  quality select beside it while it is on, here and on the Download page
  (`NewUploadsOption`).
- **New channel tag.** On a finished download card: an inline `rounded-lg`
  strip with a 10% accent fill and a 30% accent ring, "New channel" in
  accent, the channel name, a small accent **Subscribe** and a quiet **No
  thanks**.
- **Panels.** `ui-panel` sections with a section label header, optional
  collapse (the `Collapse` component, grid-rows 0fr→1fr) and a rotating arrow.
  Actions sit at the right of the header as small outlined buttons, like
  the watch page's Summary section's Regenerate.
- **Live chat replay.** A fixed-height `ui-panel` (heading "Live chat", a
  quiet **Hide** button) whose message list (`role="log"`) keeps the newest
  message at the bottom. Rows are compact: author in `text-muted` (the owner in
  the same `ink-800` chip with `accent` text as a comment's uploader, moderators
  `accent-soft`, members `success`), then the message; no avatars. Super Chats
  and Super Stickers sit on `ink-800` with the amount in `gray-100` and a 4px
  left stripe in YouTube's tier colour, the only place a colour comes from the
  data; membership and gift notices are one `text-muted` 12px line. New
  messages fade in and the list glides up to them (~200ms ease-out) while what
  is on screen stays put, even as old messages drop off the top. Scrolling up
  pauses following; a round `ink-800` "Jump to latest" button (down arrow) floats
  at the bottom centre until it is pressed or the list is back at the bottom.
  A quiet icon button left of **Hide** (a picture with a panel beside or under
  it, named "Move under the video" / "Move beside the video") switches the chat
  between beside the video and under it, where that differs in the layout
  (never in fullscreen, which has one place for it). Moved or hidden with the
  keyboard, the focus goes to the control that takes the pressed one's place
  where the viewer can see it: the moved chat's Move, the "Show live chat"
  button, or beside the picture the arrow on it.
  On the page the chat unfolds and folds (grid rows 0fr↔1fr with a fade,
  250ms `ease-fluid`); beside the picture the player makes or gives back the
  room for it at once (the picture never resizes over time during playback)
  and the chat slides in from the right edge, or out over the picture. A move
  folds one place as the other unfolds. Moved, hidden or shown from the
  keyboard, it changes at once, with no fold or slide.
  Hidden, a small secondary (`xs`) "Show live chat" button brings it back:
  at the top of the sidebar where the chat sits there, otherwise at the end of
  the Description row under the video; never a bar across the column.
  In theater and fit window (window of 1024px or more), and in fullscreen on a
  touch screen, the chat is inside the player instead, to the right of the picture: a flush column as tall as the
  player and `min(24rem, 33%)` of it wide, with a left border and no card
  frame, whose header starts with a quiet right-arrow button (named "Hide").
  Hidden in theater, fit window or touch-screen fullscreen, a 32px round `black/55` button with a left arrow sits at the
  picture's top right ("Show live chat"), shown and hidden with the control
  bar; theater also keeps the small "Show live chat" button in the Description row.
  Under the video (standard view or theater) it is an `h-96` card first in
  the column under the player, above the AI panel and description.
- **Rows and lists.** 4–8px padding, `hover:bg-ink-800`, drag handle on the left
  when reorderable, quiet remove button on the right.
- **Up next.** More than 10 waiting downloads fold into one `ui-panel` line
  (chevron, "Up next", the muted count, a small **Cancel all** at the right)
  under the running cards. Open, it has a line to change every resolution and a
  `max-h-96` scrolling list of 52px rows. What moves a row is at its left: a
  drag handle (not on touch screens) and a quiet arrow-to-top (Download next).
  Then its muted `tabular-nums` place (on phones a badge on the thumbnail, for
  want of room), a 72px thumbnail, and the title over its age, views, length and resolution (a
  quiet menu). Alone at the right, so it is not hit by mistake, a quiet ×
  (cancel). Three or more videos in a row from one channel stand under a sticky
  heading with its name instead of repeating it. A detail that is still looked
  up is a 6px `ink-700` line with the progress bar's moving light. A pressed row
  moves up beside the running cards as a full card, with "Back to Up next" under
  it. A waiting card has the arrow left of its title.
- **A device's own queue.** On the Offline page, more than four videos under way
  show the running one in full and the rest as single lines in one box that
  scrolls (`max-h-80`), so a long list never pushes the saved videos away.
- **Server log.** A full-width page (`max-w-6xl`): level chips (Everything,
  Info, Warnings, Errors), a filter box and a removable "Request …" chip,
  then one `ui-panel` list of `font-mono` `text-xs` rows divided by `ink-800`
  hairlines: muted `tabular-nums` time, the level (muted DEBUG, `gray-300`
  INFO, `warning`, `danger`), the muted short logger name, the message in
  `gray-200`, and quiet muted `req …` / job / Traceback buttons that turn
  accent on hover. Error rows take a `danger/5` wash; a traceback opens under
  its row on `ink-950`. Scrolled away from the top while following, new lines
  wait above and an accent pill near the top says how many.
- **Inputs and selects.** `ink-800` fill, `ink-700` ring, accent focus ring;
  `ThemedSelect` for custom option lists. Its control is a plain `ui-panel`,
  as see-through as the buttons beside it; only the open list is a `ui-menu`.
  The list opens at the chosen option. Option lists and comboboxes take their
  keys from `useListboxKeys`: arrows that stop at the ends, Home/End and
  type-to-select in plain lists, the highlighted option kept in view. In a
  plain select the keys apply each option as they reach it; Escape and Back put
  the one from before back. Where a pick acts at once (Change all…), the keys
  only move the highlight and Enter picks.
- **Menus and dialogs.** `ui-menu` / `MenuFlyout` drop from their trigger in
  150ms; dialogs centre. Both trap focus and close on Escape. Dialogs, sheets
  and panels over the page also close on Back, the topmost first, before Back
  leaves the page (`useFocusTrap`, `useBackToClose`); a panel beside the page
  (Ask on a wide screen) is a part of the window and stays. A form in which
  something was changed asks "Discard your changes?" first
  (`useAskToDiscard`). A modal dialog holds the page still with
  `useScrollLock`; never by hiding `body`'s overflow, which sends the page to
  its top. An open menu
  follows its trigger when the page moves, and changes sides only once it no
  longer fits on the one it is on.
- **Ask in the top bar.** Left of the search box: a square outlined
  `ink-900` icon button the search box's height (34px) with a chat bubble,
  named and titled "Ask" (accent border and icon while the panel is open). The
  search box is 128px, 192px from `xl`, so the links still fit beside both. Under the hamburger layout it is a
  chat icon beside the search icon, hidden while searching and in the
  installed app (its tab bar has Ask).
- **Download progress ring.** While downloads run, a thin accent ring shows
  their mean progress (a job past its download counts as done), so it can be
  followed from any page: around the Download tab's icon in the installed
  app's tab bar (32px, its count badge moved out onto the ring's edge), and
  24px around the Download link's count in the top bar and phone menu, so the
  count and its progress are one badge. `AnimatedCircularProgressBar`, adapted from Magic UI: an accent
  arc from 12 o'clock and an `accent/25` arc for the rest, with small gaps;
  the fill is linear over 300ms and jumps under reduced motion. Nothing while
  downloads only wait; it follows the download count setting.
- **Recent searches.** Focusing the empty search box drops the account's
  recent searches under it on the `ui-menu` surface, right-aligned, at least
  256px wide: a muted uppercase "Recent searches" label, then 36px rows (a
  muted history icon, the query truncated, a quiet × at the right) in a list
  four rows tall that scrolls for more. Arrow keys move through the rows.
- **Channel sidebar.** One list of rows (`ChannelSidebar`): a 24px round
  avatar (`ChannelAvatar`; the initial on `accent/15` when there is no
  picture), the name (`text-sm`, truncated) and a muted `tabular-nums`
  count at the right edge. Rows are `rounded-lg`, 8px side padding, 10px
  gap, `ink-800` on hover and `accent/15` with accent text when current.
  **All channels** leads with a four-tile glyph in an `ink-800` chip the
  size of an avatar. Channels with downloads come first; channels only
  subscribed to follow with no count and no heading (being listed says it).
  Live rows above use the same avatar and padding. Pictures of rows folded
  behind **Show more** load when they are shown.
- **Feed download toast.** Queuing a download from a channel feed shows one
  `ui-panel` card (20rem) in the bottom-left corner with the thumbnail,
  title, a compact resolution select, "Downloading in Ns" and Edit / Now /
  Cancel; it slides in from the left edge. Bottom-left because Ask, the mini
  player and toasts open bottom-right; it lifts above a bottom-docked queue
  and sits above a mini player dragged to the left. Nothing floats on a feed
  while no download waits.
- **Floating panels.** The Ask chat is a non-modal floating
  panel (`ink-900`, `rounded-xl`, `ring-ink-600`, `shadow-2xl`, `z-45`: above
  the mini player, below toasts and dialogs): it opens in the bottom-right corner (above or beside the mini
  player when that is there), drags by its header, resizes from its top-left
  corner like the mini player, and becomes a bottom sheet on phones. On
  desktop its header's expand button (⤢, ⤡ to float it again) docks it: a
  full-height column on the right
  (`ink-900`, `border-l ink-700`, no radius or shadow) from the bottom of the
  full-width nav to the bottom of the window, about 30% of the width
  (360–520 px) until its left edge is dragged (a focusable separator, accent
  on hover; arrows nudge, Home resets; at least 320 px, leaving the page at
  least 480 px). The page and footer make room for it (`--horde-chat-dock`,
  set on the root while docked), the corner mini player moves left of it, and
  a standard player shows as theater, full bleed up to the chat (the related
  list moves under it instead of squeezing the video; leaving theater from the
  player floats the chat, and the saved mode returns when it floats);
  it stays docked across pages until floated again. Escape
  closes it while focus is inside; the page behind stays usable. Its replies
  link settings, pages and videos as small inline chips (`ink-950` fill,
  `ink-700` border, accent text), and put each offered action (Apply a
  setting, Download, Make playlist, Preview CSS) in a card under the reply
  with one primary button; a done card shows a `success` check and Undo.
  A link that leaves the site is followed by its host in `text-muted`
  ("Docs (example.com)"), so it cannot pass for one of Horde's own.
  Its header's minimize button (a chevron) folds it, docked or floating, to
  just its header bar (52px) at the bottom-right, above the mini player when
  that is there (full width above the tab bar on phones); the body stays
  mounted, a docked panel gives the page its width back, and the bar, the
  chevron or the top bar's Ask restores it as it was. Folding and restoring
  glide the box (250ms, `ease-fluid`), like docking does.
  When Ask is focused on a video or channel, a chip sits beside the title
  ("Ask · Cedar Notes ×"): `ink-800` fill, `rounded-md`, accent `text-sm`
  semibold text that truncates first, and a small muted × that goes back
  to asking about anything. When the panel has tabs it sits right after
  the Ask tab, then an `ink-700` hairline and the other tab ("Ask ·
  Northwind × | Algorithm"); the tabs keep their width. There is no source
  menu: each reply's small uppercase byline names where it came from, and
  under the latest reply muted `text-xs` links ("Ask Horde instead", "Ask
  <video> instead") re-ask the same question from elsewhere, underlined in
  accent on hover.
  conversation offers three starter questions as the same outlined chips
  as Horde's suggestions.
  The Recommended **Algorithm** panel uses the same frame (it shows only
  while that feed is on screen). With both open there is still one frame: its
  header turns into tabs (`ink-800` fill on the selected one, `text-muted`
  otherwise; arrow keys move between them), each body stays mounted while
  hidden, and the close button closes the showing tab. Settings in it are
  compact: uppercase `text-[11px]` section labels, range sliders with the
  value on the right and the two ends named under them, `Toggle` switches,
  compact `ThemedSelect`s, and preset chips (rounded-full, accent fill when
  picked). Its mix bar is a 10px rounded bar in accent tints (strongest for
  your channels, `ink-600` for rewatch) with a 4px bar under it for what the
  feed really got.
- **Appearance tab.** Sections run Theme, Font, Background, Motion,
  Panels, Tab bar, Custom CSS, under a row of outlined chips that jump to
  each (hidden while searching). Each kind of option has one picker.
  Background is one dropdown (None, Custom image, then the animations by
  name) with the choice's one-line description beside it; under it only the
  controls that choice uses, sliders two to a row with the value on the
  right. Loaders are 80 px looping chips; nav indicators sit above a sample
  nav to try them on.
- **Sign-in page.** One centred `ui-panel` card (`AuthCard`, `max-w-md`)
  over the theme, background and panel settings of the last account signed
  in on the browser (`LastUserLook`, which draws `BackgroundLayer` with
  that look), so the panel is glass over that account's background; the
  default look until anyone has. Only sign-in and its two-step and
  forgot-password screens wear it; creating the admin, joining and
  required two-step setup keep the default.
- **Found setting.** A link that points at one setting (`?find=`) scrolls it
  to the middle of the screen, focuses it and rings it with a 2px accent
  outline and an 8% accent wash for 1.6s, fading in and out over 300ms.
- **CSS preview bar.** While CSS from the assistant is on trial, a bar is
  pinned top-centre (inline position and the top z-index, so ordinary rules
  in the CSS being tried do not move it) with a countdown, **Keep** and
  **Revert**; the countdown and Escape still revert CSS that hides it.
- **Progress.** Full-width fill moved with `translateX`, linear, on an `ink-700`
  or `ink-800` track; accent for downloads, sky for background jobs, red on
  failure. While a download runs (fetching or a post-download step such as
  merging), a soft light sweeps along the filled part on the
  `horde-search-sheen` keyframe (transform only, 1.8s), so the bar reads as
  live even when its fill stands still: white over the fill, or accent along
  the empty track while there is no percentage yet. Under reduced motion it is
  not shown. `DownloadBar` draws it on the Download and Offline pages.

- **Download button and panel** (`components/download/`). One button on every
  watch page (on a phone an item of the ••• menu, whose dots then have the
  progress ring beside them), the same for a streamed and a library video; what each place can
  do comes from `useStreamPlaces` / `useLibraryPlaces`. The panel (`DropSheet`)
  is a sheet from the bottom on a phone, over a dim that starts below the
  player, and a window that grows out of the button (one scale, 300ms, back into
  it in 200ms) on wider screens:
  neither ever covers the video. In it: two place cards (`PlaceChoice`, also
  the Download page's destination), quality chips with sizes (all 8px corners),
  one main button.
  The button gives a small bump (scale 1.06, 200ms) as it opens the panel and
  none as it closes. Closed with a download under way, the panel shrinks into
  the button's icon, which is then a progress ring around the arrow, and at the
  end a check; otherwise it leaves the way it came. It moves by transform
  only, never opacity, so its blur or glass holds all the way.
- **Places.** Name where a video is kept the same everywhere: **Library**
  ("On your server") and **This device** (which kind it is
  cannot be told for sure: an iPad says it is a Mac; "Offline · In-app" over HTTPS, "Saves a video file" over plain
  HTTP). "Save as a video file" is the plain file.

### Motion

One curve, `ease-fluid` (`cubic-bezier(0.22, 1, 0.36, 1)`, a strong ease-out),
for anything entering, expanding or moving. Durations: press 80ms, hover and
small toggles 150–200ms, menus 150ms, panels and collapses 200–300ms, nothing in
routine UI over 300ms. Progress is linear. Animate `transform` and `opacity`;
new list items enter with `@starting-style` (Tailwind `starting:`). A chat
reply fades in as it streams (Ask, `AiMarkdown`'s `streaming`, `.ai-stream-in`):
each new block or list item, and the newest text of a growing one, eases in
over 150ms (`ease-out`, opacity only). The text is on screen as soon as it
arrives, and text already shown never fades again; under reduced motion it
simply appears (one fade per burst would read as flicker). Modals fade
and scale in from 0.97 (`components/dialogMotion.ts`) and close instantly;
sheets, toasts and the bulk bar slide in from the edge they sit on. Opening a
video from a card grows the card's picture (not its badges) into the watch
page's player, a view transition of 250ms on `ease-fluid` while the rest of the
page crossfades in 150ms (`components/watchMorph.ts`). It plays only when the
video's details are loaded already (a press on a library card starts loading
them, a rest on a stream card warms them), so it never waits on the network;
the old page then waits at most 300ms for the player to render. Otherwise, for
keyboard or modified clicks, under reduced motion and in browsers without view
transitions the link navigates plainly. A press while it plays ends it: the
page under a view transition takes no pointer input. Hover motion only applies
under `(hover: hover) and (pointer: fine)`; Spotlight's light follows the
mouse through one document `pointermove` listener that sets `--spotlight-x` /
`--spotlight-y` on the hovered `.ui-card` (`spotlight.ts`; registered and not
inherited, so a move restyles the light alone) and fades in over 200ms. Under reduced
motion,
fades stay and movement goes. Loading marks show exactly when the page is
busiest, so they move only by `transform` and `opacity` where practical (those run off the
main thread and keep their pace), and under reduced motion hold still and
breathe (`.horde-load-mark`). A theme picked with the mouse (the theme list,
a saved theme's Apply, an extracted palette color) is revealed by a view
transition: the new theme grows as a circle from the centre of what was
clicked to cover the screen, 300ms on `ease-fluid`, with the controls' own
color transitions held off so it lands settled (`themeReveal.ts`). Under
reduced motion it is a 150ms crossfade; key presses, the color pickers,
sync and load just switch. Something moving across the screen rather than
entering (the Dot nav indicator) may use a strong ease-in-out,
`cubic-bezier(0.77, 0, 0.175, 1)`, when `ease-fluid` would cover the trip in its
first few frames. The theater player's ambient light crossfades linearly (0.6s)
because it follows the picture, not the user.

A number that changes on its own (a live viewer count, a download's
percentage, a queue or badge count, CPU and GPU load, a countdown, the History
stats when the period changes) rolls each changed digit
to its new value like an odometer (`RollingNumber`, 300ms on `ease-fluid`): up
the digits when it grew, down when it shrank. It shows still on first render,
its text stays the plain number, and under reduced motion the digits swap in
place. Numbers the user drives (sliders, volume, the player's clock) never
roll.

## Do's and Don'ts

**Do**

- Use role tokens and check new UI on at least the default, light and OLED
  themes.
- Keep the accent for state and the one primary action on a view.
- Use `text-muted` for secondary text and `tabular-nums` for changing numbers.
- Give every new animation a purpose (feedback, continuity, state) and keep it
  under 300ms on `ease-fluid`.
- Acknowledge every action on screen (a state change, a toast or an entering
  item), even when the result lands somewhere else.

**Don't**

- Hard-code hex colors, Tailwind palette grays for surfaces, or a second accent.
- Add shadows to in-flow surfaces, gradient text, or decorative glow (the
  theater player's ambient light is the picture's own light, not decoration).
- Animate `width`, `height`, `top` or `left` on anything that repeats or runs
  during playback.
- Animate keyboard-initiated actions or anything users trigger many times a
  minute.
- Use text glyphs (✕ ▼ ✓ ▶) for icons; they change with the user's font. Use
  the inline SVG icons in `frontend/src/components/icons.tsx` (1em,
  `currentColor`, decorative), and keep the name on the button.
