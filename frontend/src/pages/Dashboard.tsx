import React, { useCallback, useEffect, useState } from 'react';
import { Activity, AlertTriangle, X } from 'lucide-react';
import { useApi } from '../hooks/useApi';
import { useMarketData } from '../hooks/useMarketData';
import {
  approveFullConfiguration,
  approveThreshold,
  backfillHistoricalOutcomes,
  getBacktestReport,
  getDataHealth,
  getFullConfigState,
  getFullOptimizationReport,
  getFunding,
  getHealth,
  getHistory,
  getKlines,
  getLiquidations,
  getMarkets,
  getMLStatus,
  getOpenInterest,
  getOrderbook,
  getPressureAnalysis,
  getSignalHistory,
  getSqueezeAnalysis,
  getThresholdConfig,
  getValidationAudit,
  getValidationEvents,
  getValidationStatus,
  reconstructHistoricalDataset,
  rollbackFullConfiguration,
  runFullOptimization,
  runThresholdOptimization,
} from '../services/api';
import type { AppSettings, KlinesResponse, LiveSqueezeParameters } from '../types';
import { parseUtcDate } from '../charts/chartUtils';
import Sidebar, { NAV_ITEMS } from '../components/Sidebar';
import Header from '../components/Header';
import LiveSignal from '../components/LiveSignal';
import MarketOverview from '../components/MarketOverview';
import PriceChart from '../components/PriceChart';
import VolumeChart from '../components/VolumeChart';
import MomentumChart from '../components/MomentumChart';
import OpenInterestChart from '../components/OpenInterestChart';
import FundingRateChart from '../components/FundingRateChart';
import OrderBook from '../components/OrderBook';
import LiquidationFeed from '../components/LiquidationFeed';
import SqueezePanel from '../components/SqueezePanel';
import SignalValidationPanel from '../components/SignalValidationPanel';
import ThresholdAnalyticsPanel from '../components/ThresholdAnalyticsPanel';
import OptimizationCenter from '../components/OptimizationCenter';
import ExchangeCompare from '../components/ExchangeCompare';
import HistoricalAnalytics from '../components/HistoricalAnalytics';
import SignalHistory, { type SignalFilters } from '../components/SignalHistory';
import AIAssistant from '../components/AIAssistant';
import DataHealth from '../components/DataHealth';
import SettingsPanel from '../components/SettingsPanel';

const DEFAULT_SETTINGS: AppSettings = {
  defaultSymbol: 'BTCUSDT',
  defaultExchange: '',
  refreshIntervalMs: 30000,
  candleInterval: '1h',
  showAIAssistant: true,
};

