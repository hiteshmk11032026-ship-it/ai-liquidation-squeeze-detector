import type { WebSocketMessage } from '../types';

type Subscriber = (message: WebSocketMessage) => void;
type StatusListener = (status: 'connected' | 'connecting' | 'disconnected') => void;

function resolveWebSocketUrl(): string {
  const explicitWs = (import.meta.env.VITE_WS_URL as string | undefined)?.trim();
  if (explicitWs) return explicitWs;

  const apiBase = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim();
  if (apiBase) {
    const clean = apiBase.replace(/\/$/, '');
    if (clean.startsWith('https://')) return `wss://${clean.slice('https://'.length)}/ws/market`;
    if (clean.startsWith('http://')) return `ws://${clean.slice('http://'.length)}/ws/market`;
    const wsProto = clean.startsWith('localhost') || clean.startsWith('127.') ? 'ws://' : 'wss://';
    return `${wsProto}${clean}/ws/market`;
  }

  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${window.location.host}/ws/market`;
}

class WebSocketService {
  private ws: WebSocket | null = null;
  private subscribers: Set<Subscriber> = new Set();
  private statusListeners: Set<StatusListener> = new Set();
  private url: string;
  private reconnectAttempts = 0;
  private maxReconnectAttempts = 20;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private pingTimer: ReturnType<typeof setInterval> | null = null;
  private _status: 'connected' | 'connecting' | 'disconnected' = 'disconnected';

  constructor(url?: string) {
    this.url = url || resolveWebSocketUrl();
  }

  get status() {
    return this._status;
  }

  private setStatus(status: 'connected' | 'connecting' | 'disconnected') {
    this._status = status;
    this.statusListeners.forEach((fn) => fn(status));
  }

  connect(): void {
    if (this.ws?.readyState === WebSocket.OPEN || this.ws?.readyState === WebSocket.CONNECTING) {
      return;
    }

    this.setStatus('connecting');

    try {
      this.ws = new WebSocket(this.url);

      this.ws.onopen = () => {
        this.reconnectAttempts = 0;
        this.setStatus('connected');
        this.startPing();
      };

      this.ws.onmessage = (event) => {
        try {
          const message: WebSocketMessage = JSON.parse(event.data);
          if (message.type === 'pong') return;
          this.subscribers.forEach((fn) => fn(message));
        } catch {
          // ignore malformed messages
        }
      };

      this.ws.onclose = () => {
        this.setStatus('disconnected');
        this.stopPing();
        this.scheduleReconnect();
      };

      this.ws.onerror = () => {
        this.ws?.close();
      };
    } catch {
      this.setStatus('disconnected');
      this.scheduleReconnect();
    }
  }

  disconnect(): void {
    this.stopPing();
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.reconnectAttempts = this.maxReconnectAttempts;
    if (this.ws) {
      this.ws.onclose = null;
      this.ws.close();
      this.ws = null;
    }
    this.setStatus('disconnected');
  }

  subscribe(fn: Subscriber): () => void {
    this.subscribers.add(fn);
    return () => {
      this.subscribers.delete(fn);
    };
  }

  onStatusChange(fn: StatusListener): () => void {
    this.statusListeners.add(fn);
    return () => {
      this.statusListeners.delete(fn);
    };
  }

  private startPing(): void {
    this.stopPing();
    this.pingTimer = setInterval(() => {
      if (this.ws?.readyState === WebSocket.OPEN) {
        this.ws.send('ping');
      }
    }, 25000);
  }

  private stopPing(): void {
    if (this.pingTimer) {
      clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }

  private scheduleReconnect(): void {
    if (this.reconnectAttempts >= this.maxReconnectAttempts) return;

    const delay = Math.min(1000 * Math.pow(2, this.reconnectAttempts), 30000);
    this.reconnectAttempts++;

    this.reconnectTimer = setTimeout(() => {
      this.connect();
    }, delay);
  }
}

export const wsService = new WebSocketService();
export default wsService;
