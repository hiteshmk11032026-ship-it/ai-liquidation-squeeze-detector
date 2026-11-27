import { useEffect, useRef, useState, useCallback } from 'react';
import { wsService } from '../services/websocket';
import type { WebSocketMessage } from '../types';

export function useWebSocket() {
  const [data, setData] = useState<WebSocketMessage | null>(null);
  const [connectionStatus, setConnectionStatus] = useState<'connected' | 'connecting' | 'disconnected'>('disconnected');
  const [lastUpdate, setLastUpdate] = useState<Date | null>(null);
  const connectedRef = useRef(false);

  useEffect(() => {
    if (!connectedRef.current) {
      connectedRef.current = true;
      wsService.connect();
    }

    const unsubData = wsService.subscribe((message) => {
      setData(message);
      setLastUpdate(new Date());
    });

    const unsubStatus = wsService.onStatusChange((status) => {
      setConnectionStatus(status);
    });

    setConnectionStatus(wsService.status);

    return () => {
      unsubData();
      unsubStatus();
    };
  }, []);

  return { data, connectionStatus, lastUpdate };
}

export default useWebSocket;