export const Dashboard: React.FC = () => {
  const [settings, setSettings] = useState<AppSettings>(() => {
    if (typeof window !== 'undefined' && window.innerWidth < 1536) {
      return { ...DEFAULT_SETTINGS, showAIAssistant: false };
    }
    return DEFAULT_SETTINGS;
  });

  const [selectedSymbol, setSelectedSymbol] = useState(settings.defaultSymbol);
  const [selectedExchange, setSelectedExchange] = useState(settings.defaultExchange);
  const [orderbookExchange, setOrderbookExchange] = useState('binance');
  const [candleInterval, setCandleInterval] = useState<'15m' | '1h' | '4h'>(
    settings.candleInterval
  );
  const [activeSection, setActiveSection] = useState('overview');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [liqPage, setLiqPage] = useState(1);
  const [auditCategory, setAuditCategory] = useState('');
  const [optimizing, setOptimizing] = useState(false);
  const [approving, setApproving] = useState(false);
  const [reconstructing, setReconstructing] = useState(false);
  const [backfilling, setBackfilling] = useState(false);
  const [fullOptimizing, setFullOptimizing] = useState(false);
  const [fullApproving, setFullApproving] = useState(false);
  const [rollingBack, setRollingBack] = useState(false);
  const [optFeedback, setOptFeedback] = useState<{
    type: 'success' | 'error';
    text: string;
  } | null>(null);
  const [signalFilters, setSignalFilters] = useState<SignalFilters>({
    symbol: '',
    signalType: '',
    exchange: '',
    start: '',
    end: '',
    page: 1,
  });

  useEffect(() => {
    if (selectedExchange) {
      setOrderbookExchange(selectedExchange);
    }
  }, [selectedExchange]);

  useEffect(() => {
    setLiqPage(1);
  }, [selectedSymbol, selectedExchange]);

  const {
    overview,
    wsSymbols,
    loading: loadingOverview,
    error: overviewError,
    connectionStatus,
    lastUpdate,
    refresh: refreshOverview,
  } = useMarketData();

  const refreshMs = settings.refreshIntervalMs;

  const sysHealth = useApi({
    fetcher: getHealth,
    refreshInterval: refreshMs,
  });

  const pressure = useApi({
    fetcher: () => getPressureAnalysis(selectedSymbol, selectedExchange || undefined),
    refreshInterval: refreshMs,
    deps: [selectedSymbol, selectedExchange],
  });

  const squeeze = useApi({
    fetcher: () => getSqueezeAnalysis(selectedSymbol, selectedExchange || undefined),
    refreshInterval: refreshMs,
    deps: [selectedSymbol, selectedExchange],
  });

  const markets = useApi({
    fetcher: () => getMarkets(selectedSymbol, selectedExchange || undefined),
    refreshInterval: refreshMs,
    deps: [selectedSymbol, selectedExchange],
  });

  const openInterest = useApi({
    fetcher: () => getOpenInterest(selectedSymbol, selectedExchange || undefined),
    refreshInterval: refreshMs,
    deps: [selectedSymbol, selectedExchange],
  });

  const funding = useApi({
    fetcher: () => getFunding(selectedSymbol, selectedExchange || undefined),
    refreshInterval: refreshMs,
    deps: [selectedSymbol, selectedExchange],
  });

  const orderbook = useApi({
    fetcher: () => getOrderbook(selectedSymbol, orderbookExchange, 20),
    refreshInterval: Math.min(refreshMs, 15000),
    deps: [selectedSymbol, orderbookExchange],
  });

  const liquidations = useApi({
    fetcher: () =>
      getLiquidations(selectedSymbol, selectedExchange || undefined, liqPage, 25),
    refreshInterval: refreshMs,
    deps: [selectedSymbol, selectedExchange, liqPage],
  });

  // Dedicated BTC & ETH candlestick charts (Master Prompt 3.C) + selected coin if different
  const btcKlines = useApi({
    fetcher: () =>
      getKlines('BTCUSDT', selectedExchange || undefined, candleInterval, 100),
    refreshInterval: 60000,
    deps: [selectedExchange, candleInterval],
  });

  const ethKlines = useApi({
    fetcher: () =>
      getKlines('ETHUSDT', selectedExchange || undefined, candleInterval, 100),
    refreshInterval: 60000,
    deps: [selectedExchange, candleInterval],
  });

  const isSelectedBtcOrEth =
    selectedSymbol === 'BTCUSDT' || selectedSymbol === 'ETHUSDT';

  const altKlines = useApi({
    fetcher: () =>
      getKlines(selectedSymbol, selectedExchange || undefined, candleInterval, 100),
    refreshInterval: 60000,
    enabled: !isSelectedBtcOrEth,
    deps: [selectedSymbol, selectedExchange, candleInterval],
  });

  const activeKlines: KlinesResponse | null =
    selectedSymbol === 'BTCUSDT'
      ? btcKlines.data
      : selectedSymbol === 'ETHUSDT'
        ? ethKlines.data
        : altKlines.data;

  const history = useApi({
    fetcher: () => getHistory(selectedSymbol, selectedExchange || undefined, candleInterval, 1, 100),
    refreshInterval: 60000,
    deps: [selectedSymbol, selectedExchange, candleInterval],
  });

  const mlStatus = useApi({
    fetcher: () => getMLStatus(selectedSymbol),
    refreshInterval: 120000,
    deps: [selectedSymbol],
  });

  const signalHistory = useApi({
    fetcher: () =>
      getSignalHistory(
        signalFilters.symbol || undefined,
        signalFilters.signalType || undefined,
        signalFilters.exchange || undefined,
        signalFilters.start ? `${signalFilters.start}T00:00:00Z` : undefined,
        signalFilters.end ? `${signalFilters.end}T23:59:59Z` : undefined,
        signalFilters.page,
        20
      ),
    refreshInterval: refreshMs,
    deps: [signalFilters],
  });

  const dataHealth = useApi({
    fetcher: getDataHealth,
    refreshInterval: refreshMs,
  });

  const validationStatus = useApi({
    fetcher: () => getValidationStatus(selectedSymbol, selectedExchange || undefined),
    refreshInterval: refreshMs,
    deps: [selectedSymbol, selectedExchange],
  });

  const validationEvents = useApi({
    fetcher: () => getValidationEvents(undefined, undefined, 1, 20),
    refreshInterval: refreshMs,
  });

  const validationAudit = useApi({
    fetcher: () => getValidationAudit(undefined, auditCategory || undefined, undefined, 1, 25),
    refreshInterval: refreshMs,
    deps: [auditCategory],
  });

  const thresholdConfig = useApi({
    fetcher: getThresholdConfig,
    refreshInterval: 60000,
  });

  const backtestReport = useApi({
    fetcher: () => getBacktestReport(),
    refreshInterval: 120000,
  });

  const fullOptReport = useApi({
    fetcher: getFullOptimizationReport,
    refreshInterval: 60000,
  });

  const fullConfigState = useApi({
    fetcher: getFullConfigState,
    refreshInterval: 60000,
  });

  const handleRunOptimization = useCallback(async () => {
    setOptimizing(true);
    try {
      await runThresholdOptimization();
      backtestReport.refresh();
      thresholdConfig.refresh();
    } finally {
      setOptimizing(false);
    }
  }, [backtestReport, thresholdConfig]);

  const handleReconstructHistorical = useCallback(async () => {
    setReconstructing(true);
    setOptFeedback(null);
    try {
      const res = await reconstructHistoricalDataset(500);
      fullOptReport.refresh();
      setOptFeedback({
        type: 'success',
        text: `Reconstructed ${res.reconstructed_bars} public causal bars across ${res.symbols_processed} coins (${res.newly_inserted} newly persisted).`,
      });
    } catch (err) {
      setOptFeedback({
        type: 'error',
        text: `Historical reconstruction failed: ${err instanceof Error ? err.message : 'Unknown error'}`,
      });
    } finally {
      setReconstructing(false);
    }
  }, [fullOptReport]);

  const handleBackfillOutcomes = useCallback(
    async (dryRun = false) => {
      setBackfilling(true);
      setOptFeedback(null);
      try {
        const res = await backfillHistoricalOutcomes(dryRun, false);
        if (!dryRun) {
          fullOptReport.refresh();
        }
        setOptFeedback({
          type: 'success',
          text: `${dryRun ? '[Dry-Run] ' : ''}Outcome backfill inspected ${res.total_inspected} obs: evaluated=${res.evaluated_count}, repaired=${res.repaired_count}, skipped_valid=${res.skipped_valid_count}, pending=${res.skipped_pending_count}, insuff_coverage=${res.skipped_insufficient_coverage_count}.`,
        });
      } catch (err) {
        setOptFeedback({
          type: 'error',
          text: `Outcome backfill failed: ${err instanceof Error ? err.message : 'Unknown error'}`,
        });
      } finally {
        setBackfilling(false);
      }
    },
    [fullOptReport]
  );

  const handleRunFullOptimization = useCallback(async () => {
    setFullOptimizing(true);
    setOptFeedback(null);
    try {
      const rep = await runFullOptimization(false);
      fullOptReport.refresh();
      fullConfigState.refresh();
      setOptFeedback({
        type: 'success',
        text: `Full 8-phase optimization completed: status = ${rep.status}.`,
      });
    } catch (err) {
      setOptFeedback({
        type: 'error',
        text: `Full optimization failed: ${err instanceof Error ? err.message : 'Unknown error'}`,
      });
    } finally {
      setFullOptimizing(false);
    }
  }, [fullOptReport, fullConfigState]);

  const handleApproveFullConfig = useCallback(
    async (
      params: LiveSqueezeParameters,
      rationale: string,
      metadata?: {
        optimization_version?: string;
        backtest_summary?: Record<string, unknown>;
        validation_summary?: Record<string, unknown>;
      }
    ) => {
      setFullApproving(true);
      setOptFeedback(null);
      try {
        const cfg = await approveFullConfiguration(params, rationale, 'user', metadata);
        fullConfigState.refresh();
        fullOptReport.refresh();
        thresholdConfig.refresh();
        validationStatus.refresh();
        squeeze.refresh();
        setOptFeedback({
          type: 'success',
          text: `Approved & activated configuration version ${cfg.active_version_tag}.`,
        });
      } catch (err) {
        setOptFeedback({
          type: 'error',
          text: `Approval failed: ${err instanceof Error ? err.message : 'Unknown error'}`,
        });
      } finally {
        setFullApproving(false);
      }
    },
    [fullConfigState, fullOptReport, thresholdConfig, validationStatus, squeeze]
  );

  const handleRollbackConfig = useCallback(
    async (targetVersionTag?: string) => {
      setRollingBack(true);
      setOptFeedback(null);
      try {
        const cfg = await rollbackFullConfiguration(
          targetVersionTag,
          `Rolled back to ${targetVersionTag ?? 'previous version'} via Optimization Center`,
          'user'
        );
        fullConfigState.refresh();
        fullOptReport.refresh();
        thresholdConfig.refresh();
        validationStatus.refresh();
        squeeze.refresh();
        setOptFeedback({
          type: 'success',
          text: `Rolled back live configuration cleanly (${cfg.active_version_tag}).`,
        });
      } catch (err) {
        setOptFeedback({
          type: 'error',
          text: `Rollback failed: ${err instanceof Error ? err.message : 'Unknown error'}`,
        });
      } finally {
        setRollingBack(false);
      }
    },
    [fullConfigState, fullOptReport, thresholdConfig, validationStatus, squeeze]
  );

  const handleApproveThreshold = useCallback(
    async (newThr: number) => {
      setApproving(true);
      try {
        await approveThreshold(
          newThr,
          'user',
          `Approved recommended threshold ${newThr}/100 via Institutional Dashboard`
        );
        thresholdConfig.refresh();
        backtestReport.refresh();
        validationStatus.refresh();
        squeeze.refresh();
      } finally {
        setApproving(false);
      }
    },
    [thresholdConfig, backtestReport, validationStatus, squeeze]
  );

  // Fallback healthy exchange if default orderbook exchange is down when "All" is chosen
  useEffect(() => {
    if (!selectedExchange && orderbook.data?.data_status === 'UNAVAILABLE' && dataHealth.data) {
      const healthyEx = dataHealth.data.exchanges.find((e) => e.is_healthy)?.exchange;
      if (healthyEx && healthyEx !== orderbookExchange) {
        setOrderbookExchange(healthyEx);
      }
    }
  }, [selectedExchange, orderbook.data, dataHealth.data, orderbookExchange]);

  const handleRefreshAll = useCallback(() => {
    refreshOverview();
    sysHealth.refresh();
    pressure.refresh();
    squeeze.refresh();
    markets.refresh();
    openInterest.refresh();
    funding.refresh();
    orderbook.refresh();
    liquidations.refresh();
    btcKlines.refresh();
    ethKlines.refresh();
    if (!isSelectedBtcOrEth) altKlines.refresh();
    history.refresh();
    mlStatus.refresh();
    signalHistory.refresh();
    dataHealth.refresh();
    validationStatus.refresh();
    validationEvents.refresh();
    validationAudit.refresh();
    thresholdConfig.refresh();
    backtestReport.refresh();
    fullOptReport.refresh();
    fullConfigState.refresh();
  }, [
    refreshOverview,
    sysHealth,
    pressure,
    squeeze,
    markets,
    openInterest,
    funding,
    orderbook,
    liquidations,
    btcKlines,
    ethKlines,
    altKlines,
    isSelectedBtcOrEth,
    history,
    mlStatus,
    signalHistory,
    dataHealth,
    validationStatus,
    validationEvents,
    validationAudit,
    thresholdConfig,
    backtestReport,
    fullOptReport,
    fullConfigState,
  ]);

  const handleSelectSection = (id: string) => {
    setActiveSection(id);
    setMobileMenuOpen(false);
    if (id === 'ai-assistant') {
      setSettings((s) => ({ ...s, showAIAssistant: true }));
      return;
    }
    if (id === 'settings') {
      setSettingsOpen(true);
      return;
    }
    const el = document.getElementById(id);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const handleUpdateSettings = (next: Partial<AppSettings>) => {
    setSettings((prev) => {
      const merged = { ...prev, ...next };
      if (next.defaultSymbol) setSelectedSymbol(next.defaultSymbol);
      if (next.defaultExchange !== undefined) setSelectedExchange(next.defaultExchange);
      if (next.candleInterval) setCandleInterval(next.candleInterval);
      return merged;
    });
  };

  const activeOverviewItem = overview?.markets.find((m) => m.symbol === selectedSymbol);
  const effectiveUpdate = lastUpdate || (overview?.timestamp ? parseUtcDate(overview.timestamp) : null);

  return (
    <div className="terminal-grid-bg flex min-h-screen w-full bg-[#0b0f17] text-slate-100">
      {/* Desktop Left Sidebar */}
      <Sidebar
        activeSection={activeSection}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        onSelectSection={handleSelectSection}
      />

      {/* Mobile Drawer Sidebar */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/70 backdrop-blur-sm"
            onClick={() => setMobileMenuOpen(false)}
          />
          <div className="relative z-10 flex h-full w-64 flex-col border-r border-slate-800 bg-[#0d121d] p-4">
            <div className="mb-4 flex items-center justify-between border-b border-slate-800 pb-3">
              <div className="flex items-center gap-2 font-bold text-cyan-300">
                <Activity className="h-4 w-4" /> LIQ &amp; SQUEEZE
              </div>
              <button
                type="button"
                onClick={() => setMobileMenuOpen(false)}
                className="p-1 text-slate-400"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="space-y-1">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => handleSelectSection(item.id)}
                    className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-xs font-medium ${
                      activeSection === item.id
                        ? 'bg-[#00d4ff]/15 text-[#00f5d4]'
                        : 'text-slate-300 hover:bg-slate-800'
                    }`}
                  >
                    <Icon className="h-4 w-4" />
                    {item.label}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {/* Center Content Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <Header
          selectedSymbol={selectedSymbol}
          onSelectSymbol={setSelectedSymbol}
          selectedExchange={selectedExchange}
          onSelectExchange={setSelectedExchange}
          connectionStatus={connectionStatus}
          exchangesHealthy={sysHealth.data?.exchanges_healthy}
          exchangesTotal={sysHealth.data?.exchanges_total}
          lastUpdate={effectiveUpdate}
          searchQuery={searchQuery}
          onSearchChange={setSearchQuery}
          onRefreshAll={handleRefreshAll}
          onOpenSettings={() => setSettingsOpen(true)}
          onToggleAI={() =>
            setSettings((s) => ({ ...s, showAIAssistant: !s.showAIAssistant }))
          }
          aiOpen={settings.showAIAssistant}
          onOpenMobileMenu={() => setMobileMenuOpen(true)}
        />

        <main className="mx-auto flex w-full max-w-[1600px] flex-1 flex-col gap-5 p-4 lg:p-6">
          {/* Backend Offline Warning */}
          {overviewError && (
            <div className="flex items-center gap-2.5 rounded-xl border border-amber-500/35 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
              <span>
                Telemetry Warning: Backend API error ({overviewError}). Ensure FastAPI server is
                running on port 8000 or check configured VITE_API_BASE_URL.
              </span>
            </div>
          )}

          {/* B. MOST IMPORTANT: Live Market Pressure Signal */}
          <LiveSignal
            symbol={selectedSymbol}
            exchange={selectedExchange}
            pressure={pressure.data}
            wsData={wsSymbols[selectedSymbol]}
            loading={pressure.loading}
            error={pressure.error}
          />

          {/* A. Market Overview Row */}
          <MarketOverview
            overview={overview}
            wsSymbols={wsSymbols}
            selectedSymbol={selectedSymbol}
            onSelectSymbol={setSelectedSymbol}
            searchQuery={searchQuery}
            loading={loadingOverview}
          />

          {/* C. Market Charts Suite */}
          <section className="space-y-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold uppercase tracking-wider text-slate-200">
                Market Charts &amp; Derivatives Curves
              </h2>
              <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-[#111827] p-1 text-[11px]">
                {(['15m', '1h', '4h'] as const).map((iv) => (
                  <button
                    key={iv}
                    type="button"
                    onClick={() => setCandleInterval(iv)}
                    className={`rounded px-2.5 py-0.5 font-mono-num font-semibold transition ${
                      candleInterval === iv
                        ? 'bg-[#00d4ff]/20 text-[#00f5d4]'
                        : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {iv}
                  </button>
                ))}
              </div>
            </div>

            {/* If selected symbol is SOL/XRP/BNB, show dedicated candlestick first */}
            {!isSelectedBtcOrEth && (
              <PriceChart
                title={`${selectedSymbol} Perpetual Candlestick`}
                symbol={selectedSymbol}
                klines={altKlines.data}
                loading={altKlines.loading}
                height={320}
                highlight
              />
            )}

            {/* Required BTC + ETH Candlestick Charts */}
            <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <PriceChart
                title="BTC / USDT Perpetual Candlestick"
                symbol="BTCUSDT"
                klines={btcKlines.data}
                loading={btcKlines.loading}
                height={290}
                highlight={selectedSymbol === 'BTCUSDT'}
              />
              <PriceChart
                title="ETH / USDT Perpetual Candlestick"
                symbol="ETHUSDT"
                klines={ethKlines.data}
                loading={ethKlines.loading}
                height={290}
                highlight={selectedSymbol === 'ETHUSDT'}
              />
            </div>

            {/* Volume + Price Momentum */}
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <VolumeChart symbol={selectedSymbol} klines={activeKlines} />
              <MomentumChart symbol={selectedSymbol} klines={activeKlines} />
            </div>

            {/* Open Interest + Funding Rate */}
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <OpenInterestChart
                symbol={selectedSymbol}
                openInterest={openInterest.data}
                history={history.data}
                priceChangePct={
                  wsSymbols[selectedSymbol]?.price_change_pct_24h ??
                  activeOverviewItem?.price_change_pct_24h
                }
              />
              <FundingRateChart symbol={selectedSymbol} funding={funding.data} />
            </div>
          </section>

          {/* D & F. Asymmetric Liquidity OrderBook (5 cols) + Short-Squeeze Detector (7 cols) */}
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
            <div className="xl:col-span-5">
              <OrderBook
                symbol={selectedSymbol}
                orderbookExchange={orderbookExchange}
                onSelectOrderbookExchange={setOrderbookExchange}
                orderbook={orderbook.data}
                loading={orderbook.loading}
              />
            </div>
            <div className="xl:col-span-7">
              <SqueezePanel
                symbol={selectedSymbol}
                squeeze={squeeze.data}
                loading={squeeze.loading}
              />
            </div>
          </div>

          {/* Centralized Signal Validation & Separated Audit Gate */}
          <SignalValidationPanel
            symbol={selectedSymbol}
            validation={validationStatus.data}
            events={validationEvents.data}
            audit={validationAudit.data}
            auditCategory={auditCategory}
            onChangeAuditCategory={setAuditCategory}
            loading={validationStatus.loading}
          />

          {/* Historical Signal Strength Analytics, Backtesting & Adaptive Threshold Discovery */}
          <ThresholdAnalyticsPanel
            report={backtestReport.data}
            thresholdConfig={thresholdConfig.data}
            optimizing={optimizing}
            approving={approving}
            onRunOptimization={handleRunOptimization}
            onApproveThreshold={handleApproveThreshold}
          />

          {/* Advanced 8-Phase Full 6-Condition Parameter Optimization Center */}
          <OptimizationCenter
            report={fullOptReport.data}
            configState={fullConfigState.data}
            reconstructing={reconstructing}
            backfilling={backfilling}
            optimizing={fullOptimizing}
            approving={fullApproving}
            rollingBack={rollingBack}
            actionFeedback={optFeedback}
            onReconstruct={handleReconstructHistorical}
            onBackfillOutcomes={handleBackfillOutcomes}
            onRunOptimization={handleRunFullOptimization}
            onApproveConfig={handleApproveFullConfig}
            onRollback={handleRollbackConfig}
          />

          {/* E & G. Liquidation Monitor (6 cols) + Exchange Comparison (6 cols) */}
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
            <div className="xl:col-span-6">
              <LiquidationFeed
                symbol={selectedSymbol}
                data={liquidations.data}
                loading={liquidations.loading}
                page={liqPage}
                onPageChange={setLiqPage}
              />
            </div>
            <div className="xl:col-span-6">
              <ExchangeCompare
                symbol={selectedSymbol}
                markets={markets.data}
                openInterest={openInterest.data}
                funding={funding.data}
              />
            </div>
          </div>

          {/* Historical Analytics & Experimental ML Status */}
          <HistoricalAnalytics
            symbol={selectedSymbol}
            exchange={selectedExchange}
            history={history.data}
            mlStatus={mlStatus.data}
            loadingHistory={history.loading}
          />

          {/* H. Mandatory Recent Signals History */}
          <SignalHistory
            data={signalHistory.data}
            loading={signalHistory.loading}
            filters={signalFilters}
            onChangeFilters={(next) =>
              setSignalFilters((prev) => ({ ...prev, ...next }))
            }
            onResetFilters={() =>
              setSignalFilters({
                symbol: '',
                signalType: '',
                exchange: '',
                start: '',
                end: '',
                page: 1,
              })
            }
          />

          {/* Data Health Matrix */}
          <DataHealth
            selectedSymbol={selectedSymbol}
            health={dataHealth.data}
            loading={dataHealth.loading}
          />

          {/* Footer Disclaimer */}
          <footer className="border-t border-slate-800/80 py-4 text-center text-[11px] text-slate-500">
            AI Liquidation &amp; Short-Squeeze Detector • Read-Only Educational &amp; Market Research
            Terminal • Zero Trade Execution • Not Financial Advice.
          </footer>
        </main>
      </div>

      {/* I. Right-Side AI Copilot Dock */}
      <AIAssistant
        symbol={selectedSymbol}
        exchange={selectedExchange}
        isOpen={settings.showAIAssistant}
        onClose={() => setSettings((s) => ({ ...s, showAIAssistant: false }))}
      />

      {/* Settings Modal */}
      <SettingsPanel
        isOpen={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        settings={settings}
        onUpdateSettings={handleUpdateSettings}
      />
    </div>
  );
};

export default Dashboard;
