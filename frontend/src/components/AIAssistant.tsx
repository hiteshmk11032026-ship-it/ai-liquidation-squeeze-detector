import React, { useState } from 'react';
import { AlertTriangle, Bot, Send, Sparkles, X } from 'lucide-react';
import type { AIExplanation } from '../types';
import { askAI } from '../services/api';
import { formatShortTime } from '../charts/chartUtils';
import StatusBadge from './StatusBadge';

interface ChatTurn {
  id: string;
  question: string;
  response?: AIExplanation;
  error?: string;
}

interface AIAssistantProps {
  symbol: string;
  exchange: string;
  isOpen: boolean;
  onClose: () => void;
}

const SUGGESTED_QUESTIONS = [
  'Why is buying pressure higher or neutral?',
  'Explain current Open Interest.',
  'Compare Binance and Bybit.',
  'What changed in the last 24 hours?',
  'Explain liquidation activity and zones.',
  'Why was this squeeze condition detected?',
];

export const AIAssistant: React.FC<AIAssistantProps> = ({
  symbol,
  exchange,
  isOpen,
  onClose,
}) => {
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [turns, setTurns] = useState<ChatTurn[]>([]);

  if (!isOpen) return null;

  const submitQuestion = async (questionText: string) => {
    const q = questionText.trim();
    if (!q || loading) return;

    const turnId = `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    setTurns((prev) => [...prev, { id: turnId, question: q }]);
    setInput('');
    setLoading(true);

    try {
      const res = await askAI({
        question: q,
        symbol,
        exchange: exchange || undefined,
      });
      setTurns((prev) =>
        prev.map((t) => (t.id === turnId ? { ...t, response: res } : t))
      );
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Unable to reach AI explanation engine';
      setTurns((prev) => prev.map((t) => (t.id === turnId ? { ...t, error: msg } : t)));
    } finally {
      setLoading(false);
    }
  };

  return (
    <aside
      id="ai-assistant"
      className="fixed inset-y-0 right-0 z-40 flex w-full flex-col border-l border-slate-800 bg-[#0d121d]/98 shadow-2xl backdrop-blur-lg sm:w-[370px] 2xl:sticky 2xl:top-0 2xl:z-20 2xl:h-screen 2xl:w-[350px] 2xl:shrink-0"
    >
      {/* Header */}
      <div className="flex h-16 items-center justify-between border-b border-slate-800 px-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-violet-500/40 bg-violet-500/15">
            <Bot className="h-4 w-4 text-violet-300" />
          </div>
          <div>
            <div className="text-xs font-bold uppercase tracking-wider text-slate-100">
              AI Market Copilot
            </div>
            <div className="text-[10px] text-slate-400">
              Rule-Based Telemetry Q&amp;A • Zero Paid API
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close AI Assistant"
          className="rounded-md p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Suggested Prompts */}
      <div className="border-b border-slate-800/80 bg-[#0b0f17]/60 p-3">
        <div className="mb-2 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-[#00d4ff]">
          <Sparkles className="h-3 w-3" /> Quick Telemetry Queries ({symbol})
        </div>
        <div className="flex flex-wrap gap-1.5">
          {SUGGESTED_QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              disabled={loading}
              onClick={() => submitQuestion(q)}
              className="rounded-md border border-slate-800 bg-[#151c2c] px-2 py-1 text-left text-[10px] text-slate-300 transition hover:border-[#00d4ff]/40 hover:text-[#00f5d4] disabled:opacity-50"
            >
              {q}
            </button>
          ))}
        </div>
      </div>

      {/* Conversation History */}
      <div className="flex-1 space-y-3 overflow-y-auto p-3.5 text-xs">
        {turns.length === 0 ? (
          <div className="rounded-xl border border-slate-800/80 bg-[#111827]/70 p-4 text-slate-400">
            <p className="font-semibold text-slate-200">On-Demand Intelligence Grounded in Live Data</p>
            <p className="mt-1.5 text-[11px] leading-relaxed">
              Ask about <strong>{symbol}</strong> pressure scores, Open Interest regimes,
              Binance/Bybit/OKX differences, liquidation feeds, or short-squeeze conditions. Missing
              feeds are explicitly reported without fabrication.
            </p>
          </div>
        ) : (
          turns.map((t) => (
            <div key={t.id} className="space-y-2">
              <div className="ml-6 rounded-xl rounded-tr-sm border border-[#00d4ff]/25 bg-[#00d4ff]/10 px-3 py-2 text-slate-100">
                {t.question}
              </div>

              {t.error ? (
                <div className="mr-4 flex items-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-[11px] text-rose-200">
                  <AlertTriangle className="h-4 w-4 shrink-0" />
                  <span>{t.error}</span>
                </div>
              ) : t.response ? (
                <div className="mr-3 rounded-xl rounded-tl-sm border border-slate-800 bg-[#151c2c] p-3 text-[11px] leading-relaxed text-slate-200">
                  <div className="mb-2 flex items-center justify-between gap-2 border-b border-slate-800 pb-1.5">
                    <StatusBadge status={t.response.data_status} compact />
                    <span className="font-mono-num text-[10px] text-slate-400">
                      Conf{' '}
                      {Math.round(
                        t.response.confidence <= 1
                          ? t.response.confidence * 100
                          : t.response.confidence
                      )}
                      % • {formatShortTime(t.response.timestamp)}
                    </span>
                  </div>

                  <p className="whitespace-pre-line">{t.response.answer}</p>

                  {t.response.missing_data && t.response.missing_data.length > 0 && (
                    <div className="mt-2.5 rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1.5 text-[10px] text-amber-200">
                      <strong>Missing / Unavailable:</strong>{' '}
                      {t.response.missing_data.join('; ')}
                    </div>
                  )}

                  {t.response.sources && t.response.sources.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {t.response.sources.map((src) => (
                        <span
                          key={src}
                          className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono-num text-[9px] text-cyan-300"
                        >
                          {src}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <div className="mr-4 rounded-xl border border-slate-800 bg-[#151c2c] p-3 text-[11px] text-slate-400">
                  Querying real-time market cache &amp; SQL analytics...
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {/* Input Form */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submitQuestion(input);
        }}
        className="border-t border-slate-800 p-3"
      >
        <div className="flex items-center gap-2 rounded-xl border border-slate-700/80 bg-[#111827] px-3 py-2 focus-within:border-[#00d4ff]/60">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={`Ask about ${symbol} signals...`}
            className="flex-1 bg-transparent text-xs text-slate-100 placeholder-slate-500 outline-none"
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            aria-label="Send question"
            className="rounded-lg bg-[#00d4ff]/20 p-1.5 text-[#00f5d4] transition hover:bg-[#00d4ff]/30 disabled:opacity-40"
          >
            <Send className="h-3.5 w-3.5" />
          </button>
        </div>
      </form>
    </aside>
  );
};

export default AIAssistant;
