import React, { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ArrowDownRight, ArrowUpRight, Check, ExternalLink, Minus, Wallet } from 'lucide-react';
import { billing as billingApi } from '../api/endpoints';
import { useAuth } from '../auth/AuthProvider';
import { useMutation, usePagination, useQuery } from '../hooks/useApi';
import StandingNotice from '../components/billing/StandingNotice';
import {
  Badge,
  Button,
  Callout,
  Card,
  CardHeader,
  DataTable,
  EmptyState,
  ErrorState,
  PageHeader,
  Pagination,
  Spinner,
  Stat,
} from '../components/ui';
import { cn } from '../lib/utils';
import { formatCurrency, formatDate, formatDateTime, formatNumber } from '../lib/format';

/**
 * Billing: the organisation's plan, this period's minutes, prepaid credit, and
 * the ledger.
 *
 * Buying happens on the payment provider's hosted page. This screen never
 * changes a balance itself: credit and plan changes appear once the provider
 * confirms payment to the server, which is why returning here says
 * "being confirmed" rather than "done".
 */

const TRANSACTION_LABELS = {
  topup: 'Credit added',
  usage: 'Call',
  refund: 'Refund',
  adjustment: 'Adjustment',
};

const STATUS_TONES = {
  completed: 'positive',
  pending: 'caution',
  failed: 'critical',
  reversed: 'neutral',
};

const STATUS_LABELS = {
  completed: 'Charged',
  pending: 'Held',
  failed: 'Failed',
  reversed: 'Not charged',
};

const RETURN_NOTICES = {
  plan: { tone: 'success', title: 'Thanks — your plan is being confirmed', body: 'It switches over here as soon as the payment clears, usually within a minute.' },
  credit: { tone: 'success', title: 'Thanks — your credit is being confirmed', body: 'It appears in your balance as soon as the payment clears, usually within a minute.' },
  cancelled: { tone: 'neutral', title: 'Checkout cancelled', body: 'Nothing was charged.' },
};

function goTo(result) {
  window.location.assign(result.url);
}

export default function BillingPage() {
  const { hasRole } = useAuth();
  const isAdmin = hasRole('admin');
  const page = usePagination(25);
  const [searchParams] = useSearchParams();
  const returned = RETURN_NOTICES[searchParams.get('checkout')];

  // After checkout the confirmation arrives on its own; watch for it briefly.
  const [awaitingPayment, setAwaitingPayment] = useState(returned?.tone === 'success');
  useEffect(() => {
    if (!awaitingPayment) return undefined;
    const timer = setTimeout(() => setAwaitingPayment(false), 2 * 60 * 1000);
    return () => clearTimeout(timer);
  }, [awaitingPayment]);

  const account = useQuery(({ signal }) => billingApi.account({ signal }), {
    pollMs: awaitingPayment ? 5000 : 0,
  });
  const transactions = useQuery(
    ({ signal }) => billingApi.transactions({ limit: page.limit, offset: page.offset }, { signal }),
    { deps: [page.limit, page.offset] },
  );

  const buyPlan = useMutation(billingApi.checkoutPlan, { onSuccess: goTo });
  const buyCredit = useMutation(billingApi.checkoutCredit, { onSuccess: goTo });
  const portal = useMutation(billingApi.portal, { onSuccess: goTo });
  const actionError = buyPlan.error || buyCredit.error || portal.error;

  const data = account.data;
  const managed = data?.mode === 'managed';

  return (
    <>
      <PageHeader
        title="Billing"
        description={
          managed
            ? 'Calling is invoiced to your organisation. Usage is below.'
            : 'Your plan, this month’s minutes, and credit for calling beyond them.'
        }
        actions={
          isAdmin && data?.can_manage_billing ? (
            <Button variant="outline" onClick={() => portal.mutate().catch(() => {})} isPending={portal.isPending}>
              Manage billing
              <ExternalLink aria-hidden />
            </Button>
          ) : null
        }
      />

      <ErrorState error={account.error} onRetry={account.refetch} />
      {actionError && <ErrorState error={actionError} />}

      {returned && (
        <Callout tone={returned.tone} title={returned.title}>
          {returned.body}
        </Callout>
      )}

      {account.isInitialLoad ? (
        <Spinner label="Loading billing" />
      ) : data ? (
        <>
          <StandingNotice account={data} isAdmin={isAdmin} />
          <Summary account={data} />

          {!managed && (
            <>
              <Plans account={data} isAdmin={isAdmin} buy={buyPlan} />
              <Credit account={data} isAdmin={isAdmin} buy={buyCredit} />
            </>
          )}

          <HowCharging account={data} />
        </>
      ) : null}

      <Card>
        <CardHeader title="Transactions" description="Every charge and credit, with the call it belongs to." />
        {transactions.error ? (
          <div className="p-4">
            <ErrorState error={transactions.error} onRetry={transactions.refetch} />
          </div>
        ) : transactions.isInitialLoad ? (
          <Spinner label="Loading transactions" />
        ) : (
          <>
            <DataTable
              columns={ledgerColumns(data?.currency)}
              rows={transactions.data?.items || []}
              emptyState={
                <EmptyState
                  icon={Wallet}
                  title="Nothing charged yet"
                  description="Charges and credit appear here as they happen."
                />
              }
            />
            <Pagination
              total={transactions.data?.total || 0}
              limit={page.limit}
              offset={page.offset}
              onNext={page.next}
              onPrevious={page.previous}
            />
          </>
        )}
      </Card>
    </>
  );
}

