import { useCallback, useEffect, useRef, useState } from 'react';
import { listPosts, type Post, type PostFilter } from './api';
import { appendPage } from './postPages';

/**
 * A post list loaded page by page. `reload` fetches again as many pages as are shown, so a refresh keeps
 * what "Load more" opened. Answers for an older filter are dropped.
 */
export function usePostPages(workspaceId: string, filter: PostFilter | null, onError?: (err: unknown) => void) {
  const key = filter ? JSON.stringify(filter) : '';
  // reload reads the latest filter, so a caller holding an older reload cannot bring back an old list.
  const latest = useRef({ workspaceId, key });
  latest.current = { workspaceId, key };
  const [items, setItems] = useState<Post[]>([]);
  const [next, setNext] = useState<string | null>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading');
  const [loadingMore, setLoadingMore] = useState(false);
  const generation = useRef(0);
  const pages = useRef(1);
  const loadedKey = useRef('');
  const errorRef = useRef(onError);
  errorRef.current = onError;

  const reload = useCallback(async (): Promise<Post[] | null> => {
    const { workspaceId, key } = latest.current;
    const mine = ++generation.current;
    setLoadingMore(false);
    if (!workspaceId || !key) {
      loadedKey.current = '';
      setItems([]);
      setNext(null);
      return null;
    }
    const scope = `${workspaceId}|${key}`;
    const changed = loadedKey.current !== scope;
    if (changed) {
      loadedKey.current = scope;
      pages.current = 1;
      setNext(null);
    }
    const wanted = JSON.parse(key) as PostFilter;
    try {
      let list: Post[] = [];
      let cursor: string | null = null;
      let fetched = 0;
      do {
        const page = await listPosts(workspaceId, wanted, cursor);
        if (mine !== generation.current) return null;
        list = appendPage(list, page.items);
        cursor = page.next;
        fetched += 1;
      } while (cursor && fetched < pages.current);
      pages.current = fetched;
      setItems(list);
      setNext(cursor);
      setState('ready');
      return list;
    } catch (err) {
      if (mine !== generation.current) return null;
      if (changed) setItems([]);
      setState((cur) => (cur === 'ready' ? cur : 'error'));
      errorRef.current?.(err);
      return null;
    }
  }, []);

  useEffect(() => {
    void reload();
    return () => {
      generation.current += 1;
    };
  }, [reload, workspaceId, key]);

  const loadMore = useCallback(async () => {
    if (!workspaceId || !key || !next || loadingMore) return;
    const mine = generation.current;
    setLoadingMore(true);
    try {
      const page = await listPosts(workspaceId, JSON.parse(key) as PostFilter, next);
      if (mine !== generation.current) return;
      pages.current += 1;
      setItems((cur) => appendPage(cur, page.items));
      setNext(page.next);
    } catch (err) {
      if (mine === generation.current) errorRef.current?.(err);
    } finally {
      if (mine === generation.current) setLoadingMore(false);
    }
  }, [workspaceId, key, next, loadingMore]);

  return { items, state, hasMore: next !== null, loadingMore, loadMore, reload };
}
