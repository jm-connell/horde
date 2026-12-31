# Ask

**Ask** is the chat you open from the button in the top bar, on every page. It opens as a panel docked at the bottom right that you can drag and resize (in the installed app on a phone, it is the **Ask** tab). It answers from one of three places:

- **Horde**: how to use, set up or fix Horde, its settings, and your own downloads, library and playlists. What it can do there is in [AI features](ai-features.md#ask).
- **A video**: what one video covers, what was said in it and what viewers commented ([below](#asking-about-a-video)).
- **Channels**: what YouTube channels said in their videos, with a numbered reference to the moment for every point.

You don't choose where an answer comes from: each question goes where it fits ([below](#asking-a-channel)), and each answer is labelled with where it came from (**HORDE**, the video, the channel). When Ask is focused on something, a chip beside the title says so (**Ask · Cedar Notes ×**, **Ask · Northwind ×**); **×** goes back to asking about anything. The question box hints at where a question will go (*Ask this video or Horde…*).

If an answer came from the wrong place, the links under it ask the same question again from somewhere else: **Ask Horde instead**, **Ask “\<video\>” instead** (the watch page's video, or the one playing), **Ask \<channel\> instead** (the page's channel). Asking a video or channel this way also focuses the chat on it.

For channels, Horde fetches the captions of every upload of a channel (not the videos), indexes what was said, and then:

- the **search bar** finds it: a search on the home page adds a **Said in videos** section with every passage that mentions your words, grouped by video, each with a link that opens the video at that moment;
- **Ask** answers questions about it, such as *"What does The Car Care Nut say about the 2004 4Runner?"*, from those passages only, with a numbered reference for every point.

## Turning Ask on for a channel

Open **Settings → Library → Channels Ask can answer from** and press **Add channel**, or open a channel's settings (the gear on its page) and use the **Ask** section. Paste the channel's link or its `@handle` and press **Look up**: Horde shows the channel's name and how many videos it has. If the channel has past live streams you can also index them; it is off by default, because streams are long and often off-topic.

Turning Ask on for a channel also subscribes you to it (if you may manage subscriptions and have not unsubscribed from it before), so it is on your **Subscriptions** page and its new uploads reach Recommended, even when you have downloaded nothing from it.

Subscribing to a channel turns Ask on for it too, whatever its size (the **Index for Ask and search** switch on the Subscriptions page leaves it off). Channels subscribed to before Horde did this are added once, the first time it starts after the update.

When the last person who subscribes to a channel unsubscribes, Ask pauses it: no more captions are read, and what is indexed still answers. It goes on when somebody subscribes again, or with **Resume** in the list. A channel somebody turned Ask on for by hand is not paused.

### How much of a channel is indexed

Ask indexes a channel's newest videos up to a limit: 500 unless an administrator changed **Videos indexed per channel** in Settings → Library → Ask. The channel's page shows the count against everything the channel has uploaded, for example **500 of 2,310 indexed**. Click it (or open the channel's settings) to change **Newest videos to index** for that channel, or, as an administrator, for every channel. Raising a limit fetches the older videos; lowering it deletes them from Ask, after a confirm. A channel that already had more than 500 videos indexed when this arrived keeps them: its count became its own limit.

Indexing runs in the background and can take hours: Horde fetches about four videos' captions a minute, waits when YouTube rate-limits it, and always lets your own library's caption fetches go first. The newest uploads are indexed first, so Ask is useful long before it finishes. New uploads are picked up once a day. Videos you have downloaded use their caption file, with no request to YouTube.

It runs without AI too, because the search bar uses the captions. There is no switch for it on the settings page: an administrator who wants it off asks Ask (*"stop reading captions in the background"*) and presses **Apply**. That stops it for every channel and keeps what is indexed; Settings → Library → Ask then says so, with a button to turn it on again. **Pause** on a channel stops that one alone.

That section shows each channel's progress: videos indexed, videos without captions (Ask cannot use those) and videos it could not fetch (members-only, removed). **Pause** stops fetching; **Turn off** deletes everything indexed for the channel.

Only the administrator, and members given **Manage channel indexing** (Account → Users), see that section and add or remove channels. Everyone can search and, with the **Use AI** permission, ask.

## Asking a channel

Dock Ask at the side with the expand button (⤢) in its header to keep it open beside what you are watching or browsing. A question goes to a channel when it **names** it: *"What does Linus Tech Tips say about…"*, *"@TheCarCareNut on…"*, *"does carcarenut recommend…"*. Name two channels to compare them, or ask about *"all my channels"*. In a question about what a channel says, its initials work too (*"what does LTT say about…"*). A question that names no channel is answered from Horde.

A question that names no channel still reaches the channels that cover it: *"How much protein should I eat to build muscle?"* goes to a fitness channel you indexed, *"What's the latest on …?"* to a news channel. Ask checks which channels' videos would answer it and uses those (one or two); general questions, chit-chat and anything about Horde stay with Horde. The answer names its channels, and **Ask Horde instead** under it asks Horde.

Horde knows which channels Ask can answer from: ask *"which channels are indexed?"* or *"is LTT indexed?"* and it lists each channel's progress. If you ask what a channel says and it is not indexed (or not ready yet), Horde says so and where to index it; with **Use my data** on, it also lists that channel's videos in your library; on one's watch page, Ask answers from that video.

If an answer about Horde comes from a channel you named (*"how do I stop indexing The Car Care Nut?"*), **Ask Horde instead** under it fixes that. **New chat** starts on what the chat was focused on, and that is kept while the browser tab is open.

On a channel's page, Ask already knows the channel: the question box reads *Ask \<channel\> or Horde…*, and a question that names no channel is answered from the channel unless it is about Horde itself, such as its settings, downloads or playlists. On one of its videos, the video comes first ([below](#asking-about-a-video)); a question about the whole channel (*"has he covered this in other videos?"*) goes to the channel, with the video you are watching first. **Ask \<channel\>** on a channel's page opens a new conversation about that channel. Once an answer comes from a channel, the chip shows it and follow-up questions stay on it without naming it again.

Answers come only from what the channels said. When the indexed videos do not cover the question, the answer says so. When several channels cover it, the answer says where they agree and where they disagree, and when a channel changed its mind over the years, it says that too.

### References

Every statement about what a channel said ends with a small number. Hover it to see the video and time; click it to open the video at that moment (your downloaded copy if you have one, otherwise the stream). Below the answer, **N references** unfolds the numbered list, which gives the channel, the video's title and year, the timestamp, and the caption line said there, so you can check the claim without opening anything.

The model never writes times itself. It only cites passages; Horde then finds the caption line within the passage that matches the sentence citing it and links a couple of seconds before it. A reference may still land a few seconds off when a point is spread over a minute of talking, and captions generated by YouTube misspell names, so treat the quoted line as the place to start watching.

## Asking about a video

Open **Ask** on a watch page and a question goes to that video (the question box reads *Ask this video or Horde…*): it is answered from the video's title, description and captions (the passages that match, once it has embeddings) and its saved [comments](comments.md), so you can ask what it covers, what someone said in it or how viewers took it. A streamed video works the same way from its details and English captions, fetched the first time you ask. Ask still sends a question elsewhere when that fits better, without you switching:

- naming Horde, or about your own library, downloads, history or playlists (*"what should I watch next?"*): Horde;
- about Horde's features, such as its theme, downloads or storage (*"how do I change the theme?"*), or asking it to change one (*"make subtitles bigger"*, *"turn off autoplay"*, *"switch to dark mode"*): Horde, unless the question is about someone or something in the video (*"what backup tool does he use?"* stays on the video). Once Ask is focused on the video (from **Ask “\<video\>” instead**), only a how-to or an instruction (*"how do I…"*, *"can I…"*, *"turn off…"*) leaves it this way;
- naming a channel, or *"all my channels"*: those channels;
- about the video's whole channel, when Ask indexes it (*"what does this channel say about…"*, *"in his other videos"*): that channel.

Each answer's byline says where it came from, and a video Ask is focused on stays the focus, in History too. A conversation about a video is titled with it. Answers about a video come from text anyone can write (its description, captions, comments), so like answers from channels they offer no setting changes, downloads or CSS, only text and links. While a video plays in the mini player on another page, questions do not go to it on their own, so a general question does not land on a video by accident; **Ask “\<video\>” instead** under an answer sends it there.

This needs **AI video chat** on (Settings → AI → Features); with it off, video questions are answered from Horde. Answers use the **Assistant model**, like the rest of Ask. Chats you had with a video before this moved into Ask are in **History**, one conversation per video, and can be continued.

## Conversations

Conversations are saved on the server for your account (nobody else sees them). **History** in Ask lists them, whether they were answered from Horde, a video or channels; **New chat** starts another.

## What it needs

| Part | Needs |
|------|-------|
| Indexing and **Said in videos** in search results | Nothing beyond Horde: no AI provider |
| Asking a channel | An AI model (Settings → AI). It uses the **Assistant model** when one is set; a stronger model answers noticeably better here, and Settings → AI → Models → **Assistant model (Ask)** swaps it without touching the model summaries and tags use |
| Finding passages by meaning, not just words | An embedding model; without one Ask searches by keyword (and by the spellings the chat model suggests) |

Small local models (around 3B) are told to compare at most two channels and get fewer passages; a 14B model or a cloud model gives noticeably better answers and follows the citation rules more reliably.

## Privacy and disk space

- To keep sponsor reads out of answers, Horde asks [SponsorBlock](https://sponsor.ajay.app) for each indexed video's ad segments, sending only the video's public YouTube id. This is the server's request and is separate from your player's SponsorBlock setting. An administrator can turn it off with `HORDE_ASK_SPONSORBLOCK=0`; answers then rely on the model spotting ads by itself.
- With a **cloud embedding provider**, every caption passage is sent to it for embedding. With a **cloud chat model**, each question's passages are sent with it. Local providers keep everything on your network.
- A channel of 500 videos of about 25 minutes takes about 45 MB in Horde's database, and the nightly and pre-update backups copy the database, so count on about half a gigabyte of disk per channel. Turning a channel off frees the space for new data but does not shrink the database file.

How it works: [Channel knowledge](../design/channel-knowledge.md), [ADR 0022](../adr/0022-ask-channel-knowledge.md) and [ADR 0028](../adr/0028-one-ask.md).
