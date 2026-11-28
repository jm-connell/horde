# 0045: Horde is licensed under the AGPL-3.0

Status: Accepted

## Context

Horde was released under the PolyForm Noncommercial License 1.0.0. That licence is source-available, not open source: it forbids commercial use, which no OSI-approved licence does. Self-hosters weigh that when choosing what to run and contribute to, so it cost the project trust and adoption.

It also does not fit what Horde ships. The Docker image and the desktop app install the bgutil-ytdlp-pot-provider yt-dlp plugin (GNU GPL v3), which yt-dlp loads into Horde's own Python process. The GPL does not allow its code to be combined with code under a licence that adds a noncommercial restriction.

## Decision

- From the next release Horde is licensed under the **GNU Affero General Public License v3.0 only** (`AGPL-3.0-only`). `LICENSE` is the unmodified licence text, and the copyright notice (jm-connell, sole copyright holder) is in the README.
- Contributions are accepted under the AGPL-3.0 together with the grant in [`CONTRIBUTING.md`](https://github.com/jm-connell/horde/blob/main/CONTRIBUTING.md#licensing-of-contributions) that lets the maintainer relicense them.
- Releases made before the change keep the licence they shipped with.
- The app's footer already links to the source (**Source on GitHub**), which serves the AGPL's network clause (section 13) for an unmodified Horde.

## Consequences

- Anyone may use Horde for any purpose, commercial use included, under the AGPL's terms.
- Whoever distributes Horde, or runs a modified version for other people over a network, must offer those users the source of that version under the AGPL.
- The GPL-3.0 plugin is compatible with Horde's licence (AGPL-3.0 section 13 and GPL-3.0 section 13 allow combining the two).
- As sole copyright holder, and with the contribution grant, the maintainer can still change the licence of future releases without asking every contributor.