function Summary({ account }) {
  const { usage, plan, currency } = account;
  const managed = account.mode === 'managed';
  const share = usage.included_minutes > 0 ? Math.min(usage.used_minutes / usage.included_minutes, 1) : 1;
  const exhausted = !managed && usage.remaining_minutes === 0;

  return (
    <div className="grid gap-4 sm:grid-cols-3">
      {managed ? (
        <Stat
          label="Invoiced rate"
          value={`${formatCurrency(account.invoiced_rate_per_minute, currency)} / min`}
          hint="Connected time, rounded up to the minute"
        />
      ) : (
        <Stat
          label="Plan"
          value={plan?.name}
          hint={plan?.monthly_price != null ? `${formatCurrency(plan.monthly_price, plan.currency)} a month` : null}
        />
      )}

      <Card className="p-4">
        <p className="text-xs font-medium text-muted-foreground">Minutes this period</p>
        <p className="mt-2 text-2xl font-semibold tabular-nums tracking-tight">
          {formatNumber(usage.used_minutes)}
          {!managed && (
            <span className="text-base font-normal text-muted-foreground"> of {formatNumber(usage.included_minutes)}</span>
          )}
        </p>
        {!managed && (
          <div
            className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted"
            role="progressbar"
            aria-label="Included minutes used"
            aria-valuemin={0}
            aria-valuemax={usage.included_minutes}
            aria-valuenow={Math.min(usage.used_minutes, usage.included_minutes)}
          >
            <div
              className={cn('h-full rounded-full', exhausted ? 'bg-destructive' : share > 0.8 ? 'bg-warning' : 'bg-primary')}
              style={{ width: `${share * 100}%` }}
            />
          </div>
        )}
        <p className="mt-1 text-xs text-muted-foreground">
          {formatDate(usage.period_start)} – {formatDate(usage.period_end)}
        </p>
      </Card>

      <Stat
        label="Credit"
        value={formatCurrency(account.credit_balance, currency)}
        hint={
          managed
            ? 'Not used while invoiced'
            : plan?.overage_per_minute != null
              ? `Pays for minutes past the plan, at ${formatCurrency(plan.overage_per_minute, currency)} / min`
              : 'This plan stops at its minutes; upgrade to call beyond them'
        }
      />
    </div>
  );
}

