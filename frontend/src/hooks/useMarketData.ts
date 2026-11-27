import { useState, useEffect, useCallback, useRef } from 'react';
import { getOverview } from '../services/api';
import { useWebSocket } from './useWebSocket';
import type { MarketOverviewResponse, WSSymbolData } from '../types';

export function useMarketData() {
  const [overview, setOverview] = useState<MarketOverviewResponse | null>(null);
  const [wsSymbols, setWsSymbols] = useState<Record<string, WSSymbolData>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const { data: wsData, connectionStatus, lastUpdate } = useWebSocket();
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchOverview = useCallback(async () => {
    try {
      const result = await getOverview();
      setOverview(result);
      setError(null);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to fetch overview';
      setError(msg);
    } finally {
      setLoading(false);
    }
  }, []);

  // REST polling every 30s
  useEffect(() => {
    fetchOverview();
    intervalRef.current = setInterval(fetchOverview, 30000);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [fetchOverview]);

  // WebSocket real-time updates
  useEffect(() => {
    if (wsData?.type === 'market_update' && wsData.data?.symbols) {
      setWsSymbols(wsData.data.symbols);
    }
  }, [wsData]);

  return { overview, wsSymbols, loading, error, connectionStatus, lastUpdate, refresh: fetchOverview };
}

export default useMarketData;
