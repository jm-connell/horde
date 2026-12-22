# 0060: A related list has three parts, so that it is not one channel deep

Status: Accepted (supersedes [0043](0043-related-lists-adapt-to-the-topic.md))

## Context

[0041](0041-related-lists-keep-other-interests.md) and [0043](0043-related-lists-adapt-to-the-topic.md) gave some places of a related list to the viewer's other interests, so that it was not one topic deep. On a real library it was still one *channel* deep. Under a video of a Counter-Strike streamer of whom the viewer had watched parts of two videos, 18 of 24 related videos were that streamer's, although the viewer follows several other channels about the game. YouTube's own list beside a video of the same streamer, for the same person, had 1 of 40 from the channel, 8 about the game from other channels and 31 about their other interests.

Both records were tested with made-up vectors in which a topic and a channel were the same thing, so neither could show it. There were three causes:

- **An upload's text is mostly its channel's.** A listed video is embedded as its title and description, and a channel puts the same links and thanks under every upload. The nearest 157 videos to the playing one were its channel's; the 158th was the first from another Counter-Strike channel. For four other videos of other channels the first came 5th, 8th, 10th and 58th.
- **"On the topic" was measured against the ten nearest videos**, which were the channel's. The same game on other channels fell below that cut, so the few that were listed came in as another interest.
- **Nothing asked how much the viewer watches the channel.**

Leaving the channel's own videos out of the ranking is not enough. By its whole text, a channel about scams with a similar block of links had 127 videos close to the playing one (a cosine of 0.35 and up), and a tournament's highlights channel had 30.

Ways that were weighed:

- **Limit the channel and fill up with the next nearest videos.** Those are the scams.
- **Keep 0043's scale and leave the channel out of it.** Between "unrelated" and "as close as the nearest ten" there is no right place for the cut: when nobody else covers a topic, the nearest unrelated videos would pass for it. [0059](0059-interests-are-groups-that-share-a-subject.md) found the same for categories.
- **Describe the video by its title and its description without the lines with links.** What is left of many descriptions is "thanks for watching, like and subscribe", which is close to every channel that says so. On six videos tried, the title alone did better on three, as well on two and worse on one.
- **Leave the lines a channel repeats out of what is embedded.** The cleanest vectors, for search and categories too, but every listed video would have to be embedded again, and it is not enough alone: by title, 22 of the 24 nearest are still the channel's. It can follow.

## Decision

All in `services/discovery/related_mix.py`, for streams and library videos.