function Plans({ account, isAdmin, buy }) {
  if (!account.plans.length) return null;
  const current = account.plan?.code;

  return (
    <Card>
      <CardHeader
        title="Plans"
        description={
          account.subscribed
            ? 'Change or cancel your plan in Manage billing; the difference is prorated.'
            : 'Prices include GST and renew monthly. Cancel any time.'
        }
      />
      <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        {account.plans.map((plan) => {
          const isCurrent = plan.code === current;
          return (
            <div
              key={plan.code}
              className={cn(
                'flex flex-col rounded-lg border p-4',
                isCurrent ? 'border-primary bg-primary/5' : 'border-border',
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <p className="font-semibold">{plan.name}</p>
                {isCurrent && <Badge tone="info">Current</Badge>}
              </div>
              <p className="mt-2 text-2xl font-semibold tabular-nums">
                {plan.monthly_price == null ? 'Talk to us' : formatCurrency(plan.monthly_price, plan.currency)}
                {plan.monthly_price != null && (
                  <span className="text-sm font-normal text-muted-foreground"> / month</span>
                )}
              </p>
              <ul className="mt-3 flex-1 space-y-1.5 text-sm">
                <Feature>{formatNumber(plan.included_minutes)} minutes included</Feature>
                <Feature included={plan.overage_per_minute != null}>
                  {plan.overage_per_minute != null
                    ? `Then ${formatCurrency(plan.overage_per_minute, plan.currency)} / min from credit`
                    : 'No calling past the included minutes'}
                </Feature>
                <Feature included={plan.outbound_campaigns}>Outbound campaigns</Feature>
                <Feature>Calls up to {plan.max_call_minutes} minutes</Feature>
              </ul>
              {isAdmin && !isCurrent && plan.purchasable && !account.subscribed && (
                <Button
                  className="mt-4"
                  onClick={() => buy.mutate(plan.code).catch(() => {})}
                  isPending={buy.isPending}
                >
                  Choose {plan.name}
                </Button>
              )}
            </div>
          );
        })}
      </div>
      {!account.payments_available && (
        <p className="px-4 pb-4 text-xs text-muted-foreground">
          Online payment isn’t available yet. Contact us to change your plan.
        </p>
      )}
    </Card>
  );
}

function Feature({ included = true, children }) {
  const Icon = included ? Check : Minus;
  return (
    <li className={cn('flex items-start gap-2', !included && 'text-muted-foreground')}>
      <Icon className={cn('mt-0.5 h-3.5 w-3.5 shrink-0', included ? 'text-success' : '')} aria-hidden />
      <span>{children}</span>
    </li>
  );
}

function Credit({ account, isAdmin, buy }) {
  if (!account.topup_amounts.length || account.plan?.overage_per_minute == null) return null;

  return (
    <Card>
      <CardHeader
        title="Add credit"
        description="Prepaid credit pays for minutes past your plan. It doesn’t expire."
      />
      <div className="flex flex-wrap items-center gap-2 p-4">
        {account.topup_amounts.map((amount) => (
          <Button
            key={amount}
            variant="outline"
            disabled={!isAdmin || !account.payments_available}
            isPending={buy.isPending}
            onClick={() => buy.mutate(amount).catch(() => {})}
          >
            Add {formatCurrency(amount, account.currency)}
          </Button>
        ))}
        {!isAdmin && <span className="text-xs text-muted-foreground">Only an administrator can add credit.</span>}
      </div>
    </Card>
  );
}

function HowCharging({ account }) {
  const managed = account.mode === 'managed';
  return (
    <Card className="p-4 text-sm">
      <p className="font-medium">How charging works</p>
      <ul className="mt-1 space-y-1 text-muted-foreground">
        <li>Minutes are connected time, rounded up to the minute.</li>
        <li>
          A call that never reached the person — no answer, busy, a carrier failure — uses no minutes and
          costs nothing.
        </li>
        {managed ? (
          <li>Your usage is invoiced to your organisation; calling is never paused for credit.</li>
        ) : (
          <>
            <li>Your plan’s minutes are used first and renew each period.</li>
            <li>
              Past them, a few minutes of credit are held when a call starts and the real length is settled
              when it ends.
            </li>
            <li>Campaigns wait on their own when minutes and credit run out, and resume once either is added.</li>
          </>
        )}
      </ul>
    </Card>
  );
}

function ledgerColumns(currency) {
  return [
    {
      key: 'type',
      header: 'Type',
      render: (row) => (
        <div className="flex items-center gap-2">
          {Number(row.amount) > 0 ? (
            <ArrowUpRight className="h-4 w-4 text-success" aria-hidden />
          ) : (
            <ArrowDownRight className="h-4 w-4 text-muted-foreground" aria-hidden />
          )}
          <span>{TRANSACTION_LABELS[row.type] || row.type}</span>
        </div>
      ),
    },
    {
      key: 'description',
      header: 'Detail',
      render: (row) => <span className="text-muted-foreground">{row.description || '—'}</span>,
    },
    {
      key: 'status',
      header: 'Status',
      render: (row) => (
        <Badge tone={STATUS_TONES[row.status] || 'neutral'}>{STATUS_LABELS[row.status] || row.status}</Badge>
      ),
    },
    {
      key: 'created_at',
      header: 'When',
      render: (row) => <span className="text-xs text-muted-foreground">{formatDateTime(row.created_at)}</span>,
    },
    {
      key: 'amount',
      header: 'Amount',
      align: 'right',
      render: (row) => (
        <span className={cn('tabular-nums font-medium', Number(row.amount) > 0 && 'text-success')}>
          {formatCurrency(row.amount, currency)}
        </span>
      ),
    },
  ];
}
