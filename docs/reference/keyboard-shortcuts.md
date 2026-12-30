# Keyboard shortcuts

Player shortcuts are handled globally while the full player is active. They mirror common YouTube-style bindings. Every key below except ++escape++ can be rebound under **Settings → Playback → Hotkeys**; the table lists the defaults.

## Shortcuts

| Key | Action |
|-----|--------|
| ++slash++ | Focus the search bar (any page) |
| ++space++ or ++k++ | Play / pause |
| ++c++ | Cycle captions / subtitle track |
| ++t++ | Toggle theater mode; not in a [small window](../guides/player.md#layout-modes), where the player has the full width already |
| ++f++ | Toggle windowed fullscreen (in-page); not on a phone |
| ++escape++ | Exit windowed mode (when currently windowed) |
| ++arrow-right++ | Seek forward 5 seconds |
| ++arrow-left++ | Seek backward 5 seconds |
| ++arrow-up++ | Volume up (~5%) |
| ++arrow-down++ | Volume down (~5%) |
| `>` or `.` | Increase playback speed one step |
| `<` or `,` | Decrease playback speed one step |
| ++n++ | Seek to next chapter (when chapters exist) |

!!! note "Mini player"
    These shortcuts are **disabled while the mini player is active** so typing and browsing are not hijacked. Expand back to the Watch page (or docked player) for hotkeys. See [Player architecture](../design/player-architecture.md).

!!! note "Form fields"
    Shortcuts are ignored when focus is in an `INPUT`, `TEXTAREA`, `SELECT` or any `contenteditable` element so you can type titles, notes, and search queries normally. They are also ignored when ++ctrl++, ++alt++ or ++cmd++ is held, and ++space++ is left to a focused button or menu item, the arrow keys to a focused slider or menu. A volume set with the mouse gives the arrow keys back to the player.

!!! tip "Turn single-character hotkeys off"
    **Settings → Playback → Hotkeys → Single-character hotkeys** disables the letter, punctuation and ++space++ shortcuts (WCAG 2.1.4), for example when speech-input software types into the page. Arrow keys and ++escape++ keep working. The choice is stored with the other playback preferences.

## Past the menu

The first ++tab++ on a page shows **Skip to content**; ++enter++ on it moves the focus past the menu, and on Home past the channel list too.

## Menus and dialogs

Menus (video actions, stream quality, download quality, bulk playlist picker) open with ++enter++ or ++space++ on their button. ++arrow-down++ / ++arrow-up++, ++home++ and ++end++ move between items, ++escape++ closes the menu and returns focus to its button, and ++tab++ closes it. The player's speed menu starts on the speed in use; the arrow keys go from preset to preset and ++tab++ reaches the slider under them. Dialogs keep ++tab++ inside them, close on ++escape++ and give focus back to where you were.

## Tips

- ++space++ calls `preventDefault` so the page does not scroll while toggling play
- Caption cycling with ++c++ works with ++shift++ equally (`C`)
- ++n++ only runs when the current video has parsed chapters and jumps to the next chapter start after the playhead

Day-to-day player behavior: [Video player](../guides/player.md) and [Watching](../guides/watching.md).