- **Three parts that do not compete on closeness.** *Own*: the channel's other videos, closest first. *Topic*: other channels' videos on the video's topic. *Others*: the viewer's Recommended picks about something else, chosen as in 0043 (never the video's channel, nearby interests first, every interest a turn, downloaded ones only under a library video). An interest's best picks change places from video to video, six at a time (`other_interests.VARIED`): in one order for every video, the same six were in 6 to 9 of 16 lists each.
- **An interest is what a pick was found for** (`Feed.found_for`): an interest from a while back, one the viewer typed in, or a single watch that belongs to none. Only then is it the recent interest the pick fits best, which every pick has however badly it fits, and only then its channel. The viewer knows none of the channels that cover an older interest, and there can be many. With a turn for each channel, one such interest, covered by some fifty, had all ten places for something else under several videos on a real library.
- **An interest with fewer than six picks sits out some of its turns** (`other_interests.VARIED`), as many in six as it is short of. A channel with one new upload is an interest with one pick: with a turn in every list, one upload was under 40 of 84 videos. Picks close to the video do not wait.
- **The channel's part follows how much the viewer watches it** (`Shares.own`): of the places about the video, a quarter for a channel they hardly watch, three quarters for the one they watch most. How much is measured next to the channel they watch most, or next to five watches when that is more, so one watch in a short history is no habit (`relevance.channel_habits`; a watch counts half after 120 days). Following a channel does not count: people follow channels they seldom watch. A channel is known by its name or its URL; videos without a channel are not one channel.
- **The others' part follows the viewer's algorithm, and is larger than it was** (`Tuning.related_other_share`: 0.3 to 0.6; Balanced 0.47, Familiar 0.37, Explorer 0.58). It no longer depends on how crowded the topic is: a thin topic runs out by itself, and a part that runs out leaves its places to the other two.
- **The topic is measured without what all videos share** (`closeness`, 0059), so a cut is a plain number and not a place on a scale: 0.15 and up is on the topic. That is lower than for a category (0.35), because one video says less about a subject than the centre of several watches.
- **The cuts move down when Horde knows few subjects.** The topic is then itself a good part of what all videos share, and is taken off with it. Unrelated videos show by how much: in a varied library their bottom tenth is at -0.12, and the cuts go down as far as that does (`UNRELATED`). On the vectors recorded for the evals ([0052](0052-every-ai-feature-is-evaluated.md)), this keeps about half of the videos on one subject from another channel, whether the library is about seven subjects or two, and lets in 1 in 100 on another subject. A cut that stays at 0.15 keeps 44% with seven and 14% with two. 0043's cut kept two thirds and let in 1 in 9; there are far more candidates than places, so the strays matter more than the misses.
- **What a video is about comes from two of its texts, and a video on its topic must fit both** (`About`: 0.15 from the mean of the two, and 0.05 from each). The whole text alone lets in the scams, and a title alone ("It's finally happening") every other title like it. For a stream the second text is its title, embedded when it is opened, by accounts that may use AI (the whole text too when it is not stored: the channel is not listed). For a library video it is its captions, which are stored: the list must open without a network.
- **A busy AI server holds up one list, not every list** (`topics.vectors_within`). One request at a time, waited for three seconds. A late one goes on by itself, since a local server may be loading its model, and is kept for the next time; until it is back nobody waits and the stored vector does.
- **Channels take turns within the topic** (`channel_turns`): each place a channel has had takes 0.03 off the closeness of its next video.
- **A found video whose channel is not known is left out.** It may be another of the playing video's channel, or of one the viewer blocked. There should be few: YouTube's up next cards stopped linking a channel's name in December 2026, and until Horde read it from the avatar, every video found there was one.
- **One layout** (`arrange`): each place goes to the part that is owed most, so every page is a slice of one sequence. The channel's closest video is first, the first three places are about the video (what autoplay plays next), and other interests come more often further down, with the rise 0043 has.
- **A list does not end early.** Own and topic come first from what Recommended may show the viewer (`Feed.pool`), then from what it leaves out because they watched it or by their algorithm's sources, lengths and ages (`Feed.rest`), never from what they blocked. When the topic and the other interests have both run out, other channels' nearest videos stand in for them at the topic's share, so the channel does not get all that is left: a new user, or a library about one thing, in which nothing stands out as the topic.
- **With too few vectors to measure by** (a new install) the closest videos come first and nothing is mixed in. Without AI a library video's topic is the videos that share its tags, and a stream has no topic part.

## Consequences

- On a real library (16,500 listed videos of 40 channels), the first 24 videos under ten streams had 4 to 6 of the stream's channel where they had 7 to 18, and 11 of the channel watched most. Under 84 videos (ones watched lately and random ones of every channel) no older interest had more than one place for something else, and no such pick was under more than 24.
- Of 24 places on Balanced, own / topic / others: 4 or 5 / 9 or 10 / 10 for a channel hardly watched, 11 / 3 / 10 for the one watched most, 7 / 0 / 17 when no other channel covers the topic, 7 / 17 / 0 without a watch history.
- About half of a list on Balanced is about the video. That is less than under 0043 and still much more than YouTube shows.
- Two picks about something else can sit next to each other, which 0043 did not allow.
- Autoplay leaves the channel sooner, usually for another channel on the topic.
- A video whose title says little has few videos on its topic, and more of the viewer's interests.
- Opening a stream costs one embedding request for a few words, the first time. Before, only a stream of a channel that is not listed did; that is two now.
- Where only the whole text is known, a channel with similar links can pass for the topic: streams of an account without *Use AI*, and library videos without captions.
- A stream's list no longer reads and compares every stored vector one at a time: with 8,000 listed videos it takes 0.12 s instead of 1.1 s. A list asks a few times whether the vectors in memory are still those in the database, and that looks at the rows' ids alone: a column behind the vectors is read through them, which was most of the 2.6 s a list took on that library. Whoever stores a vector says so (`VectorStore.changed`).
- A restricted member's stream list judges a downloaded video by its channel's URL, as the library does. It went by the name alone, which another channel can share.
- The numbers were set on `text-embedding-3-small`. The scale is the one 0059 found to read alike on four other models, where unrelated videos spread wider, so more loosely related videos would count as on the topic there. They come last in their part.
- The evals' related score (`library.related_videos` without a viewer) measures the ranking a list is laid out from, not the list.
