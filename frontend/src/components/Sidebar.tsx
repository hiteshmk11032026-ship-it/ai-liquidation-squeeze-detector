import React from 'react';
import {
  Activity,
  BarChart3,
  Bot,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Flame,
  GitCompare,
  HeartPulse,
  History,
  Layers,
  LayoutDashboard,
  Settings,
  ShieldCheck,
  Sliders,
  Zap,
} from 'lucide-react';

export interface NavItem {
  id: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

export const NAV_ITEMS: NavItem[] = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'live-markets', label: 'Live Markets', icon: BarChart3 },
  { id: 'liquidity-monitor', label: 'Liquidity Monitor', icon: Layers },
  { id: 'liquidation-monitor', label: 'Liquidation Monitor', icon: Flame },
  { id: 'squeeze-detector', label: 'Squeeze Detector', icon: Zap },
  { id: 'signal-validation', label: 'Signal Validation', icon: ShieldCheck },
  { id: 'threshold-analytics', label: 'Threshold Optimizer', icon: Sliders },
  { id: 'parameter-optimization', label: 'Parameter Center', icon: Cpu },
  { id: 'exchange-comparison', label: 'Exchange Comparison', icon: GitCompare },
  { id: 'historical-analytics', label: 'Historical Analytics', icon: History },
  { id: 'ai-assistant', label: 'AI Assistant', icon: Bot },
  { id: 'data-health', label: 'Data Health', icon: HeartPulse },
  { id: 'settings', label: 'Settings', icon: Settings },
];

interface SidebarProps {
  activeSection: string;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onSelectSection: (id: string) => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  activeSection,
  collapsed,
  onToggleCollapse,
  onSelectSection,
}) => {
  return (
    <aside
      className={`sticky top-0 z-30 hidden h-screen shrink-0 flex-col border-r border-slate-800/80 bg-[#0d121d]/95 backdrop-blur-md transition-all duration-200 lg:flex ${
        collapsed ? 'w-[72px]' : 'w-[236px]'
      }`}
    >
      {/* Brand header */}
      <div className="flex h-16 items-center justify-between border-b border-slate-800/80 px-4">
        <div className="flex items-center gap-2.5 overflow-hidden">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-[#00d4ff]/20 via-[#00f5d4]/10 to-[#8b5cf6]/25 ring-1 ring-[#00d4ff]/35">
            <Activity className="h-5 w-5 text-[#00d4ff]" />
          </div>
          {!collapsed && (
            <div className="min-w-0">
              <div className="truncate text-xs font-bold tracking-wider text-slate-100">
                LIQ &amp; SQUEEZE
              </div>
              <div className="truncate text-[10px] font-medium text-[#00d4ff]/80">
                INTELLIGENCE TERMINAL
              </div>
            </div>
          )}
        </div>
        <button
          type="button"
          onClick={onToggleCollapse}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          className="rounded-md p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-cyan-300"
        >
          {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
        </button>
      </div>

      {/* Nav links */}
      <nav className="flex-1 space-y-1 overflow-y-auto px-2.5 py-4">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = activeSection === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelectSection(item.id)}
              title={collapsed ? item.label : undefined}
              className={`group flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-[13px] font-medium transition ${
                isActive
                  ? 'border border-[#00d4ff]/30 bg-gradient-to-r from-[#00d4ff]/15 to-[#8b5cf6]/10 text-[#00f5d4] shadow-[0_0_16px_-4px_rgba(0,212,255,0.25)]'
                  : 'border border-transparent text-slate-400 hover:bg-slate-800/60 hover:text-slate-100'
              }`}
            >
              <Icon
                className={`h-4 w-4 shrink-0 ${
                  isActive ? 'text-[#00d4ff]' : 'text-slate-400 group-hover:text-cyan-300'
                }`}
              />
              {!collapsed && <span className="truncate">{item.label}</span>}
            </button>
          );
        })}
      </nav>

      {/* Read-only compliance badge */}
      <div className="border-t border-slate-800/80 p-3">
        <div
          className={`flex items-center gap-2 rounded-lg border border-emerald-500/20 bg-emerald-500/5 px-2.5 py-2 ${
            collapsed ? 'justify-center' : ''
          }`}
          title="Read-only analytics mode: no trade execution or API keys"
        >
          <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-400" />
          {!collapsed && (
            <div className="min-w-0">
              <div className="text-[11px] font-semibold text-emerald-300">READ-ONLY MODE</div>
              <div className="truncate text-[10px] text-slate-400">No Trading • Public Feeds</div>
            </div>
          )}
        </div>
      </div>
    </aside>
  );
};

export default Sidebar;
