import { t } from './i18n';

/** "Load more" under a paged list. Renders nothing on the last page. */
export default function LoadMore({
  hasMore,
  busy,
  onClick,
  loaded,
  total,
}: {
  hasMore: boolean;
  busy: boolean;
  onClick: () => void;
  loaded?: number;
  total?: number;
}) {
  if (!hasMore) return null;
  return (
    <div className="load-more">
      <button type="button" disabled={busy} onClick={onClick}>
        {busy ? t.loading : t.ux.loadMore}
      </button>
      {loaded !== undefined && total !== undefined && total >= loaded && (
        <span className="muted small" role="status">
          {t.ux.loadedOf(loaded, total)}
        </span>
      )}
    </div>
  );
}
