import axios, { type AxiosInstance } from 'axios';
import type {
  MarketOverviewResponse,
  MarketListResponse,
  OrderBookData,
  OpenInterestAggregateResponse,
  FundingAggregateResponse,
  LiquidationSummaryResponse,
  HistoricalBackfillResponse,
  SignalData,
  SignalHistoryResponse,
  PressureAnalysis,
  SqueezeAnalysis,
  MLStatusResponse,
  AIExplanation,
  AIExplainRequest,
  DataHealthStatus,
  ExchangeListResponse,
  HistoryResponse,
  KlinesResponse,
  HealthResponse,
  SignalValidationResponse,
  SqueezeEventListResponse,
  ValidationAuditListResponse,
  ThresholdOptimizationReport,
  ThresholdConfigResponse,
  FullOptimizationReport,
  FullConfigStateResponse,
  LiveSqueezeParameters,
  ReconstructHistoricalResponse,
} from '../types';

const rawBase = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim();
function normalizeApiBase(val?: string): string {
  if (!val) return '';
  const trimmed = val.replace(/\/$/, '');
  if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
    return trimmed;
  }
  const proto = trimmed.startsWith('localhost') || trimmed.startsWith('127.') ? 'http://' : 'https://';
  return `${proto}${trimmed}`;
}
export const API_BASE_URL = normalizeApiBase(rawBase);

const api: AxiosInstance = axios.create({
  baseURL: API_BASE_URL,
  timeout: 15000,
  headers: { 'Content-Type': 'application/json' },
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    const msg = error.response?.data?.detail || error.message || 'API request failed';
    console.error(`[API Error] ${error.config?.url}: ${msg}`);
    return Promise.reject(error);
  }
);

export const getHealth = async (): Promise<HealthResponse> => {
  const { data } = await api.get<HealthResponse>('/health');
  return data;
};

export const getOverview = async (): Promise<MarketOverviewResponse> => {
  const { data } = await api.get<MarketOverviewResponse>('/api/v1/overview');
  return data;
};

export const getMarkets = async (
  symbol = 'BTCUSDT',
  exchange?: string
): Promise<MarketListResponse> => {
  const { data } = await api.get<MarketListResponse>('/api/v1/markets', {
    params: { symbol, exchange: exchange || undefined },
  });
  return data;
};

export const getOrderbook = async (
  symbol = 'BTCUSDT',
  exchange = 'binance',
  depth = 20
): Promise<OrderBookData> => {
  const { data } = await api.get<OrderBookData>('/api/v1/orderbook', {
    params: { symbol, exchange, depth },
  });
  return data;
};

export const getKlines = async (
  symbol = 'BTCUSDT',
  exchange?: string,
  interval = '1h',
  limit = 100
): Promise<KlinesResponse> => {
  const { data } = await api.get<KlinesResponse>('/api/v1/klines', {
    params: { symbol, exchange: exchange || undefined, interval, limit },
  });
  return data;
};

export const getOpenInterest = async (
  symbol = 'BTCUSDT',
  exchange?: string
): Promise<OpenInterestAggregateResponse> => {
  const { data } = await api.get<OpenInterestAggregateResponse>('/api/v1/open-interest', {
    params: { symbol, exchange: exchange || undefined },
  });
  return data;
};

export const getFunding = async (
  symbol = 'BTCUSDT',
  exchange?: string
): Promise<FundingAggregateResponse> => {
  const { data } = await api.get<FundingAggregateResponse>('/api/v1/funding', {
    params: { symbol, exchange: exchange || undefined },
  });
  return data;
};

export const getLiquidations = async (
  symbol = 'BTCUSDT',
  exchange?: string,
  page = 1,
  size = 50
): Promise<LiquidationSummaryResponse> => {
  const { data } = await api.get<LiquidationSummaryResponse>('/api/v1/liquidations', {
    params: { symbol, exchange: exchange || undefined, page, size },
  });
  return data;
};

