import React from 'react';
import {
  Bot,
  Clock,
  Menu,
  RefreshCw,
  Search,
  Settings,
  Shield,
  Wifi,
  WifiOff,
} from 'lucide-react';
import { formatShortTime } from '../charts/chartUtils';

const SYMBOLS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'XRPUSDT', 'BNBUSDT'];
const EXCHANGES = [
  { value: '', label: 'All Exchanges' },
  { value: 'binance', label: 'Binance Futures' },
  { value: 'bybit', label: 'Bybit' },
  { value: 'okx', label: 'OKX' },
];

interface HeaderProps {
  selectedSymbol: string;
  onSelectSymbol: (sym: string) => void;
  selectedExchange: string;
  onSelectExchange: (ex: string) => void;
  connectionStatus: 'connected' | 'connecting' | 'disconnected';
  exchangesHealthy?: number;
  exchangesTotal?: number;
  lastUpdate: Date | null;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  onRefreshAll: () => void;
  onOpenSettings: () => void;
  onToggleAI: () => void;
  aiOpen: boolean;
  onOpenMobileMenu: () => void;
}

export const Header: React.FC<HeaderProps> = ({
  selectedSymbol,
  onSelectSymbol,
  selectedExchange,
  onSelectExchange,
  connectionStatus,
  exchangesHealthy,
  exchangesTotal,
  lastUpdate,
  searchQuery,
  onSearchChange,
  onRefreshAll,
  onOpenSettings,
  onToggleAI,
  aiOpen,
  onOpenMobileMenu,
}) => {
  const statusStyles = {
    connected: {
      dot: 'bg-emerald-400 animate-pulse',
      pill: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
      text: 'WS LIVE',
    },
    connecting: {
      dot: 'bg-amber-400 animate-pulse',
      pill: 'border-amber-500/30 bg-amber-500/10 text-amber-300',
      text: 'CONNECTING',
    },
    disconnected: {
      dot: 'bg-rose-400',
      pill: 'border-rose-500/30 bg-rose-500/10 text-rose-300',
      text: 'WS OFFLINE',
    },
  }[connectionStatus];

  return (
    <header className="sticky top-0 z-20 border-b border-slate-800/80 bg-[#0b0f17]/90 px-4 py-3 backdrop-blur-md lg:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Left: Title + Symbol Quick Pills + Exchange Selector */}
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={onOpenMobileMenu}
            aria-label="Open navigation menu"
            className="rounded-lg border border-slate-700/70 bg-slate-900 p-2 text-slate-300 hover:text-cyan-300 lg:hidden"
          >
            <Menu className="h-4 w-4" />
          </button>

          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-sm font-bold tracking-tight text-slate-100 sm:text-base">
                AI LIQUIDATION &amp; SHORT-SQUEEZE DETECTOR
              </h1>
              <span className="hidden items-center gap-1 rounded border border-violet-500/30 bg-violet-500/10 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-violet-300 xl:inline-flex">
                <Shield className="h-3 w-3" /> Read-Only Research
              </span>
            </div>
            <p className="hidden text-[11px] text-slate-400 sm:block">
              Real-Time Crypto Market Intelligence Platform • Multi-Exchange Derivatives Telemetry
            </p>
          </div>

          {/* Quick Coin Switcher Pills */}
          <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-[#111827] p-1">
            {SYMBOLS.map((sym) => {
              const short = sym.replace('USDT', '');
              const active = selectedSymbol === sym;
              return (
                <button
                  key={sym}
                  type="button"
                  onClick={() => onSelectSymbol(sym)}
                  className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                    active
                      ? 'bg-[#00d4ff]/20 text-[#00f5d4] ring-1 ring-[#00d4ff]/40'
                      : 'text-slate-400 hover:bg-slate-800 hover:text-slate-200'
                  }`}
                >
                  {short}/USDT
                </button>
              );
            })}
          </div>

          {/* Exchange Selector */}
          <select
            aria-label="Exchange Filter"
            value={selectedExchange}
            onChange={(e) => onSelectExchange(e.target.value)}
            className="rounded-lg border border-slate-700/80 bg-[#111827] px-3 py-1.5 text-xs font-medium text-slate-200 outline-none focus:border-[#00d4ff]/60"
          >
            {EXCHANGES.map((ex) => (
              <option key={ex.value || 'all'} value={ex.value}>
                {ex.label}
              </option>
            ))}
          </select>
        </div>

        {/* Right: Search + Status + Timestamp + Actions */}
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative hidden md:block">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder="Filter coin, signal, feed..."
              className="w-48 rounded-lg border border-slate-800 bg-[#111827] py-1.5 pl-8 pr-3 text-xs text-slate-200 placeholder-slate-500 outline-none transition focus:w-56 focus:border-[#00d4ff]/50"
            />
          </div>

          <div
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${statusStyles.pill}`}
          >
            {connectionStatus === 'connected' ? (
              <Wifi className="h-3 w-3" />
            ) : (
              <WifiOff className="h-3 w-3" />
            )}
            <span className={`h-1.5 w-1.5 rounded-full ${statusStyles.dot}`} />
            <span>{statusStyles.text}</span>
            {exchangesHealthy !== undefined && exchangesTotal !== undefined && (
              <span className="ml-1 border-l border-current/25 pl-1.5 font-mono-num">
                {exchangesHealthy}/{exchangesTotal} EX
              </span>
            )}
          </div>

          <div className="hidden items-center gap-1.5 rounded-lg border border-slate-800 bg-[#111827] px-2.5 py-1 text-[11px] text-slate-400 sm:inline-flex">
            <Clock className="h-3 w-3 text-[#00d4ff]" />
            <span className="font-mono-num">{formatShortTime(lastUpdate)}</span>
          </div>

          <button
            type="button"
            onClick={onRefreshAll}
            title="Refresh live data"
            className="rounded-lg border border-slate-800 bg-[#111827] p-1.5 text-slate-300 transition hover:border-[#00d4ff]/40 hover:text-[#00d4ff]"
          >
            <RefreshCw className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={onToggleAI}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition ${
              aiOpen
                ? 'border-[#8b5cf6]/50 bg-[#8b5cf6]/20 text-violet-200'
                : 'border-slate-800 bg-[#111827] text-slate-300 hover:border-[#8b5cf6]/40 hover:text-violet-300'
            }`}
          >
            <Bot className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">AI Copilot</span>
          </button>

          <button
            type="button"
            onClick={onOpenSettings}
            title="User Settings"
            className="rounded-lg border border-slate-800 bg-[#111827] p-1.5 text-slate-300 transition hover:border-[#00d4ff]/40 hover:text-[#00d4ff]"
          >
            <Settings className="h-4 w-4" />
          </button>
        </div>
      </div>
    </header>
  );
};

export default Header;
