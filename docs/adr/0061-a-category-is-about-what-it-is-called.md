# 0061: A category lists what it is called, not whatever is like the videos it was made from

Status: Accepted (amends [0044](0044-personal-categories.md) and [0059](0059-interests-are-groups-that-share-a-subject.md))

## Context

A category is a group of watches that are close to each other, named by the chat model ([0059](0059-interests-are-groups-that-share-a-subject.md)), and it listed the videos near the centre of those watches. The name was only a label. On a real library one category, named for a game that a streamer plays, listed nearly anything by that streamer: of 267 close matches 14 said the game's name in their title, the first 48 came from 4 channels, all known, and none from anyone else who plays it. Another category had one channel in all of its first 48.

Three causes:

- **Videos are alike because of who made them.** An upload's text is mostly its channel's ([0060](0060-related-lists-are-not-one-channel-deep.md)). The category was made of 15 watches of one streamer, who does many things. 8 were about the game, the other 7 about two other subjects, and those counted for more because they were newer. 0059 was tested on histories in which a channel had one subject, so a group of one channel was always about something.
- **Nothing compared a video with the name.** Another creator's video on the subject is little like that streamer's (0.2 to 0.35 from the centre, against 0.55 to 0.75 for whatever the streamer uploads), so it was loose or not listed.
- **Plenty from one channel counted as plenty that is familiar**, so the category gave the fewest places to new channels.

What a category is called tells its videos apart. The name and searches the chat model wrote, embedded as one short text, were 0.26 to 0.44 from the 8 watches on the game and 0.13 or less from the other 7. Over the 8,000 candidates that have a vector, 86 in 100 of those at 0.2 or more had the subject's words in their title, and 99 in 100 of the others were under 0.21. The four other categories on that library read the same, and so do the searches of the evals' golden set (0.2 to 0.46 for videos on a broad subject, 95 in 100 others under 0.13).

Ways that were weighed:

- **Group watches by subject instead of by channel** (by their titles alone, or with the channel's own direction taken off). A title says little about many videos, and taking off the channel's direction takes the subject off a channel that has one. It would also change For you, and every stored category.
- **Ask the chat model which watches fit the name.** One more list for it to get wrong, and it says nothing about the candidates.
- **The name alone, without the searches.** It is less sure of what it means: a game's name is also its sequel's. 20 of the first 48 were about something else, 4 to 6 with the searches.
- **A video must be close to the name by itself, or to most of the name and searches one by one,** against stray words. Titles of matches seldom say their game, and under some wordings a category of matches had 15 to 17 channels in its first 48 instead of 21.
- **The name counted as much as the searches,** so that narrow searches sway a category less. It does, and the first 48 of the category above had 31 titles that name the subject instead of 38.
- **The subject alone, without the watches.** The categories that were good changed most: new channels with the plainest titles took the top from the ones the user watches.

## Decision

- **A video is listed only when it is about the subject** (`category_feed._fits`): 0.2 or more from the category's name and searches (`category_store.ON_SUBJECT`), or half as close as the category's own watches are when that is less (`OF_THE_WATCHES`; a few words may be further from every video on another embed model), and loosely like the watches (0.2, 0059's bar for a loose match). At 0.05, one stray word of a search was enough: with "greatest of all time" in its searches, a category about a game listed other sports' videos on their greatest players. They were 0.03 to 0.13 from the category's name and 0.12 to 0.24 from its watches, where 95 in 100 videos on its subject were at 0.16 and 0.2 or more. What else the watches' channel makes is not listed further down either.
- **How well it fits is its closeness to the subject, counted twice, and to the watches, once.** On this scale it is a close match from 0.25, and from 0.6 of the way to the nearest videos: the best one of each of the ten nearest channels (`category_feed._nearest`). The ten nearest videos can all be one channel's. The searches are written anew every few hours, and when they named one tournament, a category of matches had 10 channels in its first 48 where it had 25 the hour before. The rest on the subject are "Further afield". Age, the best category and the order within the list work as before.
- **Watches that are not about the name do not count** (`category_store._about_its_name`): the category's centre, weight, age and seeds come from the watches that are (at the same 0.2, or half as close as the three that are most about it), when at least three are. The group itself keeps them all, for For you and for what is looked up on YouTube.
- **One channel counts for at most six videos in how much of a category is familiar** (`PER_CHANNEL`), so a category the user knows from one or two channels shows more new ones: up to every other card.
- **A channel is moved up for variety only with a video about as good** as the one it passes: at least three quarters of its score (`ABOUT_AS_GOOD`). When the user knew two channels in a category, the second one's only match, among the category's weakest, had the second place.
- **Without the text's vector, or when the watches are not about the name (under 0.1), a category goes by its watches** as before, with 0059's cut-offs. The text is embedded once and kept in memory. A page waits three seconds for it at most; when it comes later the lists are made again on the next first page, never under someone who is scrolling. Nothing is embedded while AI is paused.

## Consequences

- On the same library the first 48 of that category came from 25 channels, 22 of the 48 from channels new to the user, and 41 said the subject's name. The category of one channel has 26 channels now, and the three others 29, 23 and 44, where they had 18, 12 and 44.
- A subject that is a part of what a channel does can be a category at last. The other subjects of that channel are in no category until enough watches form a group of their own.
- A category is as good as its name and searches, and moves a little each time they are written. Under four wordings each, narrow and broad, the first 48 of the five categories came from 23 to 26, 28 to 29, 25 to 26, 21 to 23 and 44 channels. A loose wording ("funny moments") let in more of what else the streamer does: 26 of the 48 named the subject, where the others gave 39 to 46.
- A category can have fewer matches than before, and is not offered with fewer than twelve close ones. Opening it puts its searches first on the gatherer's next run, as before.
- Right after the upgrade the centres still have all of the watches, until the next naming pass a few minutes later; what is listed is about the subject from the start.
- One small embedding request a category when Horde starts, and when its searches change.
- The numbers were set on `text-embedding-3-small`. The share of the watches' own closeness is there for other models, and has not been measured on one.
