# 0065: Back closes what is open, through history entries the router does not see

Status: Accepted.

## Context

On a phone, Back is how people close things. In Horde it left the page, with the dialog, sheet or panel and what was typed in it. A web page only learns of Back through its history, so something that is to close on Back needs an entry there. That entry must be gone when it closes any other way (or Back seems to do nothing the next time), must not be in the way of a link inside it, and must survive a reload.

React Router can hold a navigation up (`useBlocker`) only with its data router, which Horde does not use, and counts every entry as a page: a dialog's own would rerun whatever follows the location. `CloseWatcher` does what is wanted without entries, but only in Chromium, and not for a computer's Back button.

## Decision

- **Every open layer has an entry of its own** above its page's, with the same address and router state plus the number of layers open there (`frontend/src/backStack.ts`). Back onto a lower number closes the topmost ones.
- **Only once the page has been touched** (clicked, tapped or typed in) since it loaded or since the browser went back. Browsers pass over an entry that a page made without that when their Back button is pressed, and Chrome passes over the app's earlier pages with it: Back would leave Horde. A dialog that appears by itself gets its entry at the first touch.
- **It leaves none behind.** A layer closed any other way is gone back over at once. A page opened from a layer takes the layer's entry. After a reload, which closes a dialog, the app steps off the dialog's entry.
- **The router does not see it.** It is given a `window` of ours, which passes on pops between pages only and holds the router's own navigations for the few milliseconds in which one of our moves is under way.
- **It is done in the shared parts.** Every dialog and sheet with a focus trap has it from `useFocusTrap`: Back does what Escape does. The Download panel, the phone's menu, the narrow channel list and, on a phone, the Ask and Algorithm panel call `useBackToClose`. On a wider screen that panel is beside the page, floating, docked or folded: a part of the window that stays from one page to the next, so Back leaves it alone.

## Consequences

- A new dialog that uses `useFocusTrap` with `onEscape` closes on Back with nothing else to do. One that cannot close now returns `false` from it.
- **Opening a layer drops the pages ahead**, as opening a page does: after Back to a page and a dialog there, Forward no longer leads where it did. Once the layer closes, Forward is enabled in the browser until the next navigation, and does nothing.
- **Before the first touch, Back goes back a page**, as it did before, with a dialog that appeared by itself still open. It does not answer such a dialog: one of the page goes with it, one of the app ("Restore finished") stays.
- **Back does not throw away what was typed.** A form that closes on Back or Escape asks first when something in it was changed (`useAskToDiscard`): the video's details and note, a channel's name. Ask keeps the question being typed instead. Back pressed again before the question is touched leaves the page, as above. The account editor is part of its page and closes on Back only to ask this, so there **Discard** goes on to leave the page (`BackStack.leave`).
- Back is Escape. On a dialog where Escape gives an answer, as "Not now" on "Restore finished", so does Back.
- Left out on purpose: Forward after a link in one of two layers that were open together (Ask and the menu on a phone, a sheet and its question). It stops at the page before the link, or returns there. Putting it right means holding each such link until the browser has gone back over both, while the page it opens already reads its address.
- On a phone or tablet, an open menu or select list closes on Back too (`useMenuBackToClose`): it covers what was being filled in, and Back is the way out people try. With a mouse, where a click beside it is as near, it does not.
- Select mode (the library's and the history's) ends on Back on every device, with what was selected. The phone's search box closes on Back while it has no results under it; Back from the results leaves the search, box and all.
- Only the browser's own button passes over entries, not `history.back()` or Playwright's `goBack`. `frontend/e2e/browser-back.spec.ts` presses it through a small extension.
