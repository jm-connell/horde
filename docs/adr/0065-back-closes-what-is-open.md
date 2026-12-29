# 0065: Back closes what is open, through history entries the router does not see

Status: Accepted.

## Context

On a phone, Back is how people close things. In Horde it left the page, with the dialog, sheet or panel and what was typed in it. A web page only learns of Back through its history, so something that is to close on Back needs an entry there. That entry must be gone when it closes any other way (or Back seems to do nothing the next time), must not be in the way of a link inside it, and must survive a reload.

React Router can hold a navigation up (`useBlocker`) only with its data router, which Horde does not use, and counts every entry as a page: a dialog's own would rerun whatever follows the location. `CloseWatcher` does what is wanted without entries, but only in Chromium, and not for a computer's Back button.

## Decision

- **Every open layer has an entry of its own** above its page's, with the same address and router state plus the number of layers open there (`frontend/src/backStack.ts`). Back onto a lower number closes the topmost ones.
- **It leaves none behind.** A layer closed any other way is gone back over at once. A page opened from a layer takes the layer's entry. After a reload, which closes a dialog, the app steps off the dialog's entry.
- **The router does not see it.** It is given a `window` of ours, which passes on pops between pages only and holds the router's own navigations for the few milliseconds in which one of our moves is under way.
- **It is done in the shared parts.** Every dialog and sheet with a focus trap has it from `useFocusTrap`: Back does what Escape does. The Download panel, the phone's menu, the narrow channel list and, on a phone, the Ask and Algorithm panel call `useBackToClose`. On a wider screen that panel is beside the page, floating, docked or folded: a part of the window that stays from one page to the next, so Back leaves it alone.

## Consequences

- A new dialog that uses `useFocusTrap` with `onEscape` closes on Back with nothing else to do. One that cannot close now returns `false` from it.
- After a layer closes, Forward is enabled in the browser until the next navigation, and does nothing.
- Dropdown menus, the phone's search box and select mode do not close on Back.
