import VideoCard from "../../components/VideoCard";
import { FoundCard } from "./FoundCard";
import { streamRelatedItems } from "./relatedItems";
import type { RelatedFeed } from "./useRelatedFeed";

/** "More like this" as cards of one size, keyed, for a grid. */
export const relatedCards = (feed: RelatedFeed) => [
  ...feed.videos.map((v) => (
    <VideoCard key={`v${v.id}`} video={v} showViewCount />
  )),
  ...streamRelatedItems(feed.entries).map((v) => (
    <FoundCard key={v.key} item={v} />
  )),
];
