# Changelog

All notable changes to Horde are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Release steps are in
[docs/development/release-process.md](docs/development/release-process.md).

## [Unreleased]

## [1.6.1] - 2026-12-30

**TL;DR**

- **Horde can live at a path of your address**, such as `example.com/horde`.
- **Far fewer requests to YouTube and to your DNS server.** Horde looks who is live
  only while somebody wants to know.
- **On a phone, everything you can do with a video is in one ••• menu**, and Back
  closes what is open before it leaves the page.
- **Parental controls go further.** They can hide comments, live chat and links to
  other sites, and cover the videos saved on a device.
- **Subscriptions show up complete at once**, and the newest videos of one you just
  added reach Recommended.
- **Settings say more with fewer words**, and searching keeps up with your typing.

**Upgrading to v1.6.1 does not require any additional action after upgrade.** The
database is unchanged. A server that subscribes you to a channel when you download
from it goes on doing so; you can change that under Settings → Library →
Subscriptions. Members you already limited with parental controls keep seeing
comments and links until you hide them in their account.

### Reported issues fixed in this version

- **[#275](https://github.com/jm-connell/horde/issues/275): a constant stream of
  DNS lookups for YouTube.** A live check of one channel went through up to three
  redirects, each with its own lookup, for every channel, every five minutes, day
  and night. It is one request now, made only while Horde is open somewhere or you
  want to be told when a channel goes live.
- **[#276](https://github.com/jm-connell/horde/issues/276): no way to run Horde at
  a path behind a reverse proxy.** Set `HORDE_BASE_PATH=/horde`; the proxy no longer
  has to rewrite anything.
- **[#281](https://github.com/jm-connell/horde/issues/281): searching at every
  letter froze the browser and lost what was typed.** The page now follows a moment
  after you stop typing.

Thank you for the reports! If any of these issues are not resolved with v1.6.1,
please say so on the issue or open a new issue.

### Added

- **Horde can live at a path of a shared address,** such as
  `https://example.com/horde`. Set `HORDE_BASE_PATH=/horde` and point your reverse
  proxy's path at Horde; no rewriting of pages is needed any more. Sign-in, videos,
  live streams, the wiki, the installed app and offline videos all work there. A
  name of its own (`horde.example.com`) is still the better choice when you have
  one: [how, and what to know](docs/ops/remote-access.md#base-path) (#276).
- **Import tells you when you already have a file.** A second copy names the video
  it is the same as, whatever the file is called, and you decide what to do with
  it.
- **Parental controls can hide comments and links to other sites.** For an account
  limited to chosen channels you choose whether it sees YouTube comments and live
  chat, and links that lead out of Horde. Hidden, addresses are cut out of
  descriptions altogether, so they cannot be copied either. Both start hidden when
  you limit somebody; accounts that are limited already keep what they see until
  you change it.
- **"Skip to content" for the keyboard.** It is the first Tab on every page, on
  Home past the channel list too.

### Changed

- **Downloading a video no longer subscribes you to its channel.** Horde offers it
  instead, on the download's card and as a small line in the **Download** menu,
  once per channel and never for sites without channels to subscribe to. A server
  that already has its settings saved keeps what it does now; an administrator can
  change it under Settings → Library → Subscriptions.
- **Horde asks YouTube who is live only while somebody wants to know.** Before, it
  asked about every subscribed channel every five minutes, day and night. Now it
  does while Horde is open somewhere, or when you turned on the **Subscribed
  channel went live** notification. Channels that streamed in the last month are
  checked every five minutes, the others every six hours. With 1,000
  subscriptions that is about 2,300 requests on a usual day instead of 37,000.
  Opening Horde after a while, the live list takes a few seconds to fill. See
  [ADR 0064](docs/adr/0064-live-checks-only-while-somebody-looks.md).
- **Ask can turn off reading captions.** Horde fetches the captions of your
  channels' newest videos from YouTube in the background, for Ask and for **Said in
  videos** in the search bar. An administrator who does not want that can tell Ask
  to stop it for every channel; what is indexed already still works.
- **Subscribe to a pasted channel without downloading its uploads.** The Download
  page has two switches now, **Subscribe** and **Download new uploads**, and each
  does only what it says: the channel's older videos are left out unless you pick
  them.
- **Clearing the downloads list clears your own.** An administrator is asked
  before other people's finished downloads go too; for everybody else they stay.
- **"Copy link" copies the address of the video in your Horde.** Library videos
  have it now too, and whoever opens the link lands on that video after signing
  in. For a stream, the original address is under **Copy YouTube link**.
- **On a phone, everything you can do with a video is in one ••• menu,** at the end
  of the line with its channel and date. The buttons came after the description and
  all the comments. While something downloads, its progress ring sits beside the
  dots. In a narrow window the buttons are right under the title, and **Up next**
  comes before the comments in both.
- **The Download panel is tidier.** The qualities fill their rows instead of leaving
  one alone on a second row, and a library video no longer shows all of them for a
  moment before the ones YouTube really has.
- **A search result shows one match, on its card.** The lines a video was found by
  hung below it and pulled the cards beside it apart. The best one now takes two
  lines of the card, and rows are even; **Sections** still lists them all.
- **The arrow under a video goes back to where you opened it,** at the same place,
  as Back does. A video opened from a link still leads to the library or its
  channel.
- **Browser tabs and bookmarks are named after the page,** such as "Kiln fire ·
  Horde", instead of "Horde" for all of them.
- **Sorting by Title starts at A.** It started at Z.
- **Subscriptions show how many subscribe to each channel.** Only channels with a
  downloaded video had the number. It comes from the page the picture is read from,
  so YouTube gets no more requests.
- **Less text on the Settings, Subscriptions and Account pages.** The paragraphs
  under the headings are gone, long pages are grouped under short headings, and
  labels say what a setting does: **Progress expiry** is **Forget video progress
  after** now, and **Hold-click speed** is **Speed while holding down**. What stayed
  is what could cost you data, money or disk space.
- **Home uses its whole width when the channel list is folded.** The list left an
  empty column down the page for one arrow, which is now beside **Library** and
  **Recommended**.
- **Pick the quality of a channel's new uploads as you subscribe.** It is beside
  **Download new uploads** once that is on, on the Subscriptions and the Download
  page. One always took 1080p before, the other whatever was chosen for the videos
  below it.
- **Two-step sign-in is called two-factor authentication.** It works as before.
- **Save as preset** names your own mix of recommendations. It was called "Save
  as…", and was also offered when there was nothing of yours to save.

### Fixed

- **The next video no longer takes your note along.** When a video ended while you
  were writing a note, editing its details or picking a clip, Horde went on to the
  next one and the text was gone. It now waits. A link on the page asks before it
  drops what you typed, and so does closing or reloading the tab.
- **The mini player no longer takes you off the page.** When its video ended, Horde
  opened the next one's page, whatever you were doing. The queue now goes on in the
  mini player, and nothing else starts there by itself.
- **The countdown to the next video fits a phone,** and looks like the rest of
  Horde. Its buttons were cut off at the edge of the picture. **Escape** and playing the video again stop it now.
- **A clip or a copy on your device no longer marks the video as replaced.** The
  Download page crossed the video out, though it was still in the library.
- **Subscriptions show their pictures and counts at once.** Horde forgot them with
  every restart and read each channel's page from YouTube again, one by one, while
  you waited. It keeps them now, and a list with many channels asks YouTube for far
  less. The **Ask** tags, seconds late on a large server, come with the list too.
- **New uploads of a channel you just subscribed to show up in Recommended.** Horde
  listed a channel only once somebody opened its page, and went through hundreds of
  its older videos before it looked at the next channel. Now subscribing is enough,
  and every channel's newest videos come first.
- **Recommended leaves out channels you unsubscribed from.** They came back as "New
  channel for you". Horde also stops reading a channel's captions for **Ask** when
  nobody subscribes to it any more, unless you turned Ask on for it yourself; what
  it has read still answers.
- **Horde asks about a video's title only when YouTube's has changed.** After you
  renamed one, the question came back on every visit, even after **Keep mine**.
- **Closing a question leaves the page where it was.** On long pages, such as
  Settings and Account, it jumped to the top.
- **The time and the quality no longer overlap in the player** on a phone with the
  largest text.
- **Subscriptions show who is live,** with a link to the broadcast. On a phone
  there was no other place for it.
- **The YT switch in the search bar is only shown to administrators.** For everybody
  else it answered "Administrator access required".
- **The keys go back to the player after you set the volume with the mouse.** Space
  scrolled the page and the arrows changed the volume; now they pause and seek
  again. Reached with Tab, the slider still takes the arrows.
- **Up next can be reordered with the keyboard.** Tab to the grip and press the up
  and down arrows. Removing a video with the keyboard moves on to the next one
  instead of losing your place.
- **Changing `--accent` in custom CSS recolors links, the logo and the open menu
  item too.** The example in Settings and the wiki's recipe now cover the whole
  accent in every theme.
- **Settings → System agrees with itself about updates.** The checklist no longer
  reports a failed check on a server that is up to date, and when a check does
  fail, Updates says so.
- **"More like this" shows its last line whole at a large text size,** the "?" on a
  YouTube result no longer covers **+ Queue**, and making a playlist no longer
  scrolls it out of sight.
- **A backup without videos says which ones you would lose.** Files you imported
  have no link to download them from, so "No videos" now shows how many it leaves
  out, and the automatic backups say it too.
- **An invite link that only works on your own computer says so.** If you have
  Horde open at `localhost` or `127.0.0.1`, a note beside the link tells you to
  make it at the address the others use.
- **Import names the files it can't take.** Drop an .avi or a photo together with
  videos, and the list shows which files were left out and which types work. A
  link without https gets a readable message there too.
- **Deleting your own account says that it is yours,** and that you will be signed
  out. The welcome for a new member only suggests what the account can do.
- **Parental controls now cover videos saved on a device.** An account limited to
  chosen channels finds only those channels' saved videos, also without a
  connection and whoever saved them. Taking a channel away hides its copies the
  next time the device reaches the server, and giving it back shows them again.
- **Parental controls can't be left half set up.** The account editor has one button,
  **Save now**, for the account type, the permissions and the parental controls;
  nothing changes until you press it, and leaving with unsaved changes asks first.
  Turning them off
  and on again keeps the chosen channels, and channels can be chosen that nobody
  has downloaded from, if somebody here is subscribed.
- **An allowed channel stays allowed, however it is written.** One chosen from the
  subscriptions stopped working in places after its first download, because
  YouTube gives a channel two addresses; Horde now keeps both. Names and handles
  with an accented or non-Latin capital are recognized, two allowed channels of
  the same name are both listed, and the parental controls show a chosen channel
  once, ticked. Taking a channel away also takes its videos off a page that is
  open.
- **A shared device keeps less of the account before.** Pictures and subtitles the
  browser had kept, **Up next**, and the last page behind Back could show the next
  account what the one before had watched, a child with parental controls too.
- **Private downloads can be unlocked while a child is signed in.** Without a
  connection the Offline page left the unlock out for an account with parental
  controls, so a parent could not get at their own videos.
- **A shared phone can be handed back without a connection.** After unlocking your
  private downloads, **Lock again** returns to the account before. Signing out there
  shut everybody out of the saved videos until the connection was back, and then
  you were still signed in; Horde now says that it takes a connection.
- **A child with parental controls finds every chosen channel on a phone.** The
  Subscriptions page lists them, also those nobody has saved a video from. The
  list of users marks limited accounts.
- **Saved videos play on a device without free space** where an account with
  parental controls had signed in. A download to the device also waits when
  another account signs in, instead of failing.
- **Removing an account no longer opens its downloads to others.** What it had
  downloaded to a device and left on the server became visible to every member,
  private or not. Now only administrators see it.
- **Typing in the search bar and on the Subscriptions page no longer stutters.**
  With many videos or subscriptions the whole page was drawn again at each letter,
  which froze the browser for seconds. It now follows a moment after you stop
  typing (#281).
- **History counts a finished video once,** in its chart as in the total above it. A
  video from 21 years ago is no longer 22 years old, tags on the Subscriptions page
  are not cut off, and **Refresh tags (AI)** is only offered when AI is set up.
- **Live checks no longer flood your DNS server.** Every check of a subscribed
  channel, every five minutes, went through up to three redirects (in the EU,
  by way of YouTube's consent page), each with its own request and DNS lookup.
  It is one request now (#275).
- **Videos deleted from YouTube no longer hold up the others.** The daily refresh
  of titles, views and captions tried them again every hour, and twenty of them
  kept every other video from being refreshed at all.
- **Fewer pointless requests to YouTube.** A channel that is gone is no longer
  tried again every hour by Ask, for good. While YouTube refuses to answer, Horde
  asks once in a while instead of about every channel and video, and picks up where
  it left off when YouTube answers again.
- **When YouTube refuses your server, Horde says so.** The message no longer
  sends you to a PO token provider that works, and a stream or a pasted link
  that failed has a **Retry** button.
- **A channel opened while the server is offline is no longer shown as empty** for
  the next five minutes. Horde says that it could not load it.
- **Live channels no longer drop off the list between checks** when
  `HORDE_LIVE_POLL_SEC` is set to more than 20 minutes.
- **A video keeps playing when you open another page.** Going to Playlists,
  Subscriptions, Download or Import paused it; it now goes on in the mini
  player on every page.
- **Keys scroll the page again while the mini player is open.** The arrows changed
  the volume and skipped in the video, and Space paused it. As the shortcuts page
  says, the player's keys now work only on the player's own page.
- **The channel list stays open after a narrow window.** Making the window narrow
  collapsed it for good, on your other computers too.
- **The player no longer shrinks just after a video starts.** In the normal view
  it keeps the room for "More like this" from the start, also when there is
  nothing to list, and a vertical video gets its shape at once. In a window too
  narrow for a side column, "More like this" is under the player again instead
  of missing.
- **The player's speed menu closes when you pick a speed,** as the quality menu
  does; its slider stays open for finding one. Picked with the keyboard, a speed
  or a quality leaves the focus on the menu's button.
- **H.264 and HEVC videos in an .mkv file play again** in browsers that can play
  them. Horde said "This device can't decode H.264 video" and offered a copy it
  then would not make.
- **A video whose file is gone says so.** When a file was moved, renamed or
  deleted outside Horde, the watch page said to check your connection. It now
  says the file isn't there and where it belongs, with **Download again** where
  there is a link.
- **A video downloaded as audio only looks like audio.** The player shows its
  thumbnail with an "Audio only" badge instead of a black box, and Horde no
  longer starts on seek previews for it each time you open it.
- **Back closes what is open first.** A dialog, question, sheet or the phone's
  menu closes, topmost first, instead of the page behind it going away; so do
  Ask on a phone and any open list or menu on a phone or tablet. The iPhone app's
  swipe from the left edge does the same.
- **A finger can move the mini player** on a tablet. It stopped after a few pixels.
- **Back returns to your place on a long channel page**, with the same tab, sort
  and search, instead of the top of its first videos.
- **A search survives a reload.** It is in the page's address now (`/?q=…`), as an
  open channel is, so Back and Forward go in and out of it too.
- **"Keep my downloads private" says what it does not cover.** Administrators see
  downloads to a device in the download list, private or not.
- **Clearer words for a link that does not work.** A page without a video was
  called removed or private, and text that is no link "not a valid URL". Horde now
  says what is wrong with it.
- **A custom theme with a light background is readable.** Its text goes dark and
  its panels and boxes get visible edges, as in the built-in light themes.
- **More of Horde works with the keyboard alone.** The size settings take Enter and
  Space, Tab reaches the player in Fit and brings hidden controls back, the speed
  menu has its own arrow keys, and Escape in a list brings the old choice back (a
  theme, for example). Theater, Fit, the ☰ menu and questions opened from a menu
  keep the focus, the channels found on the Subscriptions page follow the arrow
  keys, and the Download page's errors are read out.
- **Large text and zoom hide less.** The menu scrolls when it is taller than the
  window, and a channel's buttons wrap on a phone.
- **The player's controls can be read in light themes.** They are on the video,
  which is dark, but turned dark with the page's text.
- **Selects are as see-through as the controls beside them.** The library's sort
  select, and every other one, had a more solid fill than the buttons next to it.
- **The library's sort select fits its text.** It no longer has empty space after
  "Recently added", and stays the same width whichever sort you pick.
- **Turning a channel's automatic downloads or cleanup off works right away.** The
  switches in the channel's settings were forgotten unless **Save** was pressed
  too, so a cleanup you had turned off went on moving videos to the trash.
  Turning one on still waits for **Save**, and now says so.
- **A failed or cancelled download is no longer called "Working…".** One that
  ended before its title was known shows its link.
- **Resync metadata says what it did.** Resyncing selected videos always said
  "Synced 0 videos"; now it says how many were synced once that is known, and
  why others were not: no source link, YouTube refusing the server, or a sync
  that runs already.
- **A download to somebody else's device no longer says "To this device".** It
  says whose or which device, as far as you may know.
- **No AI jobs pile up while AI is not set up.** Following a channel queued
  hundreds that waited for good. They are taken off the queue, and what needs
  embedding is found once you set a provider up.
- **No refusals for things you did not do.** An account that may not download, or
  is limited to some channels, got a red message on nearly every page, from
  requests Horde made by itself. It no longer makes them.
- **Private videos of a removed account can be deleted from a shared phone.**
  Only their owner could, who can no longer sign in. The Offline page now offers
  it to whoever uses the device, without showing what they were.
- **Videos saved straight to a device have subtitles.** Only library videos did.
  The English ones come along with one more request to the site; videos saved
  before have to be saved again.
- **Home opens quickly with a large library.** With 1,000 videos the browser could
  freeze for ten seconds or more when you went back to Home or searched from
  another page.
- **Back returns to your place in Recommended and in the search results,** with
  the same cards in the same order, also after a long video.
- **Back no longer throws away what you typed.** Horde asks before it discards a
  note, a video's details or a channel's new name, and Ask keeps a half-typed
  question. Back also ends selecting videos before it leaves the page, and goes
  one step back in the first setup.
- **One Back after signing in leaves Horde** for where you came from.
- **A page left paused no longer overwrites your newer place.** If you watched on
  elsewhere, pressing play on the old page now goes to the newer place first.
- **Adding a channel to Ask by hand works again,** and so do its live streams and
  its own limit. The server refused these changes.
- **Every quality can be picked on a phone.** Held upright, the top of the list
  (Auto and the highest qualities) was cut off by the edge of the picture.
- **A small or zoomed window keeps the player's controls.** With a mouse you get
  volume, picture-in-picture and Fit there, and a click plays and pauses.
- **The mini player no longer covers a tablet's screen.** It starts at about half
  of the window until you resize it.
- **Card previews stay silent while a video plays.** Their sound played over the
  mini player.
- **The player's controls stay up after a tap** on a touch screen where a mouse
  had been used too.
- **The top bar no longer overlaps itself in Theater** with a 4:3 video, nor grows
  when a download starts.
- **"Save a clip" shows its form when you pick it,** instead of below the edge of
  the screen, and a clip has the chapters of its own part. Clips you saved earlier
  keep the old ones; remove the time lines from their description to clear them.
- **"Next part" is only said of videos that are one.** Another song could be
  called that because both titles said "(Official Video)".
- **A small video is offered in its own size.** The Download menu says 240p for a
  240p video, not 480p, and saving it no longer ends with "Requested 480p but file
  is 240p".
- **Offline, a video that is not saved on your device says so.** It used to say
  "Video not found", also after the connection was back. Now it links to your
  offline videos and loads by itself once you are connected.
- **Playlists work better on a phone and with the keyboard.** The buttons of an
  open playlist no longer lie on top of each other, titles have room, the arrow
  keys on the handle put videos and playlists in order, the search box keeps the
  cursor after each video you add, and **+ Playlist** says who will see a new one.
- **A running upload is still there when you come back to Import,** and closing
  the tab in the middle asks first. An upload that your reverse proxy refuses as
  too large says so, and stays until you dismiss it.
- **Import keeps up with the folder.** Files that are gone leave the list, a
  thumbnail that is being made says so instead of showing a broken picture, and
  members are told that everybody sees the same files.
- **Recent downloads.** A finished download keeps its channel, administrators are
  told whose download failed, and members can no longer take other people's cards
  off everybody's list.
- **The settings search finds more:** what is on the Account page, such as invite
  links, password and two-factor authentication, and settings by their name, such as "Show
  live chat" and "PO token".
- **Clearer about what a switch or button does.** "Keep my downloads private" says
  when it is not on yet, turning on two-factor authentication says that it signs out your
  other browsers, the two download permissions say what they cover, and clearing
  Continue watching asks first.
- **Clearer words.** A busy server no longer speaks of "too many link checks",
  History says how much of the library you started, the percentage on a channel's
  cards reads "99% liked", its switch is called **Include undownloaded**, the
  YouTube history import says that your views are in History, an address without a
  video or playlist says so, and the welcome card says where Ask really is.
- **The first setup is easier to follow.** The bar shows all eight steps, and the
  step about video formats asks about your devices.
- **The API reference at `/docs` works again, also without internet,** and `/wiki`
  opens the documentation without the last slash. The documentation's search shows
  its results on a phone.
- **Easier to monitor and to run behind a proxy.** A new monitoring token comes
  with the addresses to use it at, and the Security card names what your proxy
  leaves out.
- **Screen readers hear about downloads,** when yours start and are done, and the
  buttons on a card name their video.
- **Small labels follow your text size,** the sign-in page keeps it, and the
  search box on a phone has room for your words with the largest sizes.

## [1.6.0] - 2026-12-29

**TL;DR**

- **YouTube downloads and streams are far more reliable.** They recover when
  YouTube refuses them or the connection drops, and streams start sooner.
- **Downloaded videos with subtitles play on iOS 27 again**, and long ones play
  offline on an iPhone.
- **One Download button on every video**, for the library or this device.
- **Whole channels download properly**, one video at a time, in a queue you can
  reorder.
- **Backups you can restore on a new Horde**, on a schedule if you like.
- **Better recommendations**, and a "More like this" that goes on as you scroll.

**Upgrading to v1.6.0 does not require any additional action after upgrade.**
The new scheduled backups take over from the nightly database copy and its
settings; old `horde-nightly-*.db` files can be removed by hand. Library videos
with a title YouTube translated take the translated one at their next metadata
sync, unless you renamed them.

### Reported issues fixed in this version

- **[#264](https://github.com/jm-connell/horde/issues/264): downloaded videos
  did not play in Horde on an iPhone**, in AV1 or H.264, though the same files
  opened on their own in Safari. iOS 27 refuses a video whose English subtitles
  are attached before it has loaded. They are now attached after.
- **[#277](https://github.com/jm-connell/horde/issues/277): downloading a
  channel hung at the first video it could not get.** Each video is now a
  download of its own, so one that fails or is cancelled leaves the rest alone.
- **[#280](https://github.com/jm-connell/horde/issues/280): channels showed
  twice in Subscriptions or lost track of themselves.** A channel's two YouTube
  addresses now count as one, unsubscribing removes it, Channel settings agree,
  and Back returns to the channel you came from.

Thank you for the reports! I'm happy to see Horde being used and look forward to
hearing from more users. If any of these issues are not resolved with v1.6.0,
please say so on the issue or open a new issue.

### Added

- **A long download queue folds up.** Running downloads stay as cards; more
  than 10 waiting ones become one "Up next" line that opens into a scrolling
  list. Waiting downloads can be dragged into another order or sent to the top
  (Download next), given another resolution one by one or all together, or all
  cancelled at once. Queueing more than 100 videos at
  once asks first.
- **A pasted channel is treated as a channel.** The Download page lists its
  videos to pick from, and one switch subscribes to it and downloads its new
  uploads, instead of syncing it like a playlist.
- **One box on Playlists** takes a name for a new playlist or the link of a
  YouTube playlist to subscribe to. A channel or video link leads to Downloads.
- **Liquid glass.** Settings → Appearance → Panels → Liquid glass turns the
  top bar, the phone tab bar, menus, toasts, selection bars, dialogs, the Ask
  panel, tooltips and the phone's gesture marks into glass with a lit rim. In
  Chrome, Edge and other Chromium browsers (Android too) the rim bends
  whatever is behind it like the edge of a lens, more strongly on a phone;
  Safari, iPhone browsers and Firefox show frosted glass. Off by default.
- **Opening a video grows its card's picture into the player**, and the rest
  of the page crossfades, when the video's details are ready by the click
  (otherwise, and under reduced motion, the page just opens: nothing waits).
- **Ambient light** (Settings → Playback, off by default): in theater mode
  the picture's own colors light the page around the player.
- **Spotlight**, a new Hover motion: a soft light follows the mouse around a
  card's edge.
- **Downloads show their progress from any page**: a ring around the
  Download link and tab, and a light moving along a download's bar while it
  is merging or its size is unknown, so it no longer looks stuck.
- **Numbers that change on screen roll to their new value**, like an
  odometer: live viewer counts (now under the player and on live cards),
  download progress and the Download, Import and queue counts, countdowns,
  CPU and GPU use, and the History stats when the period changes.
- **A picked theme spreads as a circle from where it was clicked.**
- **Ask replies fade in as they stream** instead of jumping in bursts.
- **Sideways rows fade at the edge with more to scroll to** (category chips,
  Continue watching), and the phone app's tab bar blurs the page more the
  lower it is, as on iOS.
- **Backups you can restore on a new Horde.** Settings → System → Backup
  downloads one file with the accounts, settings, playlists, subscriptions,
  watch history, notes, tags and the list of videos, with no videos, only the
  ones that can't be downloaded again, or all of them (each with its size
  shown first), and optionally protected by a passphrase. Restore it from the
  first screen of a new install, or in Settings on a running one: Horde checks
  it, restarts with its data, and everyone signs in with their old password.
- **Scheduled backups to a folder or network share**, daily or weekly, with
  how many to keep, the same video choices and passphrase, the last result and
  **Back up now**. With videos, only new or changed files are copied each time.
  They replace the nightly database copy and start with its settings
  (`HORDE_BACKUP_ENABLED`, `HORDE_BACKUP_HOUR`, `HORDE_BACKUP_KEEP`); old
  `horde-nightly-*.db` files are no longer deleted and can be removed by hand.
  A failure sends the new **Backup failed** notification.
- **"Not on disk" videos after a restore.** Videos whose file didn't come back
  stay in the library with everything attached to them, marked with a badge and
  listed by a library filter. The watch page says why there is nothing to play
  and offers **Download again**. A **Restore finished** dialog offers to queue
  them all, and Settings lists the ones that can't come back and why.
- **Compare models on your own library before you switch.** Under
  Settings → AI → Compare models, an administrator picks the models to try
  for each setting (the one in use and the recommended one are already
  there) and presses Start, which shows the estimated cost. The first time,
  a strong model writes a test set from 30 of their videos (about $0.20 to
  $0.60 once on OpenRouter). Each setting then gets a card saying which
  model to use: the cheapest within 5 points of the best score, with every
  model's score and cost and a **Use** button. **Advanced** shows the test
  set, the writer, the judge and every run, and each run's full report has
  every model's score per job, its cost and time, and every answer side by
  side. The Assistant's answers are graded by a stronger model, the judge, on
  what they say rather than their wording: a point for a good answer, half
  for a partly good one, none for a wrong one.
- **The quality of every AI feature is measured.** For contributors: a set of
  made-up videos, channels and questions with known answers
  (`backend/evals/`) is run through the real code for search, related videos,
  summaries, tags, chapters, the duplicate check, Recommended's searches,
  categories and Ask, including its answers about your own downloads,
  history, playlists and library. Every answer the Assistant model gives is
  graded by a judge model that is itself checked against answers a person
  marked. The test suite fails when a result moves, and
  `python -m evals compare` scores any embedding, chat or Assistant model on
  the same set before you switch to it.
- **Live chat under the video.** A new **Live chat position** setting, and
  a button in the chat's header, put the chat under the video instead of
  beside it, in standard view and in theater. Fit window keeps it beside
  the picture.

### Changed

- **A tidier Download page.** The explanations around the form are gone; **Send
  links via bookmark** sits beside **Video URL**.
- **Channels you might like** comes after the fourth row of Recommended, not the
  second.
- **The Offline page takes less room.** Storage is one short line beside the
  heading, a long list of downloads is one box that scrolls, and a note says to
  keep Horde open until they finish.
- **The installed app's tab bar leaves while you scroll down** and comes back as
  you scroll up, as the header does. Ask is not offered while offline.
- **The web app loads faster on a slow line.** Its files are sent compressed:
  1 MB instead of 3 MB for a first visit or an update.
- **A YouTube Short downloads when you ask for it.** The Download page no
  longer refuses one. Shorts still stay out of channel feeds, Recommended,
  auto-download and playlists, and so do the ones you downloaded.
- **One Download button on every watch page.** Streamed and library videos
  have the same button, which opens a panel: the library or this
  device, the quality with its size, and one button to start. It becomes
  a progress ring while the download runs. Over HTTPS the device keeps the
  video inside Horde to watch offline; over plain HTTP it saves a video file,
  and says so. It replaces **Change resolution** (choose **Library** and
  another quality), **Download for offline** and the streamed page's own
  download control.
- **A streamed video's page is laid out like a library video's**, with the
  same buttons and a **•••** menu (**Add to queue**, **Copy link**, **Open on
  YouTube**, **Save a clip…**).
- **The title has the full width of the watch page**; the buttons share the
  next row with the channel, date and other details.
- **Save file to device** is now **Save as a video file**, and is on the
  Offline page too.
- **Selected videos have one Save to this device button**, which does what
  **This device** does in the Download panel.
- **Liquid glass keeps its light to a streak along the top**, so tall panels
  no longer turn grey, and the Download panel lets more of the page through.
- **"More like this" is no longer mostly the video's own channel.** Under a
  video of a channel you rarely watch, nearly every related video was that
  channel's. The list now has three parts: the video's channel, by how much
  you watch it (4 or 5 of 24 videos when you hardly do, about 11 for the
  channel you watch most), the same topic on other channels, and your other
  interests, which get more places than before (about 10 of 24; your
  recommendation algorithm sets how many), take turns, however many channels
  cover one of them, and change from video to video. To tell a video's topic
  from the links and thanks its channel puts under every upload, Horde also
  embeds the title of a video that isn't downloaded the first time you open
  it (one small AI request, for accounts that may use AI). The lists also
  load much faster on a server with many listed channels. See
  [ADR 0060](docs/adr/0060-related-lists-are-not-one-channel-deep.md).
- **"More like this" goes on for as long as you scroll.** Under a video that
  isn't downloaded it stopped at 24, and under a downloaded one it only had
  other downloads. It now keeps loading, and after 24 downloads it goes on
  with videos that aren't downloaded. Each video also shows when it was posted
  and its views; its length moved onto its picture.
  `GET /api/preview/related` returns `next_cursor` and takes `cursor`.
- **A category on Recommended is about what it is called.** A category lists
  videos about its name, from any channel. Before, it listed whatever was like
  the videos it was made from: with a creator who does many things, a category
  named for one of them was full of all the others, and nobody else's videos on
  the subject came up. Watches that are not about a category's name no longer
  count toward it, and a category you know from one or two channels shows more
  channels that are new to you. See
  [ADR 0061](docs/adr/0061-a-category-is-about-what-it-is-called.md).
- **A category on Recommended needs a name from the chat model.** Tags and
  title words no longer name one: they cannot tell how broad a subject is
  ("Champs Scrims" where the subject is Apex Legends), and they named only the
  interests whose titles happened to share a word. So there are no categories
  without a chat model (embeddings alone still rank **For you**). The model
  names them in the background, every six hours for whoever uses Recommended,
  also with looking on YouTube off and for accounts without **Use AI** (one
  small request), and a visit never waits for it. While it cannot be reached
  the categories stay as they are. See
  [ADR 0059](docs/adr/0059-interests-are-groups-that-share-a-subject.md).
- **Live chat flows one message at a time.** Messages show as the picture
  reaches the moment they were sent instead of arriving in two-second
  clumps, and the list glides up to each new one instead of jumping.
  Showing, hiding and moving the chat with the mouse or a tap animate too:
  beside the picture the chat slides in and out while the video makes room
  for it at once (it never resizes over time while playing). From the
  keyboard the chat changes at once.
- **Settings shows the release you run** (`v1.5.1`) instead of a commit
  number; hover it for the commit. A build from source without a release
  tag still shows its commit. The footer names it too, linked to its
  release notes.
- **The update button's setup steps say plainly that their commands are
  examples:** `/path/to/horde` stands for your own Horde folder.
- **On OpenRouter, Ask answers with `z-ai/glm-5.3-flash` by default.** While
  the background model is a preset (Budget, Best or the former Budget) and no
  Assistant model is set, Ask now uses it: it was among the best cheap models
  at Ask in the new evals, scoring 94% as graded by a stronger model and wrong
  on one answer in a hundred, for about what Budget costs. A background model
  you picked yourself still answers Ask too.
- **The library's AI categories are invented by the Assistant model.** It is
  one request per refresh over a sample of the whole library, and it must
  keep to a format: name 8 to 15 categories and point to the sample videos in
  each. The Budget background model ignored that and left half the library in
  no category; the models that do well at Ask file over four videos in five.
- **Videos that aren't downloaded start sooner.** Opening one no longer waits
  behind the lookups Horde makes in the background, reads less from YouTube
  first, and builds the stream from a few small requests instead of several
  megabytes of them. A video looked up in the last 20 minutes (a card that
  showed its quality, one you pointed at, one you opened before) starts
  without asking YouTube again. Its comments, related videos and download
  sizes load once it is playing. See
  [ADR 0050](docs/adr/0050-streams-start-from-a-light-lookup.md).
- **They start about a second sooner again, and usually at a better quality.**
  The player rarely drops its first piece of video now to fetch it again at
  another quality, Horde no longer asks YouTube's servers for what YouTube had
  already said, and it fetches the first seconds while the page is still
  opening. On a line of about 5 Mbit/s or less, a video you pointed at first
  starts a little later than before, and sharper. See
  [ADR 0062](docs/adr/0062-streams-start-from-what-youtube-already-said.md).
- **Posted dates read as relative time** (`3h ago`, `2d ago`, `2y ago`) on
  library and channel cards and under the player, as on YouTube; hover one
  for the date. A video that isn't downloaded now shows when it was posted
  too.
- **A live card says it is live once**, with the red LIVE badge on its
  thumbnail. The red outline and the other two labels are gone, and how many
  are watching stands beside the channel name.
- **The play mark on a hovered thumbnail lights up under the mouse**, like
  **+ Queue**.

### Fixed

- **Adding a note to several videos keeps the notes they have.** The new one
  goes below; it used to replace them, with no warning.
- **Horde stops asking about a channel's videos when YouTube refuses.** It went
  on through up to 200 of them, which kept the server's address flagged. It now
  waits 30 minutes, longer while the refusals go on.
- **A smaller audio download is smaller.** "Audio 64k" saved the full track, and
  the sizes shown were wrong. A choice is offered only when it gives another
  file, so sites that send sound and picture together, such as Dailymotion, have
  no audio choice.
- **An open channel stays open** after a reload and when you go back to it,
  however you opened it. A channel opened from a streamed video lists its videos
  and offers **Subscribe**, instead of saying that no YouTube address is known.
- **A pasted link no longer takes the last video's title** when it cannot be
  read, and links on lines of their own are all kept.
- **The player keeps its size while a stream loads.** It shrank to a strip and
  the page jumped; in theater mode the top bar squeezed itself too.
- **The Settings search finds what is there.** Many words, "backup" among them,
  opened an empty page. A search without a match now says so.
- **A cancelled download has Retry**, and removing a failed one no longer says
  that its video stays in the library.
- **Watching a stream without the right to download** no longer shows an error.
- **The Custom theme's accent text** is no longer black on a dark background.
- **A double click on Create makes one playlist**, not two.
- **A download "to this device" is saved only on the device that asked for it.**
  Every open Horde page used to save a copy when one finished, other people's
  phones included. It also gets its thumbnail now.
- **A video saved only to a device shows only what there is.** Its page had an
  empty comments box.
- **Turning a phone on its side and back no longer loses the header** on a page
  too short to scroll, such as a downloaded video's.
- **Captions in the iPhone's own fullscreen player** are centred and larger, on
  one background. Automatic captions show the line being spoken, word by word,
  instead of the last two lines, half of them grey.
- **A vertical video's mini player stays on the screen.** It could be taller than
  the window, with its Close button out of reach. In theater mode such a video no
  longer squeezes the top bar into itself.
- **The comments' scroll bar** sits at the edge of their box.
- **Dailymotion links download again.** The site turns away anything but a
  browser, and Horde now ships what yt-dlp needs to pass for one.
- **A refusal by another site is no longer blamed on YouTube**, nor on the PO
  token helper.
- **A video keeps the title you clicked.** YouTube translates titles in its
  lists, but Horde showed the original once the video was open. It is now the
  same one everywhere. Videos in your library with a translated title take it
  at their next metadata sync, unless you renamed them.
- **Downloads no longer fail at random with "Download produced no file".**
  YouTube now gives about one lookup in four addresses that stop a few
  megabytes in (HTTP 403). Horde looks the video up again, up to three times,
  and goes on from where it stopped, clips included. When a download does fail,
  its card says why.
- **A stream no longer stands still for half a minute when YouTube refuses it.**
  Horde looks such a video up again, but now and then the new addresses were
  refused as well, and it went on using them for ten seconds each time. It now
  replaces them at once, and asks in a way YouTube does not refuse.
- **A dropped connection no longer ends a download.** It is picked up again
  where it stopped, up to ten times.
- **Downloaded videos with English subtitles play on iOS 27.** iOS 27 refuses
  a video, AV1 or H.264, when its subtitles are attached before it has loaded,
  so the player said the device could not play it. They are now attached
  after (#264).
- **Resume no longer fails while waiting downloads are being cancelled.** It
  could stop with an error and leave the rest paused.
- **A tap on a phone hides the player's controls again.** They came back at
  once: browsers send a mouse move after a tap, and the player took it for one.
- **A card keeps its hover effect under the ⋯ menu.** Moving the mouse onto
  ⋯ (Recommended, History) or ✕ (Continue watching) dropped the zoom, the
  highlight and a playing preview. History's ⋯ moved to the left corner, where
  it no longer covers **+ Queue**.
- **Downloading a whole channel queues each video on its own.** A channel link
  became one endless download that stopped at the first video it could not get.
  It is now listed and imported like a playlist, from any of its link forms, so
  a failed or cancelled video leaves the rest alone (#277). Channels with
  thousands of videos no longer run into a time limit, and queued videos have
  their titles from the start. Their qualities are looked up a few at a time,
  so that YouTube does not take the server for a robot.
- **Clips of a minute or less from X and other sites download again.** Horde
  took them for YouTube Shorts and dropped them, with "Don't watch shorts",
  "Cancelled" or a database error depending on timing.
- **Long videos saved for offline play on an iPhone.** A saved video of a few
  hundred megabytes or more loaded forever in Safari and the installed app,
  because the whole file was read into memory before any of it played. It is
  now read a piece at a time. Videos already saved work without downloading
  them again.
- **A video Safari will not start by itself shows Play.** When one took a few
  seconds to load, the player stayed on a spinner over the first frame, with
  no way to start it.
- **Opening a video no longer loads it twice**, or goes on loading the
  preview from its card, which held up the start on phones.
- **A video that fails to play keeps your place in it.** Opening one while
  another was playing could set its position back to the beginning and list it
  in History as watched.
- **A download on the Offline page fits a phone's screen.** One with a long
  title was wider than the screen. Its bar now runs under the picture with
  Pause and Remove beside the title, and has the moving light of other
  downloads. Saved videos show their size next to Remove, and a sharp
  picture.
- **A channel no longer shows twice in Subscriptions.** YouTube gives a
  channel two addresses (its `@handle` and its id), and a subscription made
  by one was not recognised by the other: the list showed both, unsubscribing
  left one behind, and Channel settings said you were not subscribed. They
  now count as one channel when nothing else you follow has that name; two
  different channels with the same name stay apart when Horde can tell.
- **Back from a video of a subscribed channel you have no downloads from
  opens that channel** again, not "Channel feed unavailable".
- **Videos found through YouTube's "up next" lists have their channel
  again.** YouTube changed those lists in December 2026. Recommended then
  showed such videos without a channel name, and hiding or blocking their
  channel did nothing about them. The ones already found stay that way on
  Recommended until they are found again or forgotten, after three weeks at
  most; related lists leave them out.
- **Parental controls: a member's related videos under a stream no longer
  include a download of another channel with the same name** as one they may
  watch. Such a video's own page was already closed to them.
- **`update.sh` prints the whole health summary again.** Since accounts, the
  summary after an update showed `?` for the version, yt-dlp and library
  count. With `HORDE_MONITORING_TOKEN` set (in the shell or `.env`; Settings →
  System → Monitoring makes one) it shows them all; without it, the summary
  says so.
- **Recommended's categories say what is in them.** A category could be a
  group of leftover watches with nothing in common, named by the chat model
  for the kind of video ("YouTube Shorts" over long videos about anything); a
  category could carry a name given to other videos; and a category listed
  whatever was nearest, about its subject or not ("Champs Scrims" over esports
  of every kind). Now an interest is at least three watches on one subject and
  the rest of what you watched is in none; the chat model may say a group has
  no topic, and it is then no category; groups it names alike are one; a name
  is replaced when the model, shown it, gives another; and a category's close
  matches are videos about its subject, measured without what all videos'
  vectors share, so the rules hold on any embed model. Stored categories are
  made again on the upgrade. A new install has none until Horde holds 20
  embedded videos to compare with.
- **Recommended no longer searches YouTube for leftovers.** Searches come from
  interests only, not from a group of unrelated watches ("interesting short
  facts explained").
- **Live chat follows you back however you rewind.** Going back a few
  seconds at a time (the seek bar's left arrow, pressed or held) now shows
  the chat of the moment you went back to, as one long jump back does,
  instead of keeping later messages on screen and going quiet until the
  picture caught up.
- **Live chat hidden in fullscreen on a touch screen comes back** with the
  arrow on the picture, as in theater and fit window. Hiding or moving the
  chat with the keyboard leaves the focus on a button you can see, never on
  one under a fit window or fullscreen.
- **Related videos beside the player line up.** Every row is the same
  height, and thumbnails keep their shape instead of stretching and
  losing their sides when a row had more lines of text.
- **An open menu stays with its button.** With ⋯ or **+ Playlist** opened
  while a video's page was still loading, the menu could end up below the
  window's edge once the player took its full size. Menus now follow their
  button, and open the other way when they no longer fit.

## [1.5.2] - 2026-12-09

### Added

- **A monitoring token for dashboards and Prometheus.** An administrator makes
  it in Settings → System → Monitoring; Homepage, Grafana or Prometheus send it
  as `Authorization: Bearer hrd_mon_...` to read the new
  `GET /api/stats/summary` (library size, queue, live, watch time, AI and
  system numbers, no titles or names), the full `/api/health` snapshot and
  `/api/metrics`, and nothing else. It is shown once, stored as a hash, and can
  be rotated or revoked. See [Monitoring](docs/ops/monitoring.md#token).
- **More Prometheus metrics**: library channels, running time and bytes, videos
  added, videos waiting in Review, held queue, downloads finished in the last
  day and a `horde_downloads_finished_total` counter for failure-rate alerts,
  followed and live channels, watch time, Ask's indexed videos, whether YouTube
  is blocking Horde (paused, last failure, cookies, PO-token provider), process
  memory, the network-filesystem warning, version, update available, uptime and
  readiness. The stats summary carries the same YouTube, Review, memory and
  storage numbers.
- **A Server log page for the administrator.** Settings → System → Server log
  shows what Horde logged, newest first: its own debug detail whatever
  `HORDE_LOG_LEVEL` says, and one line per request with how long it took.
  Filter it by level, text, request or job, follow new lines as they come, or
  download the whole log as text for a bug report. The log is kept in
  `DATA_DIR/logs` (about the last 50 MB) and survives restarts, so diagnosing
  no longer needs `docker logs` on the host. Password reset codes stay on the
  console only. See [Logging](docs/ops/logging.md#the-server-log-in-the-app).

### Changed

- **`/api/metrics` also accepts the monitoring token**, besides an
  administrator's session.
- **A live stream starts before its 1440p and 2160p qualities are found.** It
  opens at up to 1080p at once, about a second and a half sooner, and the
  taller qualities join the quality menu when YouTube has listed them. On Auto
  the stream then moves up by itself where the device plays them well; a
  quality setting above 1080p is honoured the same way.
- **Resting the pointer on a live stream gets it ready.** The warm-up that
  prepares a video before the click now opens a live broadcast too: its first
  playlists and the check of how far back it rewinds are done by the time it is
  opened.
- **Live streams start over a second sooner.** The lookup of a broadcast's
  1440p and 2160p formats no longer waits out the 1.25 s pause Horde keeps
  between YouTube lookups; it follows the stream's own lookup directly. A cold
  start measured on real broadcasts went from 5.5 to 7 seconds down to about 4.
- yt-dlp 2026.12.6 and yt-dlp-ejs 0.9.0.

### Fixed

- **Ask knows what day it is when it reads your data.** "What did I watch
  yesterday?" and "what did I download last week?" were answered from dated
  lists without today's date, and models said they could not tell which day
  was yesterday.

- **A live stream set to 1440p or 4K plays.** With a default quality above
  1080p (or on Auto with a fast connection, where the device decodes VP9 in
  hardware) a broadcast that has those qualities buffered video and never
  started. Every live stream now starts on H.264 and switches up once it
  plays.
- **A live stream no longer waits a minute or more to start when YouTube is
  slow to answer.** The lookup of a broadcast's 1440p and 2160p formats waited
  20 seconds for a stalled request and tried it four times, holding the stream
  for up to 80 seconds before playing it at 1080p anyway. It now gives up
  after 5 seconds.
- **A JavaScript runtime that hangs no longer blocks every YouTube lookup.**
  yt-dlp waits for Deno without a time limit; Horde now stops a runtime
  process that has run for over 20 seconds.
- **Opening a video or stream gives up sooner on a YouTube request that does
  not answer.** The lookup behind the watch page waited 20 seconds and tried
  four times, up to 80 seconds before the error; it now waits 8 seconds and
  tries twice. A live stream's first playlist waits 3 seconds, not 10, for the
  check of how far back it can rewind.
- **Live streams start about half a second sooner.** Before playing, the
  player downloaded a whole video segment from the middle of the rewind window
  (about 0.9 MB at 1080p) to look for embedded captions, which live playback
  never shows. The playlist now says there are none.
- **A live stream no longer stalls for a long time when YouTube's stream
  addresses expire or are refused.** Horde fetches new ones once for every
  viewer and keeps serving the last playlist meanwhile, instead of
  making each waiting request fetch them again in turn.
- **A live stream you tuned into no longer turns up in Continue watching.**
  A broadcast goes on as a recording once it ends, and a page or mini player
  left on the broadcast played that recording from the start by itself when
  it read the stream's details again (the mini player expanded, the
  connection back, the page reloaded, a sleeping tab woken), which put a
  stream you had only seen live in the row as a video left part-way. Horde
  now keeps track of a playback that began live: what the recording plays
  on from it is still saved, but stays out of the row. A finished stream you
  open yourself, to catch up on a broadcast you missed or saw part of, joins
  the row like any other video.

## [1.5.1] - 2026-11-30

### Added

- **Every broadcast a channel is live with.** A channel live on several
  stages at once (a tournament) leads its Videos and Live tabs with all of
  them, each with its own viewer count, not just the one its `/live` page
  plays.
- **The sign-in page wears the last account's look.** It shows the theme,
  panels and background of the last account signed in on that browser.
  Preferences themselves are still never shared between accounts.
- **A countdown on a rate-limited extract.** Settings → System → Status
  shows when Horde tries YouTube again ("Retrying in 41:52"), links the
  video, and names it and its channel.

### Changed

- **Theater view lays out around the comments.** The comments take the
  description's width, and "More like this" fills the column beside them
  under the chapters, then runs across the full width under them. The
  comments box scrolls like the description and chapters.
- **A hidden live chat comes back from a small button**, at the top of the
  sidebar or at the end of the Description row, instead of a bar across
  the page.
- **Recommended categories are named for their topic** (the sport, game or
  field), not one person in it, and a chip whose name no longer fits its
  videos is renamed. No two chips share a name: when two interests would
  both be "UFC", the second takes its next best name.
- **A faster Windows install.** The desktop app ships about 3,400 fewer
  files (test suites and type stubs inside Python packages, source maps and
  type declarations of the YouTube helper); install time follows the file
  count.
- Settings → Appearance no longer has the row of section links at the top.

### Fixed

- Live stream titles no longer end with the date and time yt-dlp stamps
  on them.
- The page's scroll bar no longer flashes each time a live chat message
  arrives.
- "More like this" keeps loading more after the page switches between the
  normal view and theater, and the comments keep their place.
- An open "Edit details" form, playlist menu or actions menu stays open
  when theater view or the queue comes or goes.
- Recording a live stream in full no longer fails at the end with
  "Download produced no file".
- A channel's Live tab no longer shows up empty when YouTube rate-limits
  the read: Horde pauses and retries, and Status shows it.
- Ask indexes much faster: a video whose captions YouTube keeps refusing
  no longer pauses caption fetching for every other video for hours, and
  English captions that exist only as translations of dubbed audio are
  skipped instead of retried.

## [1.5.0] - 2026-11-28

### Added

- **1440p and 4K for videos that have no AV1.** Every video above 1080p has a
  VP9 version, and about a third of them have no AV1 at all (long videos, small
  channels, new uploads), so they stopped at 1080p. A stream's quality menu now
  lists VP9's qualities too, and Auto plays them on devices with hardware VP9
  decoding (Intel since 2016, NVIDIA since the GTX 950, AMD since Raven Ridge,
  Apple M1 and later). When the browser drops frames in AV1 or VP9, Horde
  switches that video to the next codec down. Qualities your browser cannot
  decode at all are no longer listed.
- **A desktop app for Windows, macOS and Linux (beta).** Download one file, open it,
  and Horde runs on your own computer with no Docker: a window of its own, an
  icon in the tray, and downloads that carry on after you close the window.
  It is the same server and web pages, with its own Python, ffmpeg and deno
  inside. It listens on this computer only until you turn on **Share on my
  home network**, and it can start when you sign in. Windows and Linux update
  themselves (when you quit, or when Horde is idle) and **Update now** works;
  a Mac only says a new version exists. The apps are not signed yet, so each
  system shows a warning the first time ([the steps are on the install
  page](docs/getting-started/install-desktop.md)). It is a beta: new, and far
  less used than the Docker install, which stays the choice for a server.
  The helper that keeps YouTube downloads from hitting bot checks comes with
  it. Not there yet: pausing background work, waiting on battery, Intel Macs
  and Windows on ARM.

- **Only trust your reverse proxy.** The new `HORDE_TRUSTED_PROXIES` setting
  lists your proxy's addresses (IPs or CIDR ranges). When it is set, Horde
  believes the forwarded headers, and the user header of `HORDE_AUTH_DISABLED`,
  only from those addresses. Without it nothing changes, but anyone who can
  reach Horde's port directly can send those headers, so set it whenever you
  use `HORDE_TRUST_PROXY`.
- **Project files for contributors.** A code of conduct, a pull request
  template, `THIRD-PARTY-NOTICES.md` (also in the image), and `CONTRIBUTING.md`
  now says how to propose a change and how contributions are licensed.

### Changed

- **Horde is open source.** From this release Horde is licensed under the GNU
  Affero General Public License v3.0 instead of the PolyForm Noncommercial
  License. You may use, change and share it for any purpose, including
  commercially; a modified version that you distribute or let others use over
  a network must be shared under the same licence. Releases before this one
  keep the licence they shipped with.
- **Setup ends on Home.** After the wizard an empty library opens on Home,
  where **Get started** lists what to do first, instead of on the Download
  page.
- **The desktop app's window is plainer.** The title bar takes the color of
  the page and follows your theme, and on Windows and Linux the menu bar is
  hidden until you press Alt. The desktop setup wizard leaves out the playback
  compatibility step when the app's window can play AV1.
- **Live chat sits beside the video in theater and fit window.** Theater put
  the chat under the video and fit window hid it. Both now show it to the
  right of the picture, as tall as the player, on a window at least 1024
  pixels wide. The arrow at the top of the chat hides it, and a small arrow at
  the top right of the video brings it back. Switching between theater and fit
  window keeps the chat where you were reading.
- **A release now builds the desktop apps too.** Pushing a tag builds and starts
  the installers on Windows, macOS and Linux first, then the image, and
  publishes the release only when every file is on it, with checksums and build
  attestations. A failed installer stops the release before anything is pushed.
  `backend/requirements.lock` now resolves for Windows and macOS as well as
  Linux, and the backend tests run on all three.

- **Categories on Recommended are your own, and go deep.** The chips above
  Recommended were the same site-wide AI categories for everyone, and a
  category only filtered the picks of **For you**: it filled with the videos
  of whichever listed channel sat nearest (a hardware channel under
  programming) and ended after a few rows. Now the chips are your interests,
  made from what you watched lately, downloaded or streamed. A category lists
  everything Horde knows that fits it, closest first: your library, listed
  channels and channels you watch lead, channels new to you are mixed in by
  your algorithm (more the further you scroll), no channel takes more than one
  card in four, and a video shows under the category it fits best. Where you
  watch recent uploads, old videos move down; where you watch old ones they
  stay. Past the close matches the list carries on under **Further afield**,
  and near the end Horde looks on YouTube for more in the background: opening
  a category never waits on YouTube. Each category also suggests channels.
  `GET /api/discover/feed` now returns `categories` as `{id, name}` and takes
  the category's id.
- **Algorithm and Refresh sit in the category row** on Recommended, at the
  right end after a thin rule, instead of beside the Library / Recommended
  tabs.
- **Recommended opens without the wait.** The feed was ranked when you opened
  it, which took a second or more on a large library every time the server
  had restarted, a new day had begun, a quarter of an hour had passed or you
  had watched something. Horde now keeps the feed ranked in the background
  for the people who opened Recommended in the last three days (the eight
  most recent), so opening it only reads the result. In the first minute
  after you watch something the feed is still ranked as you open it (the
  background waits until playback has stopped), and **Refresh** ranks a new
  order when you ask for it.
- **Related videos are no longer all one topic.** Under a video on something
  you have a lot of (a Counter-Strike stream, a GTA RP series), every related
  video used to be the same topic. Now some of them are picks from your
  Recommended feed about something else, never from the same channel. How many
  depends on how crowded the topic is (none when it has only a few videos) and
  on your recommendation algorithm (Explorer more, Familiar less). Interests
  close to the video come first and each of your interests takes a turn. The
  first three places stay on topic, so autoplay normally does too.

- **Horde stops instead of taking over the wrong folder.** If `DATA_PATH`
  points at a folder that already holds other files and is not a Horde data
  folder, the container stops with a message naming it instead of changing the
  owner of everything inside. Point it at an empty folder, or set
  `HORDE_DATA_ADOPT=1` once if that folder is the one you mean.
- **An update tells you when it keeps your old paths.** `update.sh` still keeps
  `DOWNLOADS_PATH`, `DATA_PATH`, `PUID` and `PGID` on what the running container
  uses, but it now says so, and leaves your edit in `.env` as a comment.
  `HORDE_FORCE_VOLUME_CHANGE=1` now applies paths edited in `.env`.
- **The folder scan is lighter on large libraries.** A scan pass asks the
  database once instead of once or twice per file, and a file that could not be
  read as video is not probed again for six hours unless it changes or you
  press **Scan for new files**.
- **A long library scrolls with less work.** Cards that are off screen skip
  layout and painting.
- **"Video list" everywhere.** The last labels that still said "catalog" now
  say video list (**Metadata and video lists**, **Refresh video lists**,
  **Video list queue**), and the old name "Recommended+" is gone from the
  interface.
- **yt-dlp updates merge themselves.** The daily yt-dlp bump now runs the
  full checks on its own pull request and is merged once they pass, as long
  as it changes nothing but the yt-dlp pin and the lock file. A YouTube fix
  reaches `main` without waiting for a person; it still ships with the next
  release.
- **A release needs the Security checks too.** The release workflow now also
  waits for the Security workflow on the tagged commit.
- **Docs.** The design notes for coding agents are no longer published on the
  docs site or read by Ask, the Security model page moved to
  `design/security-model/`, and the home page says what Horde downloads from.

### Fixed

- **Missing thumbnails on Recommended.** A card for a video that is not
  downloaded showed an empty placeholder, or YouTube's grey "no thumbnail"
  picture, when the stored thumbnail address was a size that video does not
  have or had gone stale. The card now falls back to YouTube's standard
  thumbnail, which every video has.

- **Streams no longer get stuck at 480p.** When the browser keeps dropping
  frames (a game still rendering on the other monitor, say), Horde lowers
  that video's quality as before, but the next video starts at full quality
  again. Before, the cut lasted a day for every stream in that browser, a
  refresh did not clear it, and the quality menu could not go above it.
- **High-quality streams start smoothly on more devices.** On Auto, a video
  that isn't downloaded plays AV1 where the browser decodes it in hardware,
  otherwise VP9 where it decodes that in hardware, otherwise H.264 up to
  1080p, instead of stuttering through software AV1 first. Live broadcasts go
  above 1080p only with hardware VP9 decoding. 1440p and 4K stay in the
  quality menu: picking one loads that video in the codec that has it. Chrome
  on Linux has no hardware video decoding by default, so Auto stays at 1080p
  there.
- **Opening a stream is no longer held up by cards you point past.** A video
  starts loading ahead of the click only once the mouse rests on its card
  for a moment, so cards the mouse crosses on the way are left alone, and
  those early lookups now wait behind the video you click.

- **Settings in `.env` that did nothing in Docker.** `MAX_DOWNLOAD_CONCURRENCY`,
  `MAX_FFMPEG_CONCURRENCY`, `SPRITE_CONCURRENCY` and `YTDLP_UPDATE_TIMEOUT_SEC`
  were documented but never reached the container.
- **Cookies in Docker.** `YTDLP_COOKIE_FILE` is a path inside the container, so
  a path on the host was silently ignored. The docs and `.env.example` now give
  the working setup (save the file in your data folder and use
  `/app/data/cookies.txt`), and Horde warns at start when the file is missing.
- **"Your library is empty" after a failed load.** When the library could not be
  loaded, Home showed the getting-started page. It now says the library could
  not be loaded and offers **Retry**.

### Security

- **A stream preview can no longer be served as a web page.** Media proxied for
  a video that is not downloaded is now always sent as audio, video or plain
  binary data, with a sandboxing policy, whatever the remote site claims it is.
  Only plain media files are proxied, never playlists or manifests.
- **`HORDE_E2E` cannot erase a real library.** The test-only switch empties the
  media and data folders; Horde now refuses it unless both folders carry the
  marker the test launcher writes.

## [1.4.2] - 2026-11-24

### Added

- **Streams start sooner.** Rest the mouse on a video that isn't
  downloaded (a feed card, a related video, a playlist entry), or tab to it,
  and Horde starts loading it, so it plays sooner when you click. It loads
  one video at a time and never on phones or tablets, where touching a card
  also starts a scroll.
- **Recent searches.** Click into the empty search box and your recent
  searches open under it (four at a time, scrolling for more): pick one to
  search again, or remove it with ×. They are saved with your account, so
  they follow you to other devices and stay private to you.
- **Choose the top bar's pages.** Settings → Appearance → **Top bar** picks
  which pages the bar at the top links to on a wider screen and puts them
  in order, like **Tab bar** does for the installed app on a phone. The
  choice is saved with your account, so it follows you to other devices.
  Settings always stays, and the ☰ menu on a phone still lists every page.
- **Runs as a non-root user.** The container now also starts when it is
  started as a non-root user (`user:` in Compose, `docker run --user`),
  as TrueNAS Apps does: Horde then runs as that user and `PUID`/`PGID`
  do not apply. The default root start with `PUID`/`PGID` is unchanged.
- **Live chat on live streams.** A broadcast that is live now shows its
  live chat beside the video, where a past stream's chat replay shows. It
  follows the moment you are watching: scrub back and it shows the chat
  from then, deleted messages drop out, and a note says when chat from that
  far back is not held. Settings → Playback → **Show live chat** (formerly
  **Show live chat on past streams**) covers both.
- **Live streams at 1440p and 2160p.** When YouTube has a broadcast in
  higher quality than 1080p, the quality menu now offers it. This needs a
  JavaScript runtime for yt-dlp: the Docker image ships Deno and sets
  `YTDLP_JS_RUNTIME`; other installs set it themselves (see
  `.env.example`), or live streams stay at 1080p as before.

### Changed

- **Ask indexes every subscription, up to a limit.** Subscribing turns Ask
  on for a channel whatever its size, and channels you already subscribe to
  are added once after the update. Ask indexes each channel's newest videos
  up to **Videos indexed per channel** (Settings → Library → Ask, 500 by
  default) or the channel's own limit, set from the indexed count on its
  page ("500 of 2,310 indexed"). Lowering a limit deletes what lies beyond
  it. Channels that already had more indexed keep it.
- **Only Ask is called "indexed".** The channel catalog is now a "video
  list" throughout the interface (**Keep channel video lists**, **Max listed
  videos per channel**, **Full relist**), so its counts no longer read as
  what Ask can answer from. The library's AI search data is called
  embeddings: Settings → AI shows **Embedded** and **Embed missing**, and
  Jobs has **Embed missing videos** and **Re-embed everything** (they were
  "Indexed", "Index missing videos" and "Rebuild search indexes").
- **New OpenRouter presets.** A new setup, and the **Budget** preset, now
  use `deepseek/deepseek-v4.1-flash` for the background jobs instead of
  `google/gemini-2.5-flash-lite`: it names chapters more specifically and
  its list price is half. **Best** is now `openai/gpt-5.6-luna` instead of
  `google/gemini-2.5-flash`: on the same test videos it placed chapters
  about as well or better for about 60% of the cost. An install
  already set up keeps its saved model; pick a preset in Settings → AI to
  move to it.
- **AI chapters mark real parts of the video.** A chapter now starts where
  the video moves on to something else, so chapters are as long as the parts
  they cover instead of evenly spaced, and each is named for what happens in
  it ("Kidnapping Greg", "Planning the art gallery heist"). A long video is
  read in sections, so the middle of a stream is no longer skimmed, and a
  video that is one continuous part gets no chapters at all. Press
  **Regenerate** on a video to replace chapters made before.

- **A streamed video's Summary starts collapsed.** While a stream has no
  summary the section is closed instead of showing a **Generate summary**
  button; opening it writes the summary.
- **Clicking a timestamp plays the video.** A timestamp in a comment, the
  description, the chapter list or an Ask answer now starts a paused video at
  that moment instead of leaving it paused.
- **The stream download button is a regular outlined button**, not an
  accent-filled one.
- **The comments box folds away.** Its heading has an arrow, on phones and
  desktops, and the choice is kept from video to video like the description's.
  Comments that are turned off, hidden by YouTube, or not there yet start
  folded instead of open on a "nothing here" line; opening it says why.
- **Recommended shows that new picks are loading.** After **Refresh** (or
  pulling down, picking a category or changing the algorithm) the cards dim
  as before, and now **Loading new picks…** sits over them and the ↻ on
  Refresh turns until the new set arrives.
- **No Comments section on a live broadcast.** YouTube keeps viewers' talk
  in the live chat while it is on air, so the section only ever said the
  comments were off. It is gone while the stream is live, and Horde no longer
  asks YouTube for its comments.
- **No Chat button under a video.** Ask already answers from the video on
  its watch page, so the Summary section's **Chat ↗** is gone; open **Ask**
  in the top bar instead.
- **Docs lead with Ask and no-code customization.** The home page, README
  and feature list introduce Ask earlier and say plainly that Horde can be
  restyled without coding: through Settings, and by asking Ask to write the
  custom CSS.
- **Rewind a live stream to its start.** The seek bar of a long broadcast
  reached back only about 30 minutes; it now reaches back to the start of
  the broadcast, up to 24 hours (`HORDE_LIVE_DVR_HOURS`).
- **One list per choice in Settings → Appearance.** The **New** section
  added in 1.4.1 is merged into the existing pickers: one alphabetical list
  of fourteen backgrounds, each showing only the sliders it uses (plus one
  of its own, such as rain angle or snowfall wind), and one list of
  thirteen loading animations. Options that were dropped (some backgrounds
  and loaders, the Stretch nav indicator, the Tilt and Zoom hover motions)
  switch to a kept one, in saved themes too. Rain no longer strobes, and
  links at the top of the tab jump to each section.

### Fixed

- **The page no longer shows through menus that open from the top bar.**
  With panel transparency on, the recent searches list and the account
  menu blurred only the bar behind them, so the text of the page underneath
  showed through them sharp. They now blur the page like every other menu.
- **A video that isn't downloaded no longer stops with errors when it was
  opened twice at once** (in two tabs, say). Each opening prepared the video
  separately, and the second threw away what the first was playing from.
  It is now prepared once and shared.
- **A card's preview on a phone stops when it leaves the middle of the
  screen.** It kept playing until another card's preview started, and it
  counted as centred while only its title was in the middle. A preview now
  plays only while the card's picture covers the middle of the screen.

- **A video no longer stops with "This device couldn't play the AV1
  video" part-way through.** A playback error in a downloaded video that
  was already playing (a phone does this after a call or time in the
  background) was taken to mean the device cannot decode the format. The
  player now loads the video again where it stopped, and offers the H.264
  copy only when it keeps failing at the same spot.
- **Summaries of streamed videos failing with "Could not load this video's
  captions".** YouTube rate-limits its caption endpoint, and Horde asked it
  twice for every stream (once for the player's captions, once for AI). The
  track is now fetched once and shared, a rate limit makes background caption
  work (library retries, Ask indexing) hold off for two minutes, and the
  Summary section and **Generate chapters** keep waiting and try again for up
  to a minute before showing an error.
- **A streamed video stopping with "Shaka error 1001" (or 1003), then
  "Compatibility-mode preview failed".** When a stream's media requests
  failed part-way through, the player showed the error and then switched to
  the progressive fallback, which YouTube no longer offers, so the video was
  dead until the page was refreshed. The player now does what the refresh
  did: it loads the stream again at the same position (twice if needed, with
  the buffering indicator showing), and only then reports "The stream stopped
  loading". **Try again** after a failed fallback goes back to the adaptive
  stream.
- **Other YouTube requests answering 429 while a stream recovered.** When
  YouTube rejected a stream's media addresses, every waiting media request
  held one of the server's YouTube slots (for up to two minutes), so the
  player's other requests got "Too many link checks in progress". Only the
  request that fetches the fresh addresses takes a slot now, the others wait
  20 seconds at most, and each rejection is logged with the YouTube client,
  the address's age and how the refresh went
  ([Troubleshooting](docs/ops/troubleshooting.md)).
- **A streamed video that would not resume after AirPods reconnected.** When
  the audio route change paused the video and Play then only showed it
  buffering, Horde waited 20 seconds before reloading the stream; a resume
  that brings no media is now reloaded after 6.
- **AI chapters titled with random caption words.** When the model's reply
  could not be read (on long videos it usually was cut off), Horde quietly
  made evenly spaced markers named after three frequent caption words
  ("Know Man It's"). It now reports the failure and stores nothing.
- **Summaries that were the model's own notes.** With a thinking model as
  the Background model (DeepSeek, for one), a summary could come out as
  "We need answer JSON only. Need summary 75-120 words…" or stop
  mid-sentence: the thinking used up the length limit, and what was left
  was stored. Summaries, chapters, tags, categories and duplicate checks now
  run with thinking off, and a reply cut off while the model was still
  thinking is never taken as the answer. Categories on such a model take
  seconds instead of minutes.
- **Models that always think** (Gemini 2.5 Pro, GPT-5, DeepSeek R1) refused
  requests that ask for no thinking, so Ask failed with one of them as its
  model. They are now asked for minimal thinking instead.
- **AI chapters starting at the wrong moment.** The model was shown clock
  times and asked for seconds, and often answered "119" for 1:19, which put
  the chapter 40 seconds late (and minutes late further into a video). Start
  times are now read as the clock times they are.
- **Made-for-kids videos failing with "This video is not available".**
  YouTube plays them only to clients that run its player JavaScript, so
  Horde now retries such a video that way for watching, previews and
  downloads. It needs `YTDLP_JS_RUNTIME` (set in the Docker image). A
  stream of one can take up to a minute to start while YouTube holds its
  media back for the length of its ads.
- **A clip downloaded as the whole video** when it was retried with cookies
  after an age or members-only gate, which also lost the chosen audio
  track. The retry now keeps both.
- **Live stream sound drifting ahead of the picture**, by about a second
  every 10 minutes until a seek or a reload, and sound and picture staying
  apart after the broadcaster's encoder reconnected. Both now stay in sync.
- **A stream dropping quality while another window had focus.** With a
  game fullscreen on another monitor the browser drops frames, and Horde
  took that as the device not keeping up and lowered the quality for a day.
  Dropped frames no longer count while Horde's window is not focused.
- **Picking a higher quality after Horde had lowered it** played the lowered
  quality again. The pick now plays what you chose.

## [1.4.1] - 2026-11-20

### Added

- **New looks to try.** Settings → Appearance has a **New** section of
  reworked and new options, kept apart from the existing ones: eleven
  backgrounds (three of them GPU shaders: northern lights, silk and a
  banding-free mesh gradient; and reworks of Galaxy, Constellation,
  Fireflies, Snow and Film grain, plus contours, a projector beam and a
  halftone screen), nine loading animations that keep their pace while a
  page is busy, three nav indicators (Stretch, Dot, Focus) and two hover
  motions (Tilt, Zoom). A reworked background can be compared with the
  effect it replaces in one click.

### Changed

- **Ask leaves sponsor reads out of answers.** A host's ad read ("this
  episode is brought to you by…") is no longer cited as advice: Ask asks
  SponsorBlock for each indexed video's ad segments, in the background, and
  skips passages inside them (videos indexed earlier are caught up
  gradually). Answers are no slower. Only each video's public YouTube id is
  sent; `HORDE_ASK_SPONSORBLOCK=0` turns it off.
- **Ask answers questions that name no channel from the channels that
  cover them.** "How much protein should I eat?" asked from the home page
  goes to the fitness channel you indexed instead of Horde; general
  questions and anything about Horde still go to Horde. Reference quotes
  now keep the number a point is about.
- **Channels added together index side by side.** Ask fetches each
  channel's newest video in turn, so every new channel answers within
  minutes instead of waiting for the ones added before it to finish.
- **"Chat model" is now "Background model", and the Assistant model comes
  first.** The old name read as the model you talk to in Ask; it runs the
  jobs for every video (summaries, chapters, tags, categories, duplicates).
  Settings → AI → Models lists the Assistant model (Ask), then the
  Background model with its Budget / Best presets, then the embedding
  model. The saved setting is unchanged.
- **Recommended's color coding is a setting, off by default.** The accent
  outlines that mark a card as downloaded or from your channels, and their
  key beside the tabs, now show only with Settings → Library →
  **Color-code Recommended** on.
- **Icons in Ask's title bar.** History and New chat are icon buttons
  (a clock in a turning arrow, then a plus in a square), grouped left of a
  hairline from the minimize, dock and close controls.
- **References under an Ask answer are folded.** The numbers in the answer
  already open each moment, so the full list is one "N references" line
  with an arrow to expand it. "Ask … instead" puts a video's title in
  quotes.
- **Channel sidebar with pictures.** Each channel in the Home sidebar shows
  its profile picture, and channels you subscribe to but have no downloads
  from are listed after the others, so they are one click away.
- **The Ask panel glides when minimized and restored**, as it already did
  when docked.
- **Turning Ask on for a channel subscribes you to it.** A channel you
  only asked questions of was nowhere in Horde outside Settings; now it is
  on your Subscriptions page. A channel you unsubscribed from stays so.
- **Ask uses a stronger model by default on OpenRouter.** With the Budget
  chat model, Ask now answers with `deepseek/deepseek-v4.1-flash` (about a
  quarter of a cent per channel question) unless you pick an **Assistant model (Ask)**
  in Settings → AI → Models; summaries and tags stay on the chat model.
- **No resolution box on channel feeds.** The floating "Download
  resolution" box is gone; it sat over the Ask panel. Clicking a video's
  download arrow now shows a toast in the bottom-left corner that counts
  down, with the resolution to change, Edit, Now and Cancel. A resolution
  picked there is remembered for the next downloads.
- **Shorter quotes under Ask answers.** Each reference quotes the sentence
  it is cited for, not the whole caption line around it, with "…" where it
  is cut.
- **Ask answers channel questions from more of the channel.** A hosted model
  now reads three times as many passages, from a dozen videos instead of two
  or three. A follow-up ("what about its battery?") is searched as what it
  refers to, a question about a product looks in that product's videos
  first, "the best one right now" favors recent videos, and "what are his
  latest videos about?" is answered from the newest uploads. The model is
  told today's date and each video's own description, so it spells product
  names correctly, says when a view is old and says plainly when the videos
  do not cover a question.
- **Recommended ranks faster.** Opening the tab ranks the feed once, not
  twice, and each ranking of a large library with indexed channels is
  about a quarter quicker.
- **A downloaded video is no longer a "New channel for you".** A library
  video from a channel you have not watched yet ranks with the familiar
  picks, so it is not held to the stricter new-channel match or limited to
  two per channel, and new-channel slots go to actual discoveries.

### Fixed

- **Turning Ask on for a channel that does not exist.** A mistyped handle
  was looked up as a nameless channel, could be added, and showed as ready
  with nothing in it. The look-up now says no YouTube channel is there.
- **Ask on podcasts and people's channels.** "What does Huberman say…"
  now finds the channel "Andrew Huberman" (@hubermanlab); answers no
  longer credit a guest's words to the host; and a word in a question now
  matches its other forms in the captions ("dopamine fasting" finds "the
  dopamine fast"). Questions that named a channel no longer pull in its
  videos about itself (a Discord invite, a studio tour).
- **Ask with a model that thinks first.** DeepSeek and other reasoning
  models spent their whole token budget thinking: the search rewrite came
  back cut off (so follow-ups and product names were not used) and some
  answers came back empty. Ask now turns thinking off on OpenRouter;
  answers arrive in about 3–6 seconds instead of 8–27, as good as before.
- **Ask sent some questions to the wrong place.** "Is <channel> indexed?"
  went to the channel's videos instead of Horde; "how do I download his
  latest video?" on a channel page answered from the videos; "has he
  covered this device before?" on a watch page did not know which device;
  and a question naming no channel got told to index channels that already
  were. Each now goes where it belongs, and Horde's answer offers
  **Ask <channel> instead** when one or two channels are indexed.
- **Ask on what to buy now, and on firsts.** For a question whose answer
  changes over time (what to buy now, the current best), newer videos
  weigh more, so a channel's many older videos no longer outvote its newest
  roundup. Advice that does not age (repairs, maintenance, cooking, setup)
  is never weighed by date. "His first …" or
  "what he originally thought" now reads the oldest videos instead.
- **Ask on a named video or a year's roundup.** "Summarize his <title>"
  reads that whole video instead of three passages of it, and a year-end
  roundup now outranks the same year's mid-year "so far" video.
- **A streamed video opened at a moment started from the beginning.** A
  link to a moment in a video that is not downloaded (an Ask reference, a
  "said in videos" result, `?t=`) only jumped there when that video was
  already open; opening it fresh played from 0:00. It also lost the place
  you left a streamed video at.
- **Squeezed video cards beside the docked chat.** Video grids (channel
  feeds, Recommended, the library, search results) chose their columns from
  the window's width, so with Ask docked at the side five cards were
  squeezed into a narrow page. Columns now follow the space the grid has.
- **Empty Ask answers from reasoning models.** With a model that thinks
  before it answers (DeepSeek, some Gemini and GPT models), the thinking
  used up the reply's token limit and Ask reported "Model returned an empty
  reply". The limit now leaves room for both.
- **Opening a channel from a transcript search result.** Clicking the
  channel name on a result found by what was said in a video opened an
  empty channel page ("No YouTube URL is known", "Only YouTube channels
  can be subscribed to") unless you already had a download from it.
- **Captions of videos with dubbed audio.** For a video that has dubbed
  audio tracks, Horde asked YouTube for a dub's captions translated back to
  English, not the video's own. YouTube answered most of those requests with
  "too many requests", so Ask indexing of such a channel stalled at its
  first video and downloads of those videos got no captions (or wrong ones).
- **Ask knows when a video was uploaded.** No upload dates were stored for
  Ask channels, so references showed no year and answers could not tell an
  old view from a new one. Dates are now saved as captions are fetched;
  videos indexed before this keep no date until their channel is removed
  and added again.
- **Recommended forgot older watching in a busy history.** It read only
  your newest 600 watches, so with a YouTube history import or heavy use,
  channels you watched before then showed as "New channel for you" and
  throwbacks dried up. Channels you know now come from your whole history.
- Audio downloads (the **Audio** presets, and podcasts or other links
  without video) failed with "Download produced no file", to the library and
  to a device: the finished file was thrown away because it had no video.
  They now complete. A library audio download is stored as an audio-only
  `.mp4`; a device download keeps its `.m4a`.
- A download on a server without ffmpeg failed with "Download produced no
  file"; it now says ffmpeg is not installed. An ffmpeg set with
  `FFMPEG_BIN` (or installed after Horde started) is now used to merge
  downloads too, without a restart.

### Security

- A failed *Process library* request in Settings → AI no longer sends
  the raw error to the browser, which could quote the AI provider's URL.
  The error is logged on the server instead.

## [1.4.0] - 2026-11-16

### Added

- **Streamed videos pick up where you left off.** A video you streamed
  without downloading starts from where your account stopped, on any device
  (unless the link has a `?t=`). Live broadcasts start live.
- **Continue watching on Recommended**, with library videos first, then
  streams you left part-way, then videos you watched on YouTube lately. The
  Library tab's row keeps to library videos.
- **Streaming counts toward History watch time.** An hour of streaming
  showed as "<1m this week"; it now counts like a library video, and a
  video streamed then downloaded counts once.
- **Autoplay after a stream.** With *Autoplay related* on, a streamed video
  with no next part counts down to its first related video, skipping live
  broadcasts.
- **Ask knows your channels.** Questions about indexing, or about what a
  channel says, get each Ask channel with its status and progress, and
  "ltt" names Linus Tech Tips in a "what does X say" question.

### Changed

- **Comments load when you open a video** and more load as you scroll,
  for streamed videos and library videos with nothing saved yet. The
  *Load comments* and *Show more comments* buttons are gone.
- **Recommended opens faster.** The last page you saw shows at once while
  the fresh one loads, and re-ranking after a watch is about three times
  faster. Throwbacks stay out of the first 12 cards, and a card's menu
  moved to the top left so it no longer covers **+ Queue**.
- **Ask routes ordinary questions better.** On a watch page, how-tos about
  the app ("make subtitles bigger", "turn off autoplay") go to Horde
  instead of the video. With *Use my data* on, "do I have any videos
  about…", "what's downloading" and "recommend something" look up your
  library instead of guessing or asking which one you mean, and say so
  when nothing matches. Suggested setting changes show an **Apply**
  button reliably.
- **Channel indexing is quicker and more honest.** Reading a channel's
  listing makes about a tenth of the requests it did (1,000 videos in
  about 15 s), channels never indexed go ahead of the daily refresh, and a
  run cut short at the cap no longer counts as complete.
- The System page shows one "Filling in views and dates for <channel>" row
  per channel instead of one per feed load, and those lookups run at
  background priority so they no longer hold up a video you open.
- **Redownloading replaces a video only with a fresh copy of the same
  source** (matched by the `[id]` in its file name). Any other download is
  added as a separate video and the old one is left alone; delete it
  through the trash.
- An edit by someone without *Delete videos* that would put a video in
  reach of a channel's retention rule (moving it, changing its date,
  clearing its notes or taking it out of review) keeps the video, as a
  restore from the trash does. Kept videos no longer take a `keep_latest`
  place.

### Fixed

- Every channel page said "Not indexed", and **Index channel** seemed to
  do nothing.
- A stream that froze (the clock stood still and Play did nothing) now
  reloads at the same spot, staying in fullscreen; after two tries it falls
  back to the compatible stream, which now keeps the playhead.
- Streamed videos were slow to start, and the download menu could fail
  with HTTP 429, while channel and Discover feed cards filled their
  resolution badges. Badge lookups now stop when you leave the page and
  wait behind the video you open. Slow YouTube requests are logged, with
  what held the queue.
- Searching Settings for "chat" or "ai video chat" hid the AI Features
  section.

### Security

- The preview proxy connects only to addresses it has checked, on every
  redirect, and drops `Cookie` and `Authorization` headers when a redirect
  leaves the first site.
- A file or folder name chosen by a user can no longer become one of
  Horde's own folders (a leading dot is dropped), and the start-up cleanup
  of the staging folder leaves anything a library video points at.
- A late watch save from an offline device can backdate when you finished
  a video by at most a day, so it cannot hand the video to a "remove
  watched after N days" rule early.

### Upgrade notes

- Two database migrations run at start (one added column on stream
  progress, one on watch time); nothing to do.
- The stream preview and live stream proxy no longer go through
  `HTTP_PROXY` / `HTTPS_PROXY`, which was never a documented setup.

## [1.3.1] - 2026-11-08

This is the release planned as 1.3.0. The `v1.3.0` tag was put on the wrong
commit and never built, so there is no 1.3.0 image or release; update straight
from 1.2.x to 1.3.1.

### Added

- **Subscriptions.** One name for keeping up with a channel: **Subscribe**
  (it was Follow). The Subscriptions page in the top bar shows your
  subscriptions as a grid with chips for what is on (auto-download, Ask,
  cleanup); **Settings** on a card opens the channel's settings over the
  page. Channels that download or clean up for everyone without your
  subscription are listed under it. Add a channel by searching for it by
  name or pasting its link or `@handle`; the box shows the channel it found
  before you subscribe, with switches for automatic downloads and Ask.
- **Ask indexing on subscribe.** Subscribing, by hand or through a download,
  turns Ask on for a channel with up to 500 uploads; a bigger one gets a
  notice with **Index anyway** (when subscribing by hand).
- **New channels from downloads** (Settings → Library → Subscriptions): a
  download from a channel you do not subscribe to can subscribe you (as
  before), show **New channel · Subscribe / No thanks** on its card, or do
  nothing, and **Include new channels from members** decides whether
  members' downloads count.
- A member permission, **Manage subscriptions** (on by default), for
  subscribing and unsubscribing.
- **Bring in an existing archive.** Files dropped into the media folder are
  filled in from a yt-dlp `.info.json`, a Kodi/Jellyfin `.nfo`, or a
  `Channel/Year/Title [id]` path (and Tube Archivist's names). **Approve N
  ready** takes every file with a known title and channel at once, without
  moving it; **Fetch details from YouTube** fills one from its id, and **Fetch N from
  YouTube** looks up and approves every file known only by its id. A new
  guide covers moving from yt-dlp, Tube Archivist, Pinchflat and others.
  `.m4v` and `.mov` files import too.
- **Invite links.** Administrators can send a one-time link instead of a
  password: the person picks their own username and password and joins
  as a member. Members get a short welcome on their first visit.
- **Get started** on an empty library: download, subscribe, import, Takeout,
  household, phone and AI, each a link away.
- The setup wizard asks which devices people watch on and picks the
  playback mode from that, and remembers its step across a reload.
- **Ask without AI** answers with the matching documentation
  pages and settings instead of an error.
- Issue forms, a security policy, and a footer bug link with your version
  filled in. New docs: other platforms (Portainer, Synology, Unraid,
  `docker run`) and Watch on your TV.
- **Minimize Ask.** A button in its header folds the chat to a small bar at
  the bottom of the window, keeping the conversation and a half-typed
  question; the bar or the top bar's **Ask** brings it back as it was.
- **Default quality.** Pick the quality every download you start uses
  unless you choose another: the Download page, the watch page, the
  one-click download buttons, playlist subscriptions, channel pages and
  Ask. Set it in the setup wizard's Downloads step or Settings → Library →
  Downloads (Best available by default); it is saved with your account.
  Channel auto-download keeps its own per-channel quality.

### Changed

- **Install guides for more platforms.** Other platforms now covers Windows
  (WSL 2), macOS, Raspberry Pi and Proxmox next to Unraid, Synology and
  Portainer, with a table of which guide to follow. Unraid's database path
  moves to the pool (`/mnt/cache/...`), and the `docker run` recipe gets
  Compose's 40-second stop timeout.
- **A media folder Horde cannot write to is reported at start.** The
  container log says so and prints the `chown` that fixes it, instead of
  downloads failing later.
- **Releases only, published image by default.** `docker-compose.yml` runs
  the published release image and no longer has a build section, so a
  failed download stops with an error instead of quietly starting a long
  build on the host. `update.sh` (and **Update now**) pulls the image of
  exactly the release it checks out and checks the commit baked into it; a
  release whose image is still being published stops the update and leaves
  everything as it was. Building from the checkout is opt-in:
  `COMPOSE_FILE=docker-compose.yml:docker-compose.build.yml` in `.env`.
- **Chat about a video is in Ask.** The watch page's AI section is now
  **Summary** (with Regenerate) and a **Chat ↗** button that opens Ask on
  the video ("Ask <video>"). On a watch page Ask answers from the video by
  default, and still sends questions about Horde, your library or a channel
  where they belong. Your earlier chats about videos are in Ask's History.
- New installs pull the published image (`HORDE_IMAGE` in `.env.example`)
  instead of building on the host. Existing installs keep building until
  they set it.
- `DOWNLOADS_PATH` and `DATA_PATH` have no fallback in the compose file any
  more: Compose stops with a message naming the missing one, instead of
  creating root-owned folders. `update.sh` writes the running container's
  paths into `.env` before it updates, so updated installs are unaffected.
- A download that cannot reach the site says so ("Can't reach site") instead
  of yt-dlp's raw error, and the link preview answers 502 for it. yt-dlp's
  "please report this issue" footer no longer appears in errors.
- **Ask** moved from the footer to the top bar, left of the search box (a
  chat icon beside the search icon on a phone).
- Subscription cards open their settings from a **⋯** button.
- Settings → Library has one **Ask** section (Use my data, and Channels Ask
  can answer from) and a **Subscriptions** section; the old Followed
  channels list there is gone (use the Subscriptions page).
- **One Ask.** Ask about Horde and asking channels are one feature, **Ask**
  (the footer button and the phone tab, which was Chat). Each question goes
  where it fits, each answer says where it came from, and links under an
  answer ("Ask Horde instead", "Ask <channel> instead") ask it again from
  elsewhere; a chip beside the title shows when Ask is focused on a channel
  or video. Settings → Library → Ask channels is now **Channels Ask can
  answer from**, and the permission **Manage channel indexing**. The button
  that docks the chat at the side is an expand arrow.
- The one-click download buttons (Recommended, Continue watching, search
  results, History, rewatched suggestions) use your default quality. They
  always downloaded 1080p before; set Default quality to 1080p to keep that.
- A resolution picked on a channel page applies until you leave the page,
  instead of being remembered in the browser; the default quality covers
  the rest.

### Fixed

- Settings → Library → **Import from Google Takeout** dimmed the page but
  opened its dialog below the fold.
- The SponsorBlock chip slides in and fades out instead of popping.
- A failed download's error toast came back on every page load for ten
  minutes after the failure.
- Casting to a Chromecast sent the original file even when an H.264 copy
  existed, so AV1 videos failed on most Chromecasts.
- The first **Update now** (or `update.sh`) of a new install stopped with
  "would go BACKWARDS": a fresh clone is on `main`, usually ahead of the
  release its image runs. The guard now compares the release with the version
  that runs, and the install guides check out the newest release after
  `git clone`.
- A broken link from Comments to "Chat about a video" in the AI features
  guide.
- A download capped at a resolution (such as 1080p) from a link with no
  video, like a podcast or a SoundCloud track, downloads the audio instead
  of failing.

### Upgrade notes

- Nothing to do for most installs. An install that builds from source (no
  `HORDE_IMAGE` in `.env`) switches to the published image at its first
  update to this release. To keep building, add
  `COMPOSE_FILE=docker-compose.yml:docker-compose.build.yml` to `.env`
  once you are on 1.3.1, not before: the file it names does not exist in
  1.2.x, so a rollback to 1.2.x would leave Compose unable to start Horde.
  If you have a `docker-compose.override.yml`, append
  `:docker-compose.override.yml` to that line, since `COMPOSE_FILE`
  replaces Compose's automatic use of it. On `HORDE_UPDATE_CHANNEL=main`,
  the first update after 1.3.1 adds the line itself.
- A `HORDE_IMAGE` pinned to a version (`:1.2.2`) stays on that version, and
  from 1.3.1 on `update.sh` stops instead of reporting an update; remove the
  line, or end it in `:latest`, to update.
- Following `HORDE_UPDATE_CHANNEL=main` from 1.2.x: wait until this release
  is out before updating. The old `update.sh` starts the newest release
  image rather than building `main`; once on 1.3.1, the next update switches
  to building.
- An install already stopped by "would go BACKWARDS" (cloned from `main`,
  running the published image) updates normally again once this release is
  out, since it contains that checkout.
- The update to this release still runs the previous `update.sh`, which
  starts whatever `:latest` is. Update once the release page is up (that is
  when the in-app notice appears); if you updated earlier and Horde still
  reports 1.2.x, run `bash update.sh` again.

## [1.2.2] - 2026-11-03

### Added

- **Ask: search and question what channels say.** Turn on Ask for a YouTube
  channel (Settings → Library → Ask channels, or the channel's settings) and
  Horde indexes the captions of its videos in the background. The search
  bar's results then show **Said in videos** moments that mention your
  words, and naming the channel in the chat panel answers from what it said,
  with a numbered reference that opens the video at that moment. Search
  works without AI; asking needs a chat model, and an embedding model helps
  it find meaning. Conversations are saved for your account (**History** in
  the chat panel). Members need the new **Manage Ask channels** permission
  to add channels.
- The chat panel can dock as a full-height column at the side of the page
  (drag its edge to resize); a video plays in theater layout while it is
  docked.
- **Tune Recommended+.** **Algorithm** above the feed opens every setting
  behind it: presets (Balanced, Catch up, Familiar, Explorer, Nostalgia) or
  your own mix of kinds of picks, match strictness, freshness, popularity
  (hidden gems to popular), variety, shuffle, repeats, your taste window,
  filters (Shorts, past live streams, length, upload age) and sources. The
  feed re-ranks as you go; Account settings shows the same settings. A new
  kind of pick brings back videos you finished a while ago (rewatch), and
  each card's menu says **Why this video?** with every part of its score.
  Type in interests to get more of a topic (Horde searches YouTube for
  them) and block topics by their words or by meaning, each for good or
  until a date. Save your settings under a name and, if you like, share
  them with the other accounts.
- **One history.** History now lists videos you streamed and your imported
  YouTube history beside library watches. Remove videos from it (one at a
  time or with **Select**, a whole day at once), or keep them in it but out
  of your recommendations (their cards fade). Recent YouTube views join
  Continue watching (up to five).
- **Comments.** Horde saves the top 100 YouTube comments of every video in
  the library, with replies to the most popular threads, in the background
  (new downloads first, one video every 30 seconds), and fetches them again
  when a video is a week, a month, six months and a year old, while its
  comments are still coming in, and every six months after that. They show
  under the video, pinned and creator comments marked, with **N replies** to
  open a discussion and timestamps that seek the player; **Show more
  comments** reads further from YouTube on request, a small refresh button
  fetches and saves them again (Edit details), and a streamed video loads
  its comments when asked. Library search also finds videos through their
  comments (after title and description matches), and the video chat knows
  how viewers reacted. Saved comments stay when a video leaves YouTube. Turn
  it all off with Settings → Library → **Comments**; saved comments are
  kept, and the setting shows how much space they take and can delete them.
- A streamed episode finds the next part of its series among the channel's
  next 50 uploads, leads Up next with it and autoplays it.
- "Channels you might like" cards show each channel's profile picture.

### Changed

- **Use my data** for Ask about Horde moved from a switch at the top of the
  chat to Settings → Library, with three choices: **Off**, **AI on my
  network only** and **Any AI, including cloud**. A line under them says
  which AI you have and whether your data goes to it, and the assistant
  links the setting when a question needs your data and it is off.
- Ask about Horde has a one-line header (no subtitle) and suggests five
  questions when it opens instead of three.
- Search results are one list ranked across the library, streams and
  YouTube (the library leads) instead of a section per source.
- YouTube auto captions clear 2.5 seconds after the last word instead of
  staying on screen through a silence.
- Stream details no longer repeat the length and resolution.

### Fixed

- On iPhone and iPad, the chat panel and the search bar stay visible above
  the on-screen keyboard.
- Following a channel link from a video opened from search results opens the
  channel instead of the search results.

### Upgrade notes

- Database migrations `0022_ask_knowledge` to `0026_rec_algorithms` add new
  tables and one column to user settings; nothing existing is rewritten.
  Ask needs SQLite with FTS5 (the official image has it).

## [1.2.1] - 2026-10-30

### Added

- **Recommended+**, a third home tab for when you don't know what to watch:
  new uploads from your channels, more like what you've watched lately,
  channels you've never watched (found on YouTube in the background) and the
  odd throwback, mixed into one feed. Cards have "Not interested" and "Don't
  recommend this channel" (with Undo, and listed in Account settings), a
  "Channels you might like" row, and optional outlines in your accent color
  for downloaded, your channels and new. The background search is gentle:
  only for people who opened the tab lately, at most 7 YouTube calls a person
  every 6 hours, 20 seconds apart and 30 an hour in all, pausing when YouTube
  pushes back. It can be turned off in Settings → Library, which hides the tab.
- Videos you watch without downloading now count as watch history for
  recommendations.
- **YouTube history from Google Takeout** (Settings → Library, and an optional
  setup step): import your watch history, then pick which subscriptions to
  follow and which playlists to copy (private). Each account imports its own;
  it is a one-time copy, so import a newer export to catch up (only new views
  are added). Videos you watched on YouTube get a **Watched** badge on channel
  pages, count as seen in Recommended and Recommended+, and the channels you
  watch there steer both (recent viewing far more than old, with the odd
  **Throwback**). The Download page lists what you rewatch most and have not
  downloaded, and History stats can count YouTube views (never as watch time).
- Live broadcasts of followed channels show up in Recommended (with
  "Include not downloaded" on) and Recommended+: first when you watched the
  channel in the last two weeks, a few cards in otherwise.
- Channel pages show the channel's YouTube profile picture.
- A live stream you left (screen off, another app) reconnects when you come
  back a minute or more later and plays on from where you left it in the live
  timeline, as if paused there.
- **The installed app feels like a phone app.** On a phone, a floating tab
  bar at the bottom of the screen holds Home, Search, Download and Chat (Ask
  about Horde); the current tab shows its name, and tapping it again jumps to
  the top. Choose the tabs (also Playlists, History, Offline or Settings) and
  their order in Settings → Appearance → Tab bar. The bar follows your panel
  transparency settings, hides while the keyboard is up, and the mini player,
  queue and toasts sit above it. Everything else stays in the menu at the top
  right.
- In the app added to the iPhone or iPad Home Screen, swipe right from the
  left edge to go back.
- **Ask about Horde does more than answer.** It links settings and pages
  (following one opens the right tab, scrolls to the setting and rings it),
  offers to change safe settings for you with an **Apply** button and
  **Undo** (riskier ones, such as AI keys, accounts and the storage limit,
  it only links to), and with **Use my data** on answers about your own
  downloads, history, playlists and library, sending only what a question
  needs and asking first when the AI is a cloud service. It offers to
  download a link you give it or build a playlist from videos it found, and
  writes custom CSS you preview for 20 seconds before keeping it. Each
  opening suggests three questions, starting with **What can you do?**
- An optional **Assistant model** (Settings → AI → Models) gives Ask about
  Horde a stronger model than summaries and tags use. The assistant knows
  roughly how capable its model is and says when a bigger one would write
  better CSS.
- Settings links can point at one setting: `/settings?tab=appearance&find=background`
  scrolls to it and highlights it.
- `?nocss` on any address loads Horde without your custom CSS for that tab,
  with a notice and a button to turn it back on, so a stylesheet that hides
  the page can always be fixed.

### Changed

- In the installed app on a phone or tablet, the page no longer bounces or
  pulls to refresh past its ends, pinching no longer zooms the whole interface
  (use Settings → Appearance → Font size), and long-pressing a thumbnail or the
  menu no longer selects text or opens a link preview. A browser tab and the
  installed desktop app keep the browser's usual behaviour.
- The installed app has proper icons on Android, including one the launcher
  can shape to match its other icons.
- New search results start at the top of the page instead of wherever the
  page was scrolled.
- A channel page's search index state ("Not indexed") sits beside Follow
  instead of on a line of its own, and the header counts "videos downloaded"
  instead of "videos in library".
- Live broadcast cards keep the same 16:9 thumbnail as the cards beside them
  instead of growing taller with black bars.
- Recommended now includes not-downloaded uploads from every indexed channel
  by default, not only followed ones, and honours "not interested".
- Video cards in every grid line up: cards in a row are one height, the text
  starts right under the title, details spread over spare lines instead of
  leaving gaps, and the download button is a small icon at the bottom right.

### Upgrade notes

- Database migrations `0020_recommended_plus` and `0021_youtube_watch_events`
  add new tables only.

### Fixed

- Deleting the video that is playing stops it at once, instead of it playing
  on in the mini player.
- On iPhone, the bulk-select bar's buttons no longer sit under the home
  indicator, and Safari's toolbar no longer pushes the bottom of dialogs and
  the queue off screen.
- On iPhone and iPad the page under the top bar now keeps its place when iOS
  changes the status-bar area after load (opening the installed app, rotating,
  leaving fullscreen): no more empty band above the video on iPhone, and the
  bar no longer covers the top of the video on iPad.
- On phones and narrow windows, "AI generated chapters" and its Regenerate
  button sit right above the chapter list instead of above the description.
- AI chats (Ask about Horde and video chat) no longer fail on a brief rate
  limit from the AI provider: a 429 before the answer starts is retried after
  1, 2 and 4 seconds (or the provider's `Retry-After`, up to 10 seconds), and
  the provider's own reason is logged.
- Ask about Horde keeps the question box focused after sending, so the next
  question needs no click.
- Channel catalog refreshes no longer queue an embedding job for every
  catalog video, only for those whose title or description changed. Completed
  AI jobs are deleted after 7 days instead of being kept forever (the first
  run on an existing install clears the backlog).

## [1.2.0] - 2026-10-29

Save part of a stream or video as a clip, ask Horde how to do something from
inside the app, and rebind every player hotkey. The interface gets a design
and motion pass, and phones get a player that taps like YouTube's.

### Upgrade notes

- **One database migration** (`0019_download_clips`) runs on its own at
  startup. It only adds two columns to `download_jobs`; Horde backs the
  database up first, as for every migration. Rolling back to 1.1.x needs
  `update.sh --rollback` or a restored backup (the older version refuses a
  database it does not know).
- **Passwords are no longer checked for length.** Any non-empty password is
  accepted (the 8-character minimum and the "not the username" rule are gone);
  new-password fields show a strength meter as advice instead. Existing
  passwords are unchanged. If Horde is reachable from the internet, choose
  strong passwords yourself (see
  [Internet exposure](docs/ops/internet-exposure.md)).
- Accounts that never changed them get the new defaults: the **Oxanium** UI
  font and the **underline** nav indicator. Pick Inter or the liquid indicator
  under Settings → Appearance to go back.
- The **Autoplay the next part** setting is gone: with **Autoplay related** on,
  the next part of a series now plays first, then a related video. The separate
  phone-only preview toggle is folded into **Autoplay previews on hover**.
- The image is about 5 MB larger: it carries the docs' Markdown and the
  frontend source under `/app/source` for Ask about Horde.

### Added

- **Clips.** "Save a clip…" in the ••• menu under a live stream, a past stream
  or a downloaded YouTube video saves just that part as its own library video.
  The picker opens under the player; drag the start and end handles on the seek
  bar (arrow keys move a focused handle) with a frame preview while dragging.
  A live clip is cut from the stream's DVR window. Several clips of one video
  can sit side by side, and a clip is never mistaken for the full video.
  API: `POST /api/downloads/clips`. See [Clips](docs/guides/watching.md#clips-of-a-stream).
- **Seek previews for streamed videos** from YouTube's storyboards, when
  there are no local sprites (not for broadcasts that are still live).
- **Ask about Horde**: a chat panel, opened from the new footer, that answers
  questions about using, setting up and troubleshooting Horde from the docs and
  source code shipped with your version, with links to the pages and files it
  used. It floats in the corner (drag and resize it like the mini player),
  stays open across pages and tells the model which page you are on. It uses
  the configured chat model (local or cloud) and the `use_ai` permission. See
  [ADR 0018](docs/adr/0018-help-chat-retrieval.md).
- **Footer** on every page with Ask about Horde, the docs, the GitHub issue
  tracker and the source. It replaces the "Report it on GitHub" line at the
  bottom of Settings.
- **Rebindable hotkeys.** Settings → Playback → Hotkeys lists every shortcut;
  click one and press a new key. A new `/` hotkey focuses the search bar
  from any page. See [Keyboard shortcuts](docs/reference/keyboard-shortcuts.md).
- A **YouTube ↗** link on streamed watch pages, back to the original video.
- AI answers render code blocks, headings and links.

### Changed

- **Phone player**: a tap shows or hides the controls and a large centre
  button plays and pauses, like YouTube; captions scale with the picture and
  stay centred.
- **Touch screens** lose the website tells: no tap flash or double-tap delay,
  no zoom when a text field is focused, and screens fit under the URL bar. The
  phone status bar follows the chosen theme.
- **Search** sections have counts and a note on where results come from, with
  chips at the top to jump to each; YouTube results show "Searching…" from the
  first keystroke instead of popping in late.
- **Settings** are trimmed: less subtext, the palette list is grouped into Dark
  and Light, and a few options are renamed ("Max indexed videos per channel",
  "YouTube results in channel search", "YouTube results in library search").
- **Design pass**: status colours use new danger, warning and success theme
  roles, buttons share one style, text-character icons are SVG icons, and text
  on accent buttons stays readable on light themes (a new `--on-accent` role,
  also for custom CSS). `PRODUCT.md` and `DESIGN.md` describe the design system.
- **Motion**: toasts, dialogs, the channel settings sheet, the bulk actions bar,
  the Up next queue and new download jobs animate in and out; the liquid nav
  indicator pours into the clicked item; "+ Queue" briefly reads "Queued".
  Reduced-motion users keep fades and colour feedback without movement.
- Oxanium ships with Horde, so the default font needs no request to Google.
- The animated background keeps running in theater mode.
- The Download page says "Save to this device" instead of "client".
- Download sharing is no longer asked during admin account creation; it stays
  under Account settings.
- yt-dlp 2026.10.26.

### Fixed

- A redownloaded or replaced video could show seek previews from the old file;
  browsers now also revalidate sprite sheets instead of caching them for days.
- A missing video file no longer shows "This device couldn't play the AV1
  video"; the compatibility prompt appears only when the device cannot decode
  the original.
- The "Preparing for Safari" gate no longer flashes on files that are already
  prepared.
- Chapter markers past the end of a trimmed video are no longer drawn (or
  focusable) on the seek bar.
- Download cards show "No preview" instead of a broken image and wrap long
  errors; long playlist and queue titles can be read in full.
- Text fields on phones no longer shrink below a large font-size setting.
- The backend no longer crashes at startup in development when the frontend
  has not been built.

## [1.1.1] - 2026-10-26

### Changed

- The install guides, README quick start and `.env.example` are rewritten for
  people new to Docker: every command explained, how to check each step, a
  `sudo` note, and a troubleshooting table for the usual first-install errors.
- GPU passthrough and a different host port now go in
  `docker-compose.override.yml` instead of edits to `docker-compose.yml`, which
  make `update.sh` and the **Update now** button stop. If you uncommented the
  GPU lines in `docker-compose.yml`, move them (see Updating → Local compose
  edits). The `/dev/dri` example uses the host's numeric group IDs.
- The setup wizard's Ollama step, the update-button setup help and the
  password-reset hint say where to run the commands, including a crontab line
  for hosts other than TrueNAS.
- The player uses Shaka Player 5 for stream previews and live broadcasts.
  Captions keep working in picture in picture: Shaka 5 dropped the text
  visibility calls the player used. A Playwright test now plays real DASH and
  HLS media through Shaka.
- The image's frontend build stage, CI and `.nvmrc` use Node 26 (Node 24 or
  newer still works for building from source).

## [1.1.0] - 2026-10-25

Deleted videos now wait in a trash, channels can clean up after themselves,
playlists and offline downloads can be private, History shows your watch stats,
and Horde can send notifications. Sign-in gains two-step codes and the hardening
needed to put Horde on the internet behind a reverse proxy, if you choose to.
Playlists can hold videos you have not downloaded, Recommended works without
AI, and AI works with any OpenAI-compatible provider: paste a key or a server
address.

### Upgrade notes

- **Nine database migrations** (`0010_trash` to `0018_playlist_entry_links`)
  run on their own at startup. All but one only add tables and columns;
  `0017_playlist_stream_entries` rebuilds `playlist_items` (so an entry can
  outlive its video) and copies each entry's title, channel, link and duration
  from its video. Horde backs the database up first, as for every migration. Rolling
  back to 1.0.x needs `update.sh --rollback` or a restored backup (the older
  version refuses a database it does not know).
- **Deleting a video no longer frees the disk straight away.** Its files wait
  in `downloads/.horde-trash` (and `data/trash`) for 7 days. Set
  `HORDE_TRASH_DAYS=0` to keep the old immediate delete. Keep `.horde-trash` on
  the same filesystem as the videos (it is, unless a channel folder is a
  separate mount): videos are moved there by renaming, never copied.
- Existing playlists become **App-wide** and belong to the first
  administrator, so nobody sees anything change.
- Videos already saved for offline viewing have no owner and stay visible to
  everyone on the device. The browser's offline database moves to a new
  version on first open; nothing is deleted.
- Watch time was never recorded before, so the History stats start counting at
  this upgrade, and retention's "finished more than D days ago" counts only
  videos played to the end from now on.
- Every account starts with two-step sign-in off. A two-step account's secret is
  stored in the database like the session hashes: protect `DATA_DIR` and its
  backups. An administrator's first sensitive action after the upgrade asks for
  the password once.
- Notification targets are new; existing installs have none. New targets get
  *Failed sign-ins* by default.
- New Python dependency: `segno` (QR codes, pure Python). The image build picks
  it up.
- New environment variables, all optional: `HORDE_TRASH_DAYS` (default 7),
  `HORDE_MIN_FREE_GB` (default 2), `HORDE_PUBLIC_URL` (links in notifications).
  See [Environment](docs/ops/environment.md).
- An installed app picks up the new **Share to Horde** option on Android after
  it is reinstalled once.
- **AI settings are converted once** to the new single provider: an OpenRouter
  setup keeps its key and models, an Ollama setup keeps its URL (now with
  `/v1`) and models, and an OpenRouter-for-chat, Ollama-for-embeddings setup
  becomes a second embeddings server. Nothing is re-indexed. An Ollama URL that
  was left empty for auto-discovery (as on an install that never saved AI
  settings) is looked up at startup and then every minute until one answers.
  Rolling back to an earlier release after this start loses the AI provider
  settings (the old keys are gone); set them again. The
  `/api/ai/openrouter/*` endpoints and the `ollama` / `openrouter` blocks of
  `/api/health` are replaced (see [ADR 0017](docs/adr/0017-openai-compatible-provider.md)).

### Added

- **Trash.** Deleting a video asks **Move to trash?** and shows a toast with
  **Undo**. Trashed videos leave the library, search and playlists at once and
  can be restored for 7 days with their tags, playlist places, watch progress
  and AI results. **Settings → Library → Trash** shows how many videos and how
  much space the trash holds, lists them to restore or erase one by one, and
  has **Empty trash**; Settings → System → Storage shows the trash's share of
  the disk. A crash or an unmounted share mid-delete never loses media. API:
  `/api/trash`. See [Library](docs/guides/library.md#trash).
- **Max disk usage.** Settings → System → Storage takes an optional limit (in
  GB) on the library's size, with a usage bar that turns amber from 90 %.
  Downloads, channel auto-downloads and playlist syncs wait while the library
  is at the limit, a video would not fit, or the disk has less than
  `HORDE_MIN_FREE_GB` free, and start again by themselves when space is freed.
  Waiting downloads say why on their card and in a banner, and `/api/health`
  reports a warning. A download that hits "no space left on device" now stops
  with its own `disk_full` error instead of failing every following download.
- **Retention rules for channels.** Keep only the newest N videos, remove
  videos added more than D days ago, and/or remove videos finished more than D
  days ago that nobody has watched since. A preview says what a rule would remove before you save it;
  rules run right after saving and then hourly, and everything goes to the
  trash with its reason ("Retention: keep latest 20"). Videos in a playlist,
  with notes, partway through for someone this week, added in the last day or
  restored from the trash are never removed. Renaming a channel onto an
  existing one turns the rules involved off. See
  [Channels](docs/guides/channels.md#retention).
- **Private playlists.** Every playlist has an owner and is **App-wide** or
  **Private** (only its owner sees it, not even administrators). Any account can
  make private playlists; App-wide ones still need **Manage playlists**, and
  subscribing to or syncing a YouTube playlist needs **Download**. See
  [Playlists](docs/guides/playlists.md).
- **Sharing offline downloads between accounts.** Saved videos remember which
  account saved them, and each account can keep its downloads private from the
  other accounts on a shared device (Account settings, or when an administrator
  adds the user). The default is to share. The Offline page shows what others
  shared ("Saved by jon") and how many private videos there are, with **Switch
  account**; with no connection, **Unlock** takes the owner's password so nobody
  is locked out of their own downloads. The device keeps a check value of that
  password (never the password) only while it holds that account's downloads.
  See [Offline](docs/guides/offline.md#sharing).
- **Signed-in devices** in Account settings: every browser signed in to your
  account ("Safari on iPhone"), with its address and last activity. Sign one
  out, or all your other devices; administrators can do the same for a member
  from Users.
- **Two-step sign-in.** Any account can add codes from an authenticator app
  (Account settings → Two-step sign-in), with ten single-use recovery codes. A
  lost phone is fixed with a recovery code, by an administrator, or with
  `python -m app.cli reset-2fa <username>`; the password reset from the server
  log still asks for the second step. Administrators can require it of
  administrators or of everyone (Settings → System → Security). See
  [Two-step sign-in](docs/ops/authentication.md#two-step-sign-in).
- **Confirm your password for sensitive administrator actions.** Adding a user,
  changing an account's type, permissions, password or two-step sign-in,
  disabling or deleting an account, signing someone else out, changing the
  two-step requirement and a factory reset ask for the password again (and a
  code, with two-step sign-in) if it was last entered more than ten minutes
  ago. See [Confirming your password](docs/ops/authentication.md#reauth).
- **Internet exposure checklist.** A new guide,
  [docs/ops/internet-exposure.md](docs/ops/internet-exposure.md), for putting
  Horde behind a public name with a login: Caddy and nginx examples with
  sign-in rate limits, the settings to use, and an honest list of the risks
  that remain. Settings → System → Security shows a pass/warn checklist computed
  by the server. The docs now say "LAN or VPN by default" instead of "never
  expose Horde".
- **Notifications.** Settings → System → Notifications sends messages to
  [ntfy](https://ntfy.sh), a Discord channel or any webhook: failed downloads,
  finished downloads (optionally only automatic ones), downloads paused for
  disk space, a new release, a failed update, a followed channel going live,
  repeated failed sign-ins and (opt-in) a sign-in from a new device. Bursts
  become one summary a minute, and **Send test** shows the result inline.
  Tokens and Discord webhook secrets stay on the server and out of the logs.
  Set `HORDE_PUBLIC_URL` to add links back to Horde. See
  [Notifications](docs/ops/notifications.md).
- **Watch stats on History.** A band at the top of History shows your watch
  time this week, videos finished, your streak, your top channel and the last
  30 days at a glance; expand it for watch time per day, top channels and tags,
  a weekday × hour chart and how much of the library you have watched, over 7
  days, 30 days, a year or all time. Seeking does not count, and only your own
  watching is shown. See [History](docs/guides/history.md#stats).
- **Send links to Horde in one tap.** The installed app appears in Android's
  share sheet, `/download?url=<link>` fills in the Download page (nothing is
  queued until you press Download), and the Download page has a bookmarklet.
  The downloads guide describes an iPhone Shortcut.
- **Files for Jellyfin, Kodi and Plex.** An off-by-default setting (Settings →
  Library → Metadata and catalog) writes a Kodi `.nfo` and a `-thumb.jpg` next to
  every video and a `tvshow.nfo` in each channel folder, so a media server
  pointed at the same folder shows proper titles, dates, tags and artwork
  (channel = show, year = season). See
  [Media servers](docs/guides/media-servers.md).
- **Any OpenAI-compatible AI provider.** Settings → AI is one form: paste an
  API key or a server URL. Keys from OpenRouter, OpenAI, Gemini and Groq are
  recognised on their own; any other provider or server takes its URL (and a
  key if it needs one). Connecting shows which provider it found, and the chat
  and embedding models are listed from the server. Embeddings can use a
  second server, for providers without them. **Find a server on this machine**
  probes the usual local ports. The setup wizard offers the same field, or
  **Run Ollama for me** (the bundled container, with models sized to the
  GPU). Costs and the weekly budget show for providers that report
  cost (OpenRouter). [AI setup](docs/ops/ai-setup.md) explains which URL to
  use from inside Docker.
- **Playlists with videos that are not downloaded.** Pasting a link into a
  playlist, or **+ Playlist** on a stream's page, adds the video without
  downloading it; it shows a **Download** button and plays as a stream.
  **Download all** downloads the rest to the server, and **Remove from
  server** deletes the downloaded copies (to the trash, with Undo) while the
  playlist keeps them. Videos that another playlist also holds stay
  downloaded.
- **Recommended without AI.** The home page's Recommended tab is always there:
  without an AI provider, For you ranks from your watch history (channels you
  watch, shared tags, followed channels, freshness). **Include not
  downloaded** also suggests followed channels' indexed uploads.
- **A channel's other live streams first.** Watching a live stream, More like
  this starts with the channel's other broadcasts that are live right now
  (a tournament's A and B streams).
- A **Report it on GitHub** link at the bottom of Settings.

### Changed

- **A tidier channel page.** The header has just **Follow**, **Download…** and a
  gear for **Channel settings**, a side sheet (full height on phones) holding
  automatic downloads, the new cleanup rules, following, the YouTube search
  choice, and rename and indexing. Chips under the name show what is on and
  open the matching section; search, Videos/Live, sort, the undownloaded switch
  and layout share one toolbar.
- **Manage playlists** now means creating App-wide playlists and editing other
  people's. Deleting an account deletes its private playlists and hands its
  App-wide ones to the administrator who deleted it.
- **Home and the HORDE logo start the home page over**: they close a channel
  opened from the sidebar, clear the tag, select mode and search, and keep your
  Library/Recommended choice.
- Watch page: a related video's channel name opens that channel, and the AI
  summary can no longer be dragged taller than its text.
- Download page: the **Offline (this device)** destination is now **Direct
  download to client**, and **Paste** only shows where the browser lets Horde
  read the clipboard (HTTPS); on plain HTTP paste with Ctrl+V or ⌘V.
- `update.sh` accepts a `warning` health status, so an update is not rolled back
  because downloads are waiting for disk space.
- Developers: the temporary `app.services.downloader` facade is gone (import
  from `app.services.downloads`), `frontend/src/api.ts` is split into
  `frontend/src/api/*.ts` behind the same entry point, and the videos router is
  split into `videos.py`, `video_ai.py` and `video_media.py`. The OpenAPI schema
  is unchanged by the split.
- Deleting a video that came from a link keeps its playlist entries, as
  streamed entries, instead of removing them.
- Panels that switch sides (the queue when the mini player opens or closes,
  the channel download panel) glide instead of jumping, and hover highlights
  fade.
- Dragging the description box open until all the text shows counts as
  expanding it (the arrow flips and the tags button appears); collapsing
  returns to the default height.
- The video chat answers in a more natural voice and no longer recites the
  title and description when you say hello.

### Fixed

- Channel auto-download no longer downloads a video again after you deleted
  it. The video stays in the channel feed as "not downloaded", and downloading
  it by hand or restoring it from the trash lifts the skip.

### Security

- **Concurrent sign-in attempts could get past the throttle.** A burst of
  simultaneous guesses all passed the budget check before any failure was
  counted (80 at once got 43 judged instead of 5), and the burst filled the
  server with password hashing. A guess now reserves a try before it is hashed,
  hashing is capped to the number of CPUs (`503 busy` beyond that), and one slot
  is kept for a browser that has signed in before. This predates 1.1.0.
- **Sign-in hardening for an internet-facing server.** HSTS on real HTTPS
  responses; a per-account daily ceiling that slows guessing across many
  addresses without a lockout an attacker could use (a browser that signed in
  before, holding a signed `horde_device` cookie, is spared it); IPv6 clients
  throttled per /64; wrong second-step codes escalate the wait per account; a
  right password of a two-step account still uses up a try until its code is
  entered; and `X-Forwarded-For` is read across every header line, so a proxy
  that adds its own line cannot be spoofed.
- **Administrators can no longer set their own password without the current
  one.** `PATCH /api/users/{id}` let a stolen administrator cookie choose a new
  password and then lock the owner out; it now answers `400`
  `use_change_password` for your own account.
- **Device downloads are private to their account.** A download queued for
  "this device" is visible and fetchable only by the account that queued it,
  administrators, and, while that account shares its downloads, other accounts.
  Before, any account with the offline-download permission could fetch it (ids
  are sequential) or see it in the queue and its progress stream.
- **pip in the image no longer trusts the compromised emSign root CAs.** The
  base image's pip 26.2.1 vendors certifi 2026.6.17 (GHSA-6q48-6c7w-9gw2) and
  uses it when `YTDLP_AUTO_UPDATE=1` fetches yt-dlp from PyPI. The image now
  installs pip 26.2.2, hash-pinned in `docker/pip.lock`, which vendors certifi
  2026.10.19. Horde's own certifi was already patched. This predates 1.1.0:
  1.0.3 shipped with it.

## [1.0.3] - 2026-10-21

### Changed

- Recommendations and category shelves are rebuilt on whole-video profiles
  (title/description plus a share of the captions) instead of a single best
  caption chunk, so one caption passage that happens to match no longer pulls
  in an unrelated video.
- **For you** is tuned to the viewer: seeded from the 30 most recent watches,
  weighted by recency and by how much of each was watched, mixing channels
  instead of filling the shelf from one, boosting followed channels, and
  moving already-watched videos to the end so infinite scroll still pages
  through the whole library.
- **Category shelves** are grounded in real examples: the chat model names
  sample videos for each category, unbacked proposals are dropped, and a
  video joins a shelf only when the category is among its best matches.
- **More like this** re-ranks one fixed nearest-neighbour pool on every page
  (pages continue a single ranking), nudged by same channel, shared tags
  (rare tags count more) and −0.05 for videos the viewer has watched.
- Tag enrichment reuses the library's most used tags with their exact
  spelling, so tag chips and the related-videos tag boost stay consistent.
- Embedding-profile matrices rebuild only changed videos' profiles.

### Security

- Pillow is now 13.0, which fixes out-of-bounds reads, decompression bomb
  bypasses and other flaws in its image decoders (CVE-2026-112395,
  CVE-2026-112397, CVE-2026-112400, CVE-2026-112404, CVE-2026-112895,
  CVE-2026-112896, CVE-2026-112897, CVE-2026-112899). Horde decodes uploaded
  backgrounds and avatars and downloaded thumbnails with Pillow.

## [1.0.2] - 2026-10-20

### Upgrade notes

- **Building from source now needs Python 3.14 and Node 24.** The image,
  CI and docs all moved from Python 3.12 and Node 22 to Python 3.14 and Node
  24 LTS. The Docker image needs no action: `docker compose pull && docker
  compose up -d` picks it up.
- The database gains a column for profile pictures (migration
  `0009_user_avatars`, a plain `ADD COLUMN`). It runs on its own at startup.
  Pictures are stored under `DATA_DIR/avatars/`.

### Added

- Profile pictures. Everyone can set a picture for their own account; it is
  shown next to their name.
- A "Forgot password?" link on the sign-in page. It writes a one-time code to
  the server log (`docker logs horde`); the code and a new password reset the
  account. Codes last 15 minutes and allow 5 wrong guesses. See
  [docs/ops/authentication.md](docs/ops/authentication.md).
- Videos that are not downloaded yet can be queued: "+ Queue" appears on the
  watch page's related videos and on channel feed and search cards.
- An opt-in setting, "Autoplay the next part", plays the channel's next upload
  when it clearly continues the series you just finished, downloaded or not.
- Channel pages show a live broadcast first, with a LIVE badge, and have a
  Videos / Live switch that lists the channel's past streams. Downloading a
  past stream longer than 2 hours asks first and shows the estimated size.
- Desktop users can resize the watch page panels, and the AI chat input grows
  from the box edge.

### Changed

- React 19. Menus, dialogs and the player behave the same; report anything
  that does not.
- Account settings moved to `/account`, and search moved into the navigation
  bar.
- In theater mode the video details sit centred under the player. On very
  wide screens with the related sidebar off, the AI panel and description sit
  side by side.
- The Recommended home tab hides the sort controls, and video cards and
  thumbnails fade in as pages load.
- The volume slider's level uses the accent colour, and the System tab's update
  banner is part of the Updates section.
- Opening the page of a YouTube channel you do not follow checks whether it is
  live: at most one YouTube `/live` page fetch per channel every 2 minutes,
  skipped when live checks are off or paused after a 429.

### Fixed

- Live streams that YouTube serves as separate audio and video (most
  broadcasts now) play again, with sound. They answered "This video is not
  live right now". Seeking back in the DVR window keeps audio and video in
  step.
- The Vite dev proxy keeps the browser's `Host` header, so the dev server no
  longer fails the CSRF origin check.

### Security

- YouTube URLs are matched by exact host (`youtube.com`, `*.youtube.com`,
  `youtu.be`), so hosts such as `notyoutube.com` or
  `youtube.com.evil.example` are no longer treated as YouTube.
- The Ollama and OpenRouter connection tests no longer return raw exception
  text, which could include internal URLs or upstream responses. They give a
  short reason and log the details.
- certifi is now 2026.10.19
  ([GHSA-6q48-6c7w-9gw2](https://github.com/advisories/GHSA-6q48-6c7w-9gw2)).

## [1.0.1] - 2026-10-18

### Changed

- The frontend is built with Tailwind CSS 4 through its Vite plugin; PostCSS
  and Autoprefixer are no longer used. The interface looks the same: colors,
  line heights, button cursors and spacing keep their Tailwind 3 values. Date
  and time fields are 2px shorter and now match the text fields beside them.
  The interface now needs Safari / iOS 16.4, Chrome or Edge 111, or Firefox 128
  or newer; older browsers draw translucent panels and overlays as solid fills.

### Fixed

- The H.264 compatibility copy of a YouTube video could be YouTube's default
  best stream (often 4K VP9 or AV1) instead of its 1080p H.264 stream, so
  devices that needed the copy, such as an M1 iPad with an AV1 video, still
  could not play it. Copies are now checked after download and encoded locally
  when they are not H.264. Bad copies saved earlier are removed at startup, so
  the player offers to make them again. The progress bar no longer runs to 99%
  twice while the copy downloads.

### Security

- React Router is now 7.18, which fixes open redirects through crafted
  navigation paths ([GHSA-jjmj-jmhj-qwj2](https://github.com/advisories/GHSA-jjmj-jmhj-qwj2),
  [GHSA-wrjc-x8rr-h8h6](https://github.com/advisories/GHSA-wrjc-x8rr-h8h6)) and
  an SSR hydration flaw Horde was not exposed to
  ([GHSA-337j-9hxr-rhxg](https://github.com/advisories/GHSA-337j-9hxr-rhxg)).
- The frontend now builds with Tailwind CSS 4, which drops the build-time
  packages behind two advisories: postcss-selector-parser
  ([GHSA-rj75-hqrm-r3gf](https://github.com/advisories/GHSA-rj75-hqrm-r3gf))
  and braces through chokidar and micromatch
  ([GHSA-vfj7-8cjw-p6xm](https://github.com/advisories/GHSA-vfj7-8cjw-p6xm),
  no patched release). Both only read Horde's own source at build time.

## [1.0.0] - 2026-10-17

This section summarizes the architecture and operations overhaul at a high
level. Detailed per-area entries are added by the maintainer at release time.

### Upgrade notes

- **The bgutil POT sidecar is now 2.0.2**, which fixes a remote code execution
  flaw ([GHSA-qpv9-8xfj-xx9m](https://github.com/Brainicism/bgutil-ytdlp-pot-provider/security/advisories/GHSA-qpv9-8xfj-xx9m)).
  `docker compose pull && docker compose up -d` picks it up. The bundled
  Compose setup needs no other change. If you run the provider natively on
  another machine (a custom `YTDLP_POT_BASE_URL`), it now binds to localhost by
  default: start it with `--host 0.0.0.0` so Horde can reach it.
- **Behind a reverse proxy or tunnel, list the public hostname in
  `HORDE_ALLOWED_HOSTS`.** Horde now only answers LAN-style `Host` names
  (`localhost`, private and Tailscale addresses, single-word names, `*.local`,
  `*.lan`, `*.home.arpa`, `*.internal`, `*.ts.net`). A name such as
  `horde.example.com` gets HTTP 400 `host_not_allowed` in the browser until you
  add it, for example `HORDE_ALLOWED_HOSTS=horde.example.com` in `.env`. With
  `HORDE_TRUST_PROXY=1` and no allowed hosts, Horde logs a warning at startup.
  See [docs/ops/security.md](docs/ops/security.md).
- **Scripts and direct API callers need a session and a header.** Every `/api`
  call now requires a signed-in session (the `horde_session` cookie from
  `POST /api/auth/login`), and every `POST`, `PUT`, `PATCH` and `DELETE` must send
  `X-Horde-Request: 1`. Anonymous calls get 401 `auth_required`; a missing header
  gets 403. Only `GET /api/ping`, `GET /api/ready`, `GET /api/auth/state` and
  `GET /api/health` (a bare status for anonymous callers, the full payload when
  signed in) stay open, plus the sign-in and first-run setup calls. See [docs/ops/authentication.md](docs/ops/authentication.md).

- **Horde now has accounts.** The first visit after upgrading asks you to create
  the administrator account; until you do, nothing else can be used. Your
  existing watch history, continue-watching positions, saved look and layout and
  AI chat history move to that account (the other server settings are
  unchanged). Add everyone else under *Settings → Users*; each person then has
  their own history, chats and preferences, while the library, playlists, tags,
  notes, AI summaries and downloads stay shared. Members can be given
  permissions (delete videos, download, save for offline, edit details, manage
  playlists, use AI); by default only admins can delete. Lost the password:
  `docker exec -it horde python -m app.cli reset-password <user>`. Behind an
  authenticating reverse proxy see `HORDE_AUTH_DISABLED` in
  [docs/ops/authentication.md](docs/ops/authentication.md). Migrations `0003_auth`
  and `0004_permissions_chat` run automatically (a database backup is taken
  first); they cannot be reversed, so keep that backup if you may roll back. The
  legacy `videos.last_position_sec` / `last_watched_at` columns remain in the
  database, unused, until a later cleanup.

- **`update.sh` now follows releases, not `main`.** It installs the newest stable
  `vX.Y.Z` tag on a local `horde-release` branch (until the first release exists
  it follows `main` as before). To keep tracking `main` set
  `HORDE_UPDATE_CHANNEL=main` in `.env`; `prerelease` also accepts `-rc` tags. An
  install that is ahead of the latest release is not downgraded unless you set
  `HORDE_ALLOW_DOWNGRADE=1`.
- **`PUID=0` / `PGID=0` no longer start.** The container now refuses to run the
  app as root. Set `PUID`/`PGID` to the owner of your media dataset, or set
  `HORDE_ALLOW_ROOT=1` in `.env` if you really want the old behaviour.
- `DATA_PATH` must be on a local disk (SQLite WAL is unsafe on SMB/NFS).
- A checkout that follows `main` bakes a `git describe` version such as
  `1.2.0-5-gabc1234`; the in-app update check then only reports **new releases**,
  not every new commit on `main`.

- **API changes for anything calling the HTTP API directly** (the web UI is
  already updated): `GET /api/videos`, `GET /api/review` and
  `GET /api/review/groups` return `{items, next_cursor, total?}` pages instead of
  a bare list, and every error body is `{detail, code, ...}` with `detail` always a
  string (duplicate-download and link-reading errors no longer nest an object in
  `detail`; read `code` and `extra.error_kind`). See
  [docs/architecture/api-overview.md](docs/architecture/api-overview.md).

### Added

- Followed channels and live streams. Users follow channels automatically
  when a download they queued finishes, or by hand, including channels with no
  videos on the server. A quiet **Live** list in the sidebar shows followed
  channels that are live, with title and game. Live streams play through a
  server-side HLS proxy that refreshes YouTube's URLs on its own, with
  scrub-back up to `HORDE_LIVE_DVR_HOURS` (default 4). Per-user toggle under
  **Settings → Library → Show live streams**; `HORDE_LIVE_POLL_SEC=0` turns
  the server's live checks off. Migration `0007_channel_follows`. See
  [docs/design/live-streams.md](docs/design/live-streams.md).
- Accounts: sign-in, an admin plus members with per-account permissions, per-user
  watch history, AI chat and UI preferences, signed media URLs for Chromecast and
  AirPlay, and a recovery CLI (`python -m app.cli`).
- Versioned releases: tagging `vX.Y.Z` publishes multi-arch (amd64, arm64)
  images to `ghcr.io/jm-connell/horde` and creates a GitHub Release.
- Optional use of the published image instead of building from source
  (`HORDE_IMAGE`).
- `update.sh` takes a verified SQLite backup before every update, tags images by
  commit, and rolls back automatically when the new version is not healthy;
  `update.sh --rollback` does it on demand.
- Container healthcheck, `no-new-privileges`, a process limit, an optional memory
  limit, and a refusal to run as root unless `HORDE_ALLOW_ROOT=1`.
- Opt-in runtime yt-dlp updater (`YTDLP_AUTO_UPDATE=1`).
- Build identity in `/app/BUILD_INFO` and OCI labels (version, commit, ffmpeg).
- CI: image smoke test, security scanning (pip-audit, npm audit, Trivy,
  gitleaks), Dependabot and a daily yt-dlp bump pull request.
- Tests: a Playwright check loads every custom CSS sanitizer vector and 3000
  generated inputs, cleaned by both the web app's and the server's sanitizer,
  in Chromium and fails if any of them makes the browser contact another host
  (`frontend/e2e/custom-css-network.spec.ts`).
- Streamed (not downloaded) videos get the AI panel (summary, chat, AI
  chapters) and related videos that mix library and indexed-channel videos,
  marked downloaded or not. Their AI results are saved, move onto the video when
  it is downloaded, and are deleted after `HORDE_STREAM_AI_RETENTION_DAYS`
  (default 30) days unopened.

### Changed

- The playback compatibility panel (Settings → Library) is for administrators
  only. Members could see and click it, but the server kept the server-wide
  codec anyway; now the panel is hidden from them, the API answers a member's
  change to `download_video_codec` or `compat_copy_resolution` with 403
  `admin_required` (echoing the current value is still accepted), and
  `GET /api/compat/summary` requires an administrator.
- Members no longer see server-wide controls they cannot use: progress expiry
  and the metadata and catalog section (Settings → Library), background and
  font uploads, deletes and palette extraction (Settings → Appearance), the
  download queue's Pause all / Resume all, the bulk metadata resync and the
  AI category refresh. The download preferences need the `download`
  permission, and the bulk bar's playlist, note and save-for-offline actions
  follow their permissions. `GET /api/settings` gives members the defaults of
  the catalog and metadata-interval fields, and the metadata resync progress
  (`GET /api/videos/refresh-metadata/status`) requires an administrator. See
  "What members can and can't change" in docs/ops/authentication.md.
- Reproducible builds: pinned base images (version and digest), `npm ci`, Node 22
  everywhere, a hash-checked `backend/requirements.lock`, pinned docs toolchain.
- The ffmpeg flavor is an explicit build argument (`FFMPEG_FLAVOR=jellyfin|debian`);
  the build fails instead of silently falling back to Debian ffmpeg.
- The in-app update check follows GitHub releases and ignores bot and docs-only
  commits, so installs no longer report an update every day.
- Clone statistics are kept on a separate `stats` branch instead of `main`.
- `update.sh` uses fetch and fast-forward only; it no longer stashes or merges.
- Backend dependency upgrades (FastAPI 0.143, Starlette 1.8, uvicorn 0.54,
  python-multipart 0.0.32) and frontend toolchain upgrades (Vite 8, Vitest 5).

### Fixed

- Watching on a Chromecast now saves your progress as it plays; before, it was
  only saved when the cast session ended, so other devices resumed from where
  casting started.
- Resume points follow your account across devices more closely: a paused
  player catches up with progress you made on another device when its tab or
  window comes back to the front, and expanding the mini-player no longer jumps
  back to the position saved a few seconds earlier.
- A playing video no longer jumps back a few seconds every time its details
  refresh (while subtitles, a summary, sprites or chapters are still being
  made): the refreshed copy carried the position saved a moment earlier, and
  the player sought back to it.
- Pausing, seeking, hiding the tab or closing the page now saves where you
  stopped. Saves were throttled to one every 5 seconds with nothing sent at the
  end of the window, so another device could resume up to 5 seconds early, or
  from an older place after a seek.
- Videos saved for offline viewing resume per account. A shared device used to
  keep one position per saved video, so it resumed wherever whoever played it
  last had stopped, and could ignore newer progress made on another device.
  Each account now has its own place in a saved video on the device; online the
  server's position (or a newer one this device could not send yet) wins. The
  old device-wide position has no owner and is dropped on upgrade.
- Watch progress queued on a device while the server was unreachable no longer
  rewinds a video you have since watched further on another device: the save
  carries the time it was made (`watched_at` on `PATCH /api/videos/{id}/progress`)
  and the server keeps whichever position is newer.
- A member promoted to administrator (or an admin demoted) in another browser
  now gets the new view in place: the page re-reads its data for the new role
  instead of showing the trimmed member copy of the settings (a promoted admin
  could see an empty Ollama address and save over the real one), an
  admin-only tab that is no longer allowed closes, and a refused request
  re-checks the account at once.
- `docker-compose.yml` now passes every runtime setting `.env.example` documents
  into the container (the proxy and sign-in switches, `OPENROUTER_API_KEY`, the
  yt-dlp queue limits and `HORDE_TEMP_SWEEP_HOURS` were silently ignored); a test
  keeps the two in step.
- Rolling back to the pre-accounts release and upgrading again no longer leaves
  stray rows: every start checks foreign keys and repairs rows an older version
  orphaned (it deleted with foreign key enforcement off), drops the legacy
  `video_ai_chat` table it recreates, and the tag list only shows tags of
  existing videos. Migration `0006_video_tags_delete` adds a trigger that
  clears a deleted video's tags on any connection.
- That repair now backs the database up first
  (`DATA_DIR/backups/horde-pre-integrity-repair-*.db`) when the database is
  already at the latest schema and there is something to repair; before, only a
  pending migration took a copy. A clean start still writes nothing, and the
  five newest migration copies are kept by age rather than by name.
- Custom CSS saved before the sanitizer existed is now cleaned too: once at
  startup in `app_settings.json` (only rewritten when something changes) and
  when the first administrator adopts the old look, so an `@import` or remote
  `url()` from an old install is never applied.
- Security: the custom CSS sanitizer now reads `url(...)` the way browsers do.
  A quote, apostrophe or `/*` inside an unquoted `url()`, a carriage return or
  form feed inside a string, or a `var()`/`attr()` inside `image-set()` could
  hide a remote URL from it, so a saved stylesheet could still load
  `https://...` resources. Malformed `url()` values are now replaced by `none`.
- Security: sanitizing custom CSS twice now gives the same result as once.
  Removing an `@import` could join the text on either side into a new `url()`
  (`u@import "x";rl(https://...)` became `url(https://...)`), which the app
  then applied because it sanitizes only once when it starts. The removed rule
  now leaves an empty comment `/**/` where the two sides would otherwise merge.
- The startup clean-up of stored custom CSS no longer copies the old CSS into
  `app_settings.json.bak`, and cleans a `.bak` an earlier start left behind, so
  restoring a corrupt settings file from its backup cannot bring the CSS back.
- Unknown API paths spelled with a doubled slash or another case (`//api/x`,
  `/API/x`) now get the JSON 404 instead of the web app's page.
- The bare `/api` path, also when percent-encoded (`/%61pi`), now reaches the
  server's JSON 404 instead of the offline app shell.
- Progress saved offline is no longer recorded under the wrong account when
  another tab signs someone else in during the sync: the signed-in account is
  checked before every save is sent, the sync stops when it changes, and the
  new account's saves are then synced without waiting for the next trigger.
- One offline progress save that the server keeps rejecting no longer blocks the
  ones queued after it. A deleted video (404) or a save the server refuses
  (422) is dropped; a server error (5xx) keeps that save and carries on; a
  sign-in problem (401, 403) or no connection still stops the sync.
- Metadata sync logs one warning line per video when the source is unreachable
  (no network, proxy down) instead of a full traceback; the traceback is logged
  at DEBUG.
- Members no longer see the AI setup in `GET /api/ai/status` (provider type,
  schedule, workload profile, GPU tier and source, OpenRouter reachability) or
  the `openrouter` block of `GET /api/health`.
- Members no longer see server internals elsewhere either: video reads replace
  the raw embedding and H.264-copy errors (which quoted the provider URL or a
  file path) with a generic message and drop the summary model and cost;
  `GET /api/system/activity` drops each task's engine, detail and error;
  `GET /api/system/stats` drops the GPU name, VRAM and ffmpeg path; and
  `GET /api/health` drops the PO token provider address and the text, target and
  URL of the last failed YouTube extract. Administrators still get everything.
- Members no longer see more server internals: `GET /api/health` replaces the
  `storage_warning` (which named the data directory and its mount point) with a
  generic warning, `GET /api/channels/catalog/status` replaces a catalog's raw
  yt-dlp `last_error` with "Indexing failed", and a channel feed that cannot
  load answers every caller with a fixed message and the code
  `channel_feed_unavailable` instead of quoting the exception (the full error is
  logged). Administrators still see the catalog and storage text.
- The start-up integrity repair only backs up the database when it can repair
  something (an orphan under `ON DELETE CASCADE` or `SET NULL`, or the legacy
  table). A violation it leaves alone no longer writes a backup on every start
  and rotates the real pre-migration backups out.
- A search sorted by last watched now reflects what you just watched; that sort
  is no longer served from the two-minute ranking cache.
- `scripts/check.sh` and CI fail when `backend/requirements.lock` (what the
  image installs) no longer satisfies `backend/requirements.txt`, so a
  dependency bump cannot pass review without a regenerated lock.
- Known advisories in FastAPI/Starlette/python-multipart and in the frontend
  build toolchain.
- Documentation now states that `DATA_PATH` must be a local disk (SQLite WAL is
  unsafe on SMB/NFS) and warns about the TrueNAS example paths on other hosts.

### Removed

- The committed `backend/static` build output and the empty root
  `package-lock.json`.

[Unreleased]: https://github.com/jm-connell/horde/compare/v1.6.1...main
[1.6.1]: https://github.com/jm-connell/horde/compare/v1.6.0...v1.6.1
[1.6.0]: https://github.com/jm-connell/horde/compare/v1.5.2...v1.6.0
[1.5.2]: https://github.com/jm-connell/horde/compare/v1.5.1...v1.5.2
[1.5.1]: https://github.com/jm-connell/horde/compare/v1.5.0...v1.5.1
[1.5.0]: https://github.com/jm-connell/horde/compare/v1.4.2...v1.5.0
[1.4.2]: https://github.com/jm-connell/horde/compare/v1.4.1...v1.4.2
[1.4.1]: https://github.com/jm-connell/horde/compare/v1.4.0...v1.4.1
[1.4.0]: https://github.com/jm-connell/horde/compare/v1.3.1...v1.4.0
[1.3.1]: https://github.com/jm-connell/horde/compare/v1.2.2...v1.3.1
[1.2.2]: https://github.com/jm-connell/horde/compare/v1.2.1...v1.2.2
[1.2.1]: https://github.com/jm-connell/horde/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/jm-connell/horde/compare/v1.1.1...v1.2.0
[1.1.1]: https://github.com/jm-connell/horde/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/jm-connell/horde/compare/v1.0.3...v1.1.0
[1.0.3]: https://github.com/jm-connell/horde/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/jm-connell/horde/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/jm-connell/horde/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/jm-connell/horde/commits/v1.0.0