export const getSignals = async (
  symbol?: string,
  signalType?: string,
  exchange?: string,
  limit = 20
): Promise<SignalData[]> => {
  const { data } = await api.get<SignalData[]>('/api/v1/signals', {
    params: {
      symbol: symbol || undefined,
      signal_type: signalType || undefined,
      exchange: exchange || undefined,
      limit,
    },
  });
  return data;
};

export const getSignalHistory = async (
  symbol?: string,
  signalType?: string,
  exchange?: string,
  start?: string,
  end?: string,
  page = 1,
  size = 25
): Promise<SignalHistoryResponse> => {
  const { data } = await api.get<SignalHistoryResponse>('/api/v1/signals/history', {
    params: {
      symbol: symbol || undefined,
      signal_type: signalType || undefined,
      exchange: exchange || undefined,
      start: start || undefined,
      end: end || undefined,
      page,
      size,
    },
  });
  return data;
};

export const getPressureAnalysis = async (
  symbol = 'BTCUSDT',
  exchange?: string
): Promise<PressureAnalysis> => {
  const { data } = await api.get<PressureAnalysis>('/api/v1/analytics/pressure', {
    params: { symbol, exchange: exchange || undefined },
  });
  return data;
};

export const getSqueezeAnalysis = async (
  symbol = 'BTCUSDT',
  exchange?: string
): Promise<SqueezeAnalysis> => {
  const { data } = await api.get<SqueezeAnalysis>('/api/v1/analytics/squeeze', {
    params: { symbol, exchange: exchange || undefined },
  });
  return data;
};

export const getMLStatus = async (symbol = 'BTCUSDT'): Promise<MLStatusResponse> => {
  const { data } = await api.get<MLStatusResponse>('/api/v1/analytics/ml-status', {
    params: { symbol },
  });
  return data;
};

export const askAI = async (request: AIExplainRequest): Promise<AIExplanation> => {
  const { data } = await api.post<AIExplanation>('/api/v1/ai/explain', request);
  return data;
};

export const getDataHealth = async (): Promise<DataHealthStatus> => {
  const { data } = await api.get<DataHealthStatus>('/api/v1/data-health');
  return data;
};

export const getExchanges = async (): Promise<ExchangeListResponse> => {
  const { data } = await api.get<ExchangeListResponse>('/api/v1/exchanges');
  return data;
};

export const getHistory = async (
  symbol = 'BTCUSDT',
  exchange?: string,
  interval = '1h',
  page = 1,
  size = 100
): Promise<HistoryResponse> => {
  const { data } = await api.get<HistoryResponse>('/api/v1/history', {
    params: { symbol, exchange: exchange || undefined, interval, page, size },
  });
  return data;
};

export const getHistoryExportUrl = (
  symbol = 'BTCUSDT',
  exchange?: string,
  limit = 500
): string => {
  const params = new URLSearchParams({ symbol, limit: String(limit) });
  if (exchange) params.set('exchange', exchange);
  return `${API_BASE_URL}/api/v1/history/export?${params.toString()}`;
};

// --- Validation, Event Lifecycle, Audit & Adaptive Threshold Discovery ---
export const getValidationStatus = async (
  symbol = 'BTCUSDT',
  exchange?: string
): Promise<SignalValidationResponse> => {
  const { data } = await api.get<SignalValidationResponse>('/api/v1/validation/status', {
    params: { symbol, exchange: exchange || undefined },
  });
  return data;
};

export const getValidationEvents = async (
  symbol?: string,
  status?: string,
  page = 1,
  size = 20
): Promise<SqueezeEventListResponse> => {
  const { data } = await api.get<SqueezeEventListResponse>('/api/v1/validation/events', {
    params: { symbol: symbol || undefined, status: status || undefined, page, size },
  });
  return data;
};

