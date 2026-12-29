import { describeError } from "../../apiErrors";
import { useToast } from "../../context/ToastContext";
import { useSubscribe, useSubscribeOffer } from "../../queries/follows";

/**
 * Under the Download panel's buttons: the video's channel can be subscribed to
 * and is not. Shows nothing for any other site's channel, or one turned down.
 */
export default function SubscribeLine({
  channelUrl,
  channel,
}: {
  channelUrl: string | null | undefined;
  channel: string | null | undefined;
}) {
  const offered = useSubscribeOffer(channelUrl, channel);
  const { subscribe, pending } = useSubscribe();
  const { showToast, showError } = useToast();
  if (!offered || !channelUrl || !channel) return null;

  const onSubscribe = () =>
    subscribe(channelUrl, channel).then(
      () =>
        showToast(
          `Subscribed to ${channel}. New videos show up in Recommended.`
        ),
      (err: unknown) => showError(`Could not subscribe: ${describeError(err)}`)
    );

  return (
    <p className="mt-3 flex items-center justify-center gap-2 text-xs text-gray-300">
      <span className="min-w-0 truncate">Not subscribed to {channel}</span>
      <button
        type="button"
        disabled={pending}
        onClick={() => void onSubscribe()}
        className="-my-2 shrink-0 py-2 font-medium text-[rgb(var(--accent-text))] hover:underline disabled:opacity-50"
      >
        Subscribe
      </button>
    </p>
  );
}
