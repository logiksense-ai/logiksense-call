import React from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Card, CardHeader, EmptyState, ErrorState, Spinner } from '../ui';
import {
  LEAD_STATUS_LABELS,
  LEAD_STATUS_TONES,
  OUTCOME_LABELS,
  OUTCOME_TONES,
  formatNumber,
} from '../../lib/format';
import { isModuleEnabled } from '../../lib/productSurface';

/**
 * Charts, drawn from the data.
 *
 * The previous dashboard imported `recharts` and then rendered two permanent
 * "data will appear here" panels, because no endpoint produced a series. The
 * funnel beside them drew fixed bar widths — 100%, 90%, 70%, 50%, 30% —
 * regardless of the numbers printed next to them, so zero voicemails against a
 * thousand leads still drew a bar half the width of the total.
 *
 * Here every mark is placed by a scale and every label names a value the chart
 * actually reaches.
 */

/**
 * Chart colours come from the same tones the badges use (lib/format), resolved
 * to the theme's tokens — so an outcome is the same colour as a bar, a badge
 * and a dot, in either theme.
 */
const TONE_COLOURS = {
  positive: 'hsl(var(--success))',
  info: 'hsl(var(--info))',
  caution: 'hsl(var(--warning))',
  critical: 'hsl(var(--destructive))',
  neutral: 'hsl(var(--chart-muted))',
};

const toneColour = (tone) => TONE_COLOURS[tone] || TONE_COLOURS.neutral;

const SERIES = {
  primary: 'hsl(var(--chart-1))',
  muted: 'hsl(var(--chart-muted))',
};

const AXIS_STYLE = {
  fontSize: 11,
  fill: 'hsl(var(--muted-foreground))',
};

function ChartTooltip({ active, payload, label, formatter }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-border bg-popover px-3 py-2 text-xs shadow-popover">
      {label && <p className="mb-1 font-medium">{label}</p>}
      {payload.map((entry) => (
        <p key={entry.dataKey || entry.name} className="flex items-center gap-2">
          <span
            className="h-2 w-2 rounded-full"
            style={{ backgroundColor: entry.color || entry.payload?.fill }}
            aria-hidden
          />
          <span className="text-muted-foreground">{entry.name}:</span>
          <span className="font-medium tabular-nums">
            {formatter ? formatter(entry.value) : formatNumber(entry.value)}
          </span>
        </p>
      ))}
    </div>
  );
}

/** Wraps the three states every chart shares, so no panel invents its own. */
function ChartFrame({ title, description, actions, isLoading, error, onRetry, isEmpty, emptyState, children }) {
  return (
    <Card className="flex h-full flex-col">
      <CardHeader title={title} description={description} actions={actions} />
      <div className="min-w-0 flex-1 p-2 sm:p-4">
        {error ? (
          <ErrorState error={error} onRetry={onRetry} />
        ) : isLoading ? (
          <Spinner label="Loading chart" />
        ) : isEmpty ? (
          emptyState
        ) : (
          children
        )}
      </div>
    </Card>
  );
}

