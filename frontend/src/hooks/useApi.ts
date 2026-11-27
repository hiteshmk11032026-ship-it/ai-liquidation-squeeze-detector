import { useState, useEffect, useCallback, useRef } from 'react';

interface UseApiOptions<T> {
  fetcher: () => Promise<T>;
  refreshInterval?: number;
  enabled?: boolean;
  deps?: unknown[];
}

interface UseApiResult<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  refresh: () => void;
}

export function useApi<T>({
  fetcher,
  refreshInterval = 30000,
  enabled = true,
  deps = [],
}: UseApiOptions<T>): UseApiResult<T> {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const fetcherRef = useRef(fetcher);
  const hasDataRef = useRef(false);
  fetcherRef.current = fetcher;

  const fetchData = useCallback(async () => {
    if (!enabled) return;
    try {
      if (!hasDataRef.current) {
        setLoading(true);
      }
      const result = await fetcherRef.current();
      hasDataRef.current = true;
      setData(result);
      setError(null);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'API request failed';
      setError(msg);
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, ...deps]);

  useEffect(() => {
    hasDataRef.current = false;
    fetchData();
    if (refreshInterval > 0 && enabled) {
      const timer = setInterval(fetchData, refreshInterval);
      return () => clearInterval(timer);
    }
  }, [fetchData, refreshInterval, enabled]);

  return { data, loading, error, refresh: fetchData };
}

export default useApi;
