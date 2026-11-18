import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Clock, PhoneCall, PhoneIncoming, Percent, Upload } from 'lucide-react';
import { calls as callsApi, stats as statsApi } from '../api/endpoints';
import { useQuery } from '../hooks/useApi';
import { CallVolumeChart, OutcomeBreakdown } from '../components/charts';
import {
  Badge,
  Button,
  Callout,
  Card,
  CardHeader,
  EmptyState,
  ErrorState,
  PageHeader,
  SegmentedControl,
  Spinner,
  Stat,
} from '../components/ui';
import {
  OUTCOME_LABELS,
  OUTCOME_TONES,
  formatDuration,
  formatNumber,
  formatPercent,
  formatPhone,
  formatRelative,
  formatTalkTime,
  labelFor,
} from '../lib/format';
import { isModuleEnabled } from '../lib/productSurface';

const PERIODS = [
  { days: 7, label: 'Last 7 days', short: '7 days', granularity: 'day' },
  { days: 30, label: 'Last 30 days', short: '30 days', granularity: 'day' },
  { days: 90, label: 'Last 90 days', short: '90 days', granularity: 'week' },
];

const REFRESH_MS = 30_000;

export default function DashboardPage() {
  const [periodDays, setPeriodDays] = useState(30);
  const period = PERIODS.find((item) => item.days === periodDays) || PERIODS[1];

  const overview = useQuery(({ signal }) => statsApi.overview(periodDays, { signal }), {
    deps: [periodDays],
    pollMs: REFRESH_MS,
  });

  const series = useQuery(
    ({ signal }) =>
      statsApi.callSeries({ days: periodDays, granularity: period.granularity }, { signal }),
    { deps: [periodDays, period.granularity], pollMs: REFRESH_MS },
  );

  const outcomes = useQuery(({ signal }) => statsApi.outcomes(periodDays, { signal }), {
    deps: [periodDays],
    pollMs: REFRESH_MS,
  });

  const recent = useQuery(
    ({ signal }) => callsApi.list({ limit: 8, offset: 0 }, { signal }),
    { pollMs: REFRESH_MS },
  );

  const callStats = overview.data?.calls;
  const contactStats = overview.data?.contacts;

  return (
    <>
      <PageHeader
        title="Overview"
        description="Calling activity across your organisation."
        actions={
          <SegmentedControl
            label="Reporting period"
            value={periodDays}
            onChange={setPeriodDays}
            options={PERIODS.map((item) => ({ value: item.days, label: item.short }))}
          />
        }
      />

      <ErrorState error={overview.error} onRetry={overview.refetch} />

      {overview.isInitialLoad ? (
        <Spinner label="Loading overview" />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
            <Stat
              label="Calls placed"
              icon={PhoneCall}
              value={formatNumber(callStats?.total_calls)}
              hint={period.label.toLowerCase()}
            />
            <Stat
              label="Reached destination"
              icon={PhoneIncoming}
              value={formatNumber(callStats?.connected_calls)}
              hint="Answered or reached voicemail"
              tone={callStats?.connected_calls ? 'positive' : 'neutral'}
            />
            <Stat
              label="Answer rate"
              icon={Percent}
              // Null when no attempt has been delivered yet, which renders as
              // an em dash rather than a 0% that reads as catastrophic.
              value={formatPercent(callStats?.answer_rate)}
              hint={
                callStats?.scored_attempts
                  ? `${formatNumber(callStats.scored_attempts)} scored attempts`
                  : 'Not enough calls yet to report a rate'
              }
            />
            <Stat
              label="Talk time"
              icon={Clock}
              value={formatTalkTime(callStats?.talk_seconds)}
              hint="Total connected minutes"
            />
          </div>

          {contactStats?.unreachable > 0 && (
            <Callout
              tone="warning"
              title={`${formatNumber(contactStats.unreachable)} contact${
                contactStats.unreachable === 1 ? '' : 's'
              } cannot be called`}
              action={
                <Button as={Link} to="/contacts?unreachable=1" variant="outline" size="sm">
                  Review them
                </Button>
              }
            >
              Their phone numbers could not be read, so campaigns skip them.
            </Callout>
          )}

          <div className="grid gap-4 lg:grid-cols-3">
            <div className="lg:col-span-2">
              <CallVolumeChart
                series={series.data}
                granularity={period.granularity}
                isLoading={series.isInitialLoad}
                error={series.error}
                onRetry={series.refetch}
              />
            </div>
            <OutcomeBreakdown
              outcomes={outcomes.data}
              isLoading={outcomes.isInitialLoad}
              error={outcomes.error}
              onRetry={outcomes.refetch}
            />
          </div>

          <RecentCalls query={recent} />
        </>
      )}
    </>
  );
}

function RecentCalls({ query }) {
  const rows = query.data?.items || [];

  return (
    <Card>
      <CardHeader
        title="Recent calls"
        description="The most recent attempts across every campaign."
        actions={
          <Button as={Link} to="/calls" variant="outline" size="sm">
            View all
          </Button>
        }
      />

      {query.error ? (
        <div className="p-4">
          <ErrorState error={query.error} onRetry={query.refetch} />
        </div>
      ) : query.isInitialLoad ? (
        <Spinner label="Loading calls" />
      ) : rows.length === 0 ? (
        <EmptyState
          icon={PhoneCall}
          title="No calls yet"
          description={
            isModuleEnabled('human_calling')
              ? 'Import a contact list and start a campaign, or place a single call from the dialer.'
              : 'Import a contact list and start a campaign, or place a single call.'
          }
          action={
            <div className="flex gap-2">
              <Button as={Link} to="/contacts" size="sm">
                <Upload className="h-4 w-4" aria-hidden /> Import contacts
              </Button>
              <Button as={Link} to="/dialer" variant="outline" size="sm">
                {isModuleEnabled('human_calling') ? 'Open dialer' : 'Place a call'}
              </Button>
            </div>
          }
        />
      ) : (
        <ul className="divide-y divide-border">
          {rows.map((call) => (
            <li key={call.id}>
              <Link
                to={`/calls/${call.id}`}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 transition-colors hover:bg-muted/40 sm:px-5"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium tabular-nums">
                    {formatPhone(call.to_number)}
                  </p>
                  <p className="truncate text-xs text-muted-foreground">
                    {call.outcome_label || 'In progress'}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  {call.duration_seconds != null && (
                    <span className="text-xs tabular-nums text-muted-foreground">
                      {formatDuration(call.duration_seconds)}
                    </span>
                  )}
                  {call.outcome && (
                    <Badge tone={OUTCOME_TONES[call.outcome] || 'neutral'}>
                      {labelFor(OUTCOME_LABELS, call.outcome)}
                    </Badge>
                  )}
                  <span className="hidden text-xs text-muted-foreground sm:block">
                    {formatRelative(call.created_at)}
                  </span>
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