function bucketLabel(bucket, granularity) {
  const date = new Date(bucket);
  if (Number.isNaN(date.getTime())) return bucket;
  if (granularity === 'hour') {
    return date.toLocaleTimeString(undefined, { hour: 'numeric' });
  }
  return date.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

export function CallVolumeChart({ series, granularity = 'day', isLoading, error, onRetry, actions }) {
  const data = (series || []).map((point) => ({
    ...point,
    label: bucketLabel(point.bucket, granularity),
    notConnected: Math.max(0, point.calls - point.connected),
  }));

  return (
    <ChartFrame
      title="Call volume"
      description="Calls placed, and how many reached the destination."
      actions={actions}
      isLoading={isLoading}
      error={error}
      onRetry={onRetry}
      isEmpty={!data.length}
      emptyState={
        <EmptyState
          title="No calls in this period"
          description={
            isModuleEnabled('human_calling')
              ? 'Start a campaign or place a call from the dialer, and volume will appear here.'
              : 'Start a campaign or place a call, and volume will appear here.'
          }
        />
      }
    >
      <ResponsiveContainer width="100%" height={280}>
        <AreaChart data={data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
          <defs>
            <linearGradient id="connectedFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={SERIES.primary} stopOpacity={0.28} />
              <stop offset="100%" stopColor={SERIES.primary} stopOpacity={0} />
            </linearGradient>
            <linearGradient id="otherFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={SERIES.muted} stopOpacity={0.18} />
              <stop offset="100%" stopColor={SERIES.muted} stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" vertical={false} />
          <XAxis dataKey="label" tick={AXIS_STYLE} tickLine={false} axisLine={false} />
          <YAxis tick={AXIS_STYLE} tickLine={false} axisLine={false} allowDecimals={false} width={44} />
          <Tooltip content={<ChartTooltip />} cursor={{ stroke: 'hsl(var(--border))' }} />
          <Area
            type="monotoneX"
            dataKey="connected"
            name="Reached destination"
            stackId="calls"
            stroke={SERIES.primary}
            fill="url(#connectedFill)"
            strokeWidth={2}
          />
          <Area
            type="monotoneX"
            dataKey="notConnected"
            name="Did not connect"
            stackId="calls"
            stroke={SERIES.muted}
            fill="url(#otherFill)"
            strokeWidth={1.5}
          />
        </AreaChart>
      </ResponsiveContainer>
    </ChartFrame>
  );
}

/**
 * Outcome breakdown.
 *
 * Bars are proportional to their counts, so the picture and the numbers agree.
 */
export function OutcomeBreakdown({ outcomes, isLoading, error, onRetry }) {
  const data = (outcomes || []).map((row) => ({
    ...row,
    label: row.label || OUTCOME_LABELS[row.outcome] || row.outcome,
    fill: toneColour(OUTCOME_TONES[row.outcome]),
  }));

  return (
    <ChartFrame
      title="How calls ended"
      description="Every completed call, grouped by what actually happened."
      isLoading={isLoading}
      error={error}
      onRetry={onRetry}
      isEmpty={!data.length}
      emptyState={
        <EmptyState
          title="No completed calls yet"
          description="Outcomes appear once calls finish and the provider reports on them."
        />
      }
    >
      <ResponsiveContainer width="100%" height={Math.max(220, data.length * 44)}>
        <BarChart
          data={data}
          layout="vertical"
          margin={{ top: 4, right: 24, left: 4, bottom: 4 }}
          barCategoryGap={10}
        >
          <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" horizontal={false} />
          <XAxis type="number" tick={AXIS_STYLE} tickLine={false} axisLine={false} allowDecimals={false} />
          <YAxis
            type="category"
            dataKey="label"
            tick={AXIS_STYLE}
            tickLine={false}
            axisLine={false}
            width={150}
          />
          <Tooltip content={<ChartTooltip />} cursor={{ fill: 'hsl(var(--accent))', opacity: 0.4 }} />
          <Bar dataKey="calls" name="Calls" radius={[0, 4, 4, 0]} maxBarSize={22}>
            {data.map((entry) => (
              <Cell key={entry.outcome} fill={entry.fill} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </ChartFrame>
  );
}

/**
 * Campaign progress.
 *
 * A proportional bar per lead state. Unlike the funnel it replaces, the widths
 * are the values.
 */
export function LeadProgressBar({ leadsByStatus, total, legend = true }) {
  if (!total) return null;

  const order = ['completed', 'exhausted', 'failed', 'suppressed', 'cancelled', 'dialing', 'queued', 'pending'];
  const segments = order
    .map((status) => ({ status, count: leadsByStatus?.[status] || 0 }))
    .filter((segment) => segment.count > 0);

  return (
    <div className="space-y-2">
      <div
        className="flex h-1.5 w-full gap-px overflow-hidden rounded-full bg-muted"
        role="img"
        aria-label={segments.map((segment) => `${LEAD_STATUS_LABELS[segment.status]}: ${segment.count}`).join(', ')}
      >
        {segments.map((segment) => (
          <div
            key={segment.status}
            // Width is the share of the total, so the bar cannot disagree with
            // the legend beneath it.
            style={{
              width: `${(segment.count / total) * 100}%`,
              backgroundColor: toneColour(LEAD_STATUS_TONES[segment.status]),
            }}
            title={`${LEAD_STATUS_LABELS[segment.status]}: ${segment.count}`}
          />
        ))}
      </div>
      {legend && (
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {segments.map((segment) => (
            <span key={segment.status} className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: toneColour(LEAD_STATUS_TONES[segment.status]) }}
                aria-hidden
              />
              {LEAD_STATUS_LABELS[segment.status]}
              <span className="font-medium tabular-nums text-foreground">{segment.count}</span>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
