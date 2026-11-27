import React from 'react';
import { BrainCircuit, Database, Download, History } from 'lucide-react';
import type { HistoryResponse, MLStatusResponse } from '../types';
import {
  formatCompactUSD,
  formatFundingRate,
  formatPrice,
  formatShortDateTime,
} from '../charts/chartUtils';
import { getHistoryExportUrl } from '../services/api';
import StatusBadge from './StatusBadge';

interface HistoricalAnalyticsProps {
  symbol: string;
  exchange: string;
  history: HistoryResponse | null;
  mlStatus: MLStatusResponse | null;
  loadingHistory: boolean;
}

export const HistoricalAnalytics: React.FC<HistoricalAnalyticsProps> = ({
  symbol,
  exchange,
  history,
  mlStatus,
  loadingHistory,
}) => {
  const rows = (history?.data ?? []).slice(-18).reverse();
  const exportUrl = getHistoryExportUrl(symbol, exchange || undefined, 500);

  const mlRows = mlStatus?.rows_available ?? 0;
  const mlReq = mlStatus?.rows_required ?? 200;
  const mlProgress = Math.min(100, Math.round((mlRows / Math.max(1, mlReq)) * 100));

  return (
    <section id="historical-analytics" className="grid grid-cols-1 gap-4 xl:grid-cols-12">
      {/* Left 8 cols: Historical Snapshots & CSV Export */}
      <div className="terminal-card flex flex-col justify-between p-4 lg:p-5 xl:col-span-8">
        <div>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <History className="h-4 w-4 text-[#00d4ff]" />
              <div>
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                  Historical Market Snapshots — {symbol}
                </h3>
                <p className="text-[10px] text-slate-400">
                  Persisted SQL telemetry snapshots ({history?.total ?? 0} total rows)
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <StatusBadge status={history?.data_status || 'UNAVAILABLE'} compact />
              <a
                href={exportUrl}
                download
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#00d4ff]/35 bg-[#00d4ff]/10 px-3 py-1.5 text-xs font-semibold text-[#00f5d4] transition hover:bg-[#00d4ff]/20"
              >
                <Download className="h-3.5 w-3.5" />
                Export CSV
              </a>
            </div>
          </div>

          {loadingHistory && !history ? (
            <div className="py-8 text-center text-xs text-slate-400">
              Loading historical database snapshots...
            </div>
          ) : rows.length === 0 ? (
            <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-6 text-center text-xs text-slate-400">
              No persisted market snapshots found yet for {symbol}. Live snapshots are written to
              the database on every collector cycle.
            </div>
          ) : (
            <div className="max-h-[260px] overflow-auto rounded-lg border border-slate-800/80">
              <table className="w-full min-w-[600px] text-left text-[11px]">
                <thead className="sticky top-0 bg-[#111827] text-[10px] uppercase text-slate-400">
                  <tr>
                    <th className="px-3 py-2">Timestamp</th>
                    <th className="px-3 py-2">Exchange</th>
                    <th className="px-3 py-2 text-right">Price</th>
                    <th className="px-3 py-2 text-right">24h Vol</th>
                    <th className="px-3 py-2 text-right">OI (USD)</th>
                    <th className="px-3 py-2 text-right">Funding</th>
                    <th className="px-3 py-2 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 font-mono-num">
                  {rows.map((pt, i) => (
                    <tr key={`${pt.timestamp}-${pt.exchange}-${i}`} className="hover:bg-slate-800/35">
                      <td className="px-3 py-1.5 text-slate-400">
                        {formatShortDateTime(pt.timestamp)}
                      </td>
                      <td className="px-3 py-1.5 font-sans font-semibold uppercase text-slate-300">
                        {pt.exchange || '—'}
                      </td>
                      <td className="px-3 py-1.5 text-right text-slate-100">
                        {pt.price !== null ? `$${formatPrice(pt.price)}` : '—'}
                      </td>
                      <td className="px-3 py-1.5 text-right text-slate-300">
                        {formatCompactUSD(pt.volume)}
                      </td>
                      <td className="px-3 py-1.5 text-right text-slate-300">
                        {formatCompactUSD(pt.open_interest_value)}
                      </td>
                      <td className="px-3 py-1.5 text-right text-cyan-300">
                        {pt.funding_rate !== null ? formatFundingRate(pt.funding_rate) : '—'}
                      </td>
                      <td className="px-3 py-1.5 text-right">
                        <StatusBadge status={pt.data_status} compact />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {/* Right 4 cols: Experimental ML Anti-Overfitting Status */}
      <div className="terminal-card flex flex-col justify-between p-4 lg:p-5 xl:col-span-4">
        <div>
          <div className="mb-3 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <BrainCircuit className="h-4 w-4 text-violet-400" />
              <div>
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                  Experimental ML Guard
                </h3>
                <p className="text-[10px] text-slate-400">
                  Optional scikit-learn baseline • Walk-forward validated
                </p>
              </div>
            </div>
            <StatusBadge
              status={mlStatus?.status === 'TRAINED_EXPERIMENTAL' ? 'LIVE' : 'UNAVAILABLE'}
              compact
            />
          </div>

          <div className="rounded-lg border border-slate-800 bg-[#0b0f17]/80 p-3">
            <div className="flex items-center justify-between text-[11px] text-slate-300">
              <span className="flex items-center gap-1.5">
                <Database className="h-3.5 w-3.5 text-[#00d4ff]" />
                Genuine DB Rows
              </span>
              <span className="font-mono-num font-bold text-slate-100">
                {mlRows} / {mlReq} min
              </span>
            </div>
            <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-800">
              <div
                className="h-full rounded-full bg-gradient-to-r from-[#8b5cf6] to-[#00d4ff]"
                style={{ width: `${mlProgress}%` }}
              />
            </div>

            <div className="mt-3 text-xs font-semibold text-amber-300">
              {mlStatus?.message || 'INSUFFICIENT HISTORICAL DATA FOR RELIABLE MODEL TRAINING.'}
            </div>

            {mlStatus?.status === 'TRAINED_EXPERIMENTAL' && (
              <div className="mt-3 grid grid-cols-2 gap-2 border-t border-slate-800 pt-3 font-mono-num text-[11px]">
                <div>
                  <span className="text-slate-400">Walk-Fwd Acc:</span>{' '}
                  <strong className="text-cyan-300">
                    {mlStatus.walk_forward_mean_accuracy !== null &&
                    mlStatus.walk_forward_mean_accuracy !== undefined
                      ? `${(mlStatus.walk_forward_mean_accuracy * 100).toFixed(1)}%`
                      : 'N/A'}
                  </strong>
                </div>
                <div>
                  <span className="text-slate-400">Test Acc:</span>{' '}
                  <strong className="text-slate-100">
                    {mlStatus.test_accuracy !== null && mlStatus.test_accuracy !== undefined
                      ? `${(mlStatus.test_accuracy * 100).toFixed(1)}%`
                      : 'N/A'}
                  </strong>
                </div>
                <div>
                  <span className="text-slate-400">Precision / Recall:</span>{' '}
                  <strong className="text-slate-200">
                    {mlStatus.precision?.toFixed(2) ?? '—'} / {mlStatus.recall?.toFixed(2) ?? '—'}
                  </strong>
                </div>
                <div>
                  <span className="text-slate-400">F1 / FPR:</span>{' '}
                  <strong className="text-slate-200">
                    {mlStatus.f1_score?.toFixed(2) ?? '—'} /{' '}
                    {mlStatus.false_positive_rate?.toFixed(2) ?? '—'}
                  </strong>
                </div>
              </div>
            )}
          </div>
        </div>

        <p className="mt-3 text-[10px] leading-relaxed text-slate-400">
          {mlStatus?.disclaimer ||
            'Anti-overfitting policy: chronological train/val/test split only; never augments synthetic data when <200 real rows exist.'}
        </p>
      </div>
    </section>
  );
};

export default HistoricalAnalytics;