export const getValidationAudit = async (
  symbol?: string,
  category?: string,
  reasonCode?: string,
  page = 1,
  size = 25
): Promise<ValidationAuditListResponse> => {
  const { data } = await api.get<ValidationAuditListResponse>('/api/v1/validation/audit', {
    params: {
      symbol: symbol || undefined,
      category: category || undefined,
      reason_code: reasonCode || undefined,
      page,
      size,
    },
  });
  return data;
};

export const getThresholdConfig = async (): Promise<ThresholdConfigResponse> => {
  const { data } = await api.get<ThresholdConfigResponse>('/api/v1/validation/threshold');
  return data;
};

export const getBacktestReport = async (
  symbol?: string
): Promise<ThresholdOptimizationReport> => {
  const { data } = await api.get<ThresholdOptimizationReport>('/api/v1/validation/backtest', {
    params: { symbol: symbol || undefined },
  });
  return data;
};

export const runThresholdOptimization = async (
  symbol?: string
): Promise<ThresholdOptimizationReport> => {
  const { data } = await api.post<ThresholdOptimizationReport>(
    '/api/v1/validation/threshold/optimize',
    null,
    { params: { symbol: symbol || undefined }, timeout: 30000 }
  );
  return data;
};

export const approveThreshold = async (
  threshold: number,
  approvedBy = 'user',
  rationale?: string
): Promise<ThresholdConfigResponse> => {
  const { data } = await api.post<ThresholdConfigResponse>(
    '/api/v1/validation/threshold/approve',
    { threshold, approved_by: approvedBy, rationale }
  );
  return data;
};

export const getFullOptimizationReport = async (): Promise<FullOptimizationReport> => {
  const { data } = await api.get<FullOptimizationReport>('/api/v1/optimization/report');
  return data;
};

export const runFullOptimization = async (
  background = false
): Promise<FullOptimizationReport> => {
  const { data } = await api.post<FullOptimizationReport>(
    '/api/v1/optimization/run',
    null,
    { params: { background }, timeout: 60000 }
  );
  return data;
};

export const reconstructHistoricalDataset = async (
  limit15m = 500
): Promise<ReconstructHistoricalResponse> => {
  const { data } = await api.post<ReconstructHistoricalResponse>(
    '/api/v1/optimization/reconstruct',
    null,
    { params: { limit_15m: limit15m }, timeout: 60000 }
  );
  return data;
};

export const backfillHistoricalOutcomes = async (
  dryRun = false,
  forceRepair = false
): Promise<HistoricalBackfillResponse> => {
  const { data } = await api.post<HistoricalBackfillResponse>(
    '/api/v1/optimization/backfill',
    null,
    { params: { dry_run: dryRun, force_repair: forceRepair }, timeout: 60000 }
  );
  return data;
};

export const getFullConfigState = async (): Promise<FullConfigStateResponse> => {
  const { data } = await api.get<FullConfigStateResponse>('/api/v1/optimization/config');
  return data;
};

export const approveFullConfiguration = async (
  parameters: LiveSqueezeParameters,
  rationale?: string,
  approvedBy = 'user',
  metadata?: {
    optimization_version?: string;
    backtest_summary?: Record<string, unknown>;
    validation_summary?: Record<string, unknown>;
  }
): Promise<FullConfigStateResponse> => {
  const { data } = await api.post<FullConfigStateResponse>(
    '/api/v1/optimization/approve',
    {
      parameters,
      approved_by: approvedBy,
      rationale,
      optimization_version: metadata?.optimization_version,
      backtest_summary: metadata?.backtest_summary,
      validation_summary: metadata?.validation_summary,
    }
  );
  return data;
};

export const rollbackFullConfiguration = async (
  targetVersionTag?: string,
  rationale?: string,
  approvedBy = 'user'
): Promise<FullConfigStateResponse> => {
  const { data } = await api.post<FullConfigStateResponse>(
    '/api/v1/optimization/rollback',
    { target_version_tag: targetVersionTag, approved_by: approvedBy, rationale }
  );
  return data;
};

export default api;
