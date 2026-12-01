import { t } from './i18n';

/** How many rows a long list shows before "Show all" (reports sections, published posts). */
export const SHOW_FIRST = 5;

/**
 * "Show all (n)" / "Show fewer" under a list cut to SHOW_FIRST rows. Renders nothing when the list is short.
 * `controls` is the id of the list it opens, so assistive technology links the button to it.
 */
export default function ShowMore({
  total,
  expanded,
  onToggle,
  controls,
  limit = SHOW_FIRST,
}: {
  total: number;
  expanded: boolean;
  onToggle: () => void;
  controls?: string;
  limit?: number;
}) {
  if (total <= limit) return null;
  return (
    <button type="button" className="link small show-more" aria-expanded={expanded} aria-controls={controls} onClick={onToggle}>
      {expanded ? t.ux.showLess : t.ux.showAll(total)}
    </button>
  );
}
