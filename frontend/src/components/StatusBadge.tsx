import React from 'react';
import type { DataStatus } from '../types';
import { DATA_STATUS_META } from '../charts/chartUtils';

interface StatusBadgeProps {
  status?: DataStatus | null;
  labelOverride?: string;
  compact?: boolean;
}

export const StatusBadge: React.FC<StatusBadgeProps> = ({
  status = 'UNAVAILABLE',
  labelOverride,
  compact = false,
}) => {
  const safeStatus: DataStatus = status && DATA_STATUS_META[status] ? status : 'UNAVAILABLE';
  const meta = DATA_STATUS_META[safeStatus];

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border font-mono-num uppercase tracking-wider ${
        compact ? 'px-2 py-0.5 text-[10px]' : 'px-2.5 py-0.5 text-[11px]'
      } ${meta.badgeClass}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${meta.dotClass}`} />
      {labelOverride || meta.label}
    </span>
  );
};

export default StatusBadge;
