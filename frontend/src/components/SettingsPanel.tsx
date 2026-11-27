import React from 'react';
import { Settings, ShieldCheck, X } from 'lucide-react';
import type { AppSettings } from '../types';

interface SettingsPanelProps {
  isOpen: boolean;
  onClose: () => void;
  settings: AppSettings;
  onUpdateSettings: (next: Partial<AppSettings>) => void;
}

export const SettingsPanel: React.FC<SettingsPanelProps> = ({
  isOpen,
  onClose,
  settings,
  onUpdateSettings,
}) => {
  if (!isOpen) return null;

  return (
    <div
      id="settings"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
    >
      <div className="terminal-card-glow w-full max-w-lg p-5">
        <div className="mb-4 flex items-center justify-between border-b border-slate-800 pb-3">
          <div className="flex items-center gap-2">
            <Settings className="h-4 w-4 text-[#00d4ff]" />
            <h2 className="text-sm font-bold uppercase tracking-wider text-slate-100">
              Terminal Preferences
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close settings"
            className="rounded-md p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-4 text-xs">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="flex flex-col gap-1.5 text-slate-300">
              Default Symbol
              <select
                value={settings.defaultSymbol}
                onChange={(e) => onUpdateSettings({ defaultSymbol: e.target.value })}
                className="rounded-lg border border-slate-700 bg-[#0b0f17] px-3 py-2 text-slate-100 outline-none focus:border-[#00d4ff]"
              >
                {['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'XRPUSDT', 'BNBUSDT'].map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1.5 text-slate-300">
              Default Exchange Coverage
              <select
                value={settings.defaultExchange}
                onChange={(e) => onUpdateSettings({ defaultExchange: e.target.value })}
                className="rounded-lg border border-slate-700 bg-[#0b0f17] px-3 py-2 text-slate-100 outline-none focus:border-[#00d4ff]"
              >
                <option value="">All Exchanges</option>
                <option value="binance">Binance Futures</option>
                <option value="bybit">Bybit</option>
                <option value="okx">OKX</option>
              </select>
            </label>

            <label className="flex flex-col gap-1.5 text-slate-300">
              REST Polling Refresh Interval
              <select
                value={settings.refreshIntervalMs}
                onChange={(e) =>
                  onUpdateSettings({ refreshIntervalMs: Number(e.target.value) })
                }
                className="rounded-lg border border-slate-700 bg-[#0b0f17] px-3 py-2 text-slate-100 outline-none focus:border-[#00d4ff]"
              >
                <option value={15000}>15 seconds</option>
                <option value={30000}>30 seconds (Recommended)</option>
                <option value={60000}>60 seconds</option>
              </select>
            </label>

            <label className="flex flex-col gap-1.5 text-slate-300">
              Candlestick Interval
              <select
                value={settings.candleInterval}
                onChange={(e) =>
                  onUpdateSettings({
                    candleInterval: e.target.value as '15m' | '1h' | '4h',
                  })
                }
                className="rounded-lg border border-slate-700 bg-[#0b0f17] px-3 py-2 text-slate-100 outline-none focus:border-[#00d4ff]"
              >
                <option value="15m">15m</option>
                <option value="1h">1h</option>
                <option value="4h">4h</option>
              </select>
            </label>
          </div>

          <label className="flex items-center justify-between rounded-lg border border-slate-800 bg-[#0b0f17]/70 px-3 py-2.5 text-slate-200">
            <span>Show AI Market Copilot Dock</span>
            <input
              type="checkbox"
              checked={settings.showAIAssistant}
              onChange={(e) => onUpdateSettings({ showAIAssistant: e.target.checked })}
              className="h-4 w-4 accent-[#00d4ff]"
            />
          </label>

          <div className="flex items-start gap-2.5 rounded-lg border border-emerald-500/20 bg-emerald-500/5 p-3 text-[11px] text-emerald-200">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
            <span>
              Institutional Read-Only Architecture: Dark Graphite Theme active. Zero trading
              execution capabilities, zero exchange API keys required, zero paid external LLM APIs
              required.
            </span>
          </div>
        </div>

        <div className="mt-5 flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg bg-[#00d4ff]/20 px-4 py-2 text-xs font-bold text-[#00f5d4] ring-1 ring-[#00d4ff]/40 hover:bg-[#00d4ff]/30"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
};

export default SettingsPanel;
