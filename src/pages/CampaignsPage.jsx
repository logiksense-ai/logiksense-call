import React, { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Pause, PhoneCall, Play, Plus, Users } from 'lucide-react';
import { campaigns as campaignsApi, settings as settingsApi } from '../api/endpoints';
import { useMutation, usePagination, useQuery } from '../hooks/useApi';
import { useAuth } from '../auth/AuthProvider';
import { LeadProgressBar } from '../components/charts';
import VoicePicker from '../components/voice/VoicePicker';
import TransferEditor, { transferComplete, transferPayload } from '../components/transfer/TransferEditor';
import AssistantSelect from '../components/assistants/AssistantSelect';
import {
  Badge,
  Button,
  Callout,
  Card,
  CardHeader,
  DataTable,
  Dialog,
  EmptyState,
  ErrorState,
  Field,
  FieldGroup,
  Input,
  PageHeader,
  Pagination,
  Select,
  Spinner,
  Stat,
} from '../components/ui';
import {
  CAMPAIGN_STATUS_LABELS,
  CAMPAIGN_STATUS_TONES,
  LEAD_STATUS_LABELS,
  LEAD_STATUS_TONES,
  OUTCOME_LABELS,
  ENGINE,
  ENGINE_LABELS,
  formatDateTime,
  formatNumber,
  formatPercent,
  formatRelative,
  formatTalkTime,
  labelFor,
} from '../lib/format';

const WEEKDAYS = [
  { value: 1, label: 'Mon' },
  { value: 2, label: 'Tue' },
  { value: 3, label: 'Wed' },
  { value: 4, label: 'Thu' },
  { value: 5, label: 'Fri' },
  { value: 6, label: 'Sat' },
  { value: 7, label: 'Sun' },
];

// ===================================================================== list
export default function CampaignsPage() {
  const { hasRole } = useAuth();
  const navigate = useNavigate();
  const page = usePagination(20);
  const [createOpen, setCreateOpen] = useState(false);

  const query = useQuery(
    ({ signal }) => campaignsApi.list({ limit: page.limit, offset: page.offset }, { signal }),
    { deps: [page.limit, page.offset], pollMs: 20_000 },
  );

  const rows = query.data?.items || [];

  return (
    <>
      <PageHeader
        title="Campaigns"
        description="Outbound calling programmes and their progress."
        actions={
          hasRole('supervisor') && (
            <Button onClick={() => setCreateOpen(true)}>
              <Plus className="h-4 w-4" aria-hidden /> Create campaign
            </Button>
          )
        }
      />

      <ErrorState error={query.error} onRetry={query.refetch} />

      {query.isInitialLoad ? (
        <Spinner label="Loading campaigns" />
      ) : rows.length === 0 ? (
        <Card>
          <EmptyState
            icon={PhoneCall}
            title="No campaigns yet"
            description="A campaign calls a list of contacts with an AI assistant, within the hours you set and at the pace you set."
            action={
              hasRole('supervisor') && (
                <Button onClick={() => setCreateOpen(true)}>
                  <Plus className="h-4 w-4" aria-hidden /> Create a campaign
                </Button>
              )
            }
          />
        </Card>
      ) : (
        <>
          <Card className="overflow-hidden">
            <DataTable
              columns={CAMPAIGN_COLUMNS}
              rows={rows}
              onRowClick={(campaign) => navigate(`/campaigns/${campaign.id}`)}
            />
            <Pagination
              total={query.data?.total || 0}
              limit={page.limit}
              offset={page.offset}
              onNext={page.next}
              onPrevious={page.previous}
            />
          </Card>
        </>
      )}

      <CreateCampaignDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={query.refetch}
      />
    </>
  );
}

/** One row per campaign; the whole row opens it. */
const CAMPAIGN_COLUMNS = [
  {
    key: 'name',
    header: 'Campaign',
    render: (campaign) => (
      <div className="min-w-0">
        <Link
          to={`/campaigns/${campaign.id}`}
          onClick={(event) => event.stopPropagation()}
          className="font-medium hover:underline"
        >
          {campaign.name}
        </Link>
        {campaign.description && (
          <p className="max-w-xs truncate text-xs text-muted-foreground">{campaign.description}</p>
        )}
      </div>
    ),
  },
  {
    key: 'status',
    header: 'Status',
    render: (campaign) => (
      <Badge dot tone={CAMPAIGN_STATUS_TONES[campaign.status]}>
        {labelFor(CAMPAIGN_STATUS_LABELS, campaign.status)}
      </Badge>
    ),
  },
  {
    key: 'provider',
    header: 'Engine',
    render: (campaign) => (
      <span className="text-muted-foreground">{labelFor(ENGINE_LABELS, campaign.provider)}</span>
    ),
  },
  {
    key: 'progress',
    header: 'Progress',
    className: 'w-[22%]',
    render: ({ progress }) =>
      progress?.total_leads > 0 ? (
        <div className="min-w-[8rem] space-y-1">
          <LeadProgressBar leadsByStatus={progress.leads_by_status} total={progress.total_leads} legend={false} />
          <p className="text-xs tabular-nums text-muted-foreground">
            {formatNumber(progress.total_leads - (progress.leads_remaining ?? 0))} of{' '}
            {formatNumber(progress.total_leads)} contacts done
          </p>
        </div>
      ) : (
        <span className="text-xs text-muted-foreground">No contacts yet</span>
      ),
  },
  {
    key: 'calls',
    header: 'Calls placed',
    align: 'right',
    cellClassName: 'tabular-nums',
    render: ({ progress }) => formatNumber(progress?.calls_made),
  },
  {
    key: 'connect',
    header: 'Pick-up rate',
    align: 'right',
    cellClassName: 'tabular-nums',
    // Null until calls have been made — an em dash, not 0%.
    render: ({ progress }) => formatPercent(progress?.connect_rate),
  },
];

// =================================================================== detail
export function CampaignDetailPage() {
  const { campaignId } = useParams();
  const { hasRole } = useAuth();
  const page = usePagination(25);
  const [statusFilter, setStatusFilter] = useState('');
  const [addOpen, setAddOpen] = useState(false);

  const campaign = useQuery(
    ({ signal }) => campaignsApi.get(campaignId, { signal }),
    { deps: [campaignId], pollMs: 10_000 },
  );

  const leads = useQuery(
    ({ signal }) =>
      campaignsApi.listLeads(
        campaignId,
        { limit: page.limit, offset: page.offset, status: statusFilter || undefined },
        { signal },
      ),
    { deps: [campaignId, page.limit, page.offset, statusFilter], pollMs: 10_000 },
  );

  const control = useMutation(
    (action) => campaignsApi[action](campaignId),
    { onSuccess: () => { campaign.refetch(); leads.refetch(); } },
  );

  if (campaign.isInitialLoad) return <Spinner label="Loading campaign" />;
  if (campaign.error) return <ErrorState error={campaign.error} onRetry={campaign.refetch} />;

  const data = campaign.data;
  const progress = data.progress;
  const isRunning = data.status === 'running';

  return (
    <>
      <Button as={Link} to="/campaigns" variant="ghost" size="sm" className="-ml-3">
        <ArrowLeft className="h-4 w-4" aria-hidden /> All campaigns
      </Button>

      <PageHeader
        title={data.name}
        description={data.description}
        actions={
          hasRole('supervisor') && (
            <>
              <Button variant="outline" onClick={() => setAddOpen(true)}>
                <Users className="h-4 w-4" aria-hidden /> Add contacts
              </Button>
              {isRunning ? (
                <Button
                  variant="outline"
                  isPending={control.isPending}
                  onClick={() => control.mutate('pause').catch(() => {})}
                >
                  <Pause className="h-4 w-4" aria-hidden /> Pause
                </Button>
              ) : (
                <Button
                  isPending={control.isPending}
                  disabled={data.status === 'archived'}
                  onClick={() => control.mutate('start').catch(() => {})}
                >
                  <Play className="h-4 w-4" aria-hidden /> Start calling
                </Button>
              )}
            </>
          )
        }
      />

      <ErrorState error={control.error} />

      {!data.created_by_user_id && <ClaimOwnershipNotice campaign={data} onClaimed={campaign.refetch} />}

      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={CAMPAIGN_STATUS_TONES[data.status]}>
          {labelFor(CAMPAIGN_STATUS_LABELS, data.status)}
        </Badge>
        <Badge>{labelFor(ENGINE_LABELS, data.provider)}</Badge>
        <span className="text-xs text-muted-foreground">
          Calls {data.calling_window_start?.slice(0, 5)}–{data.calling_window_end?.slice(0, 5)} in
          each contact&rsquo;s own timezone, on{' '}
          {(data.calling_days || []).map((day) => WEEKDAYS[day - 1]?.label).join(', ')}
        </span>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <Stat label="Contacts" value={formatNumber(progress?.total_leads)} />
        <Stat label="Calls placed" value={formatNumber(progress?.calls_made)} />
        <Stat
          label="Pick-up rate"
          value={formatPercent(progress?.connect_rate)}
          hint={progress?.calls_made ? undefined : 'No calls yet'}
        />
        <Stat label="Talk time" value={formatTalkTime(progress?.talk_seconds)} />
      </div>

      {progress?.total_leads > 0 && (
        <Card className="p-5">
          <LeadProgressBar leadsByStatus={progress.leads_by_status} total={progress.total_leads} />
        </Card>
      )}

      {hasRole('supervisor') && (
        <>
          <CampaignAssistantCard campaign={data} onSaved={campaign.refetch} />
          {/* Campaigns set up before assistants keep their own voice and
              transfers editable until they are moved to an assistant. */}
          {!data.assistant_id && (data.voice_settings || data.transfer_settings || data.agent_prompt || data.voice_agent_id) && (
            <>
              <CampaignVoiceCard campaign={data} onSaved={campaign.refetch} />
              <CampaignTransferCard campaign={data} onSaved={campaign.refetch} />
            </>
          )}
        </>
      )}

      <Card>
        <CardHeader
          title="Audience"
          description="Each contact's dialling state, and why it is in that state."
          actions={
            <Select
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value);
                page.reset();
              }}
              aria-label="Filter by status"
              className="w-full sm:w-auto"
            >
              <option value="">All states</option>
              {Object.entries(LEAD_STATUS_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </Select>
          }
        />

        {leads.error ? (
          <div className="p-4">
            <ErrorState error={leads.error} onRetry={leads.refetch} />
          </div>
        ) : leads.isInitialLoad ? (
          <Spinner label="Loading contacts" />
        ) : (
          <>
            <DataTable
              columns={[
                {
                  key: 'status',
                  header: 'State',
                  render: (lead) => (
                    <Badge tone={LEAD_STATUS_TONES[lead.status]}>
                      {labelFor(LEAD_STATUS_LABELS, lead.status)}
                    </Badge>
                  ),
                },
                {
                  key: 'contact',
                  header: 'Contact',
                  render: (lead) => (
                    <Link to={`/contacts/${lead.contact_id}`} className="hover:underline">
                      #{lead.contact_id}
                    </Link>
                  ),
                },
                {
                  key: 'attempt_count',
                  header: 'Attempts',
                  render: (lead) => <span className="tabular-nums">{lead.attempt_count}</span>,
                },
                {
                  key: 'last_outcome',
                  header: 'Last outcome',
                  render: (lead) =>
                    lead.last_outcome ? labelFor(OUTCOME_LABELS, lead.last_outcome) : '—',
                },
                {
                  key: 'next_attempt_at',
                  header: 'Next attempt',
                  render: (lead) =>
                    lead.next_attempt_at ? (
                      <span className="text-xs text-muted-foreground">
                        {formatRelative(lead.next_attempt_at)}
                      </span>
                    ) : (
                      '—'
                    ),
                },
                {
                  key: 'status_reason',
                  header: 'Why',
                  // The reason the engine recorded, so a campaign that is not
                  // progressing can be diagnosed here rather than in the logs.
                  render: (lead) => (
                    <span className="text-xs text-muted-foreground">
                      {lead.status_reason || '—'}
                    </span>
                  ),
                },
              ]}
              rows={leads.data?.items || []}
              emptyState={
                <EmptyState
                  icon={Users}
                  title="No one in this audience yet"
                  description="Add contacts before starting it."
                  action={
                    hasRole('supervisor') && (
                      <Button onClick={() => setAddOpen(true)}>Add contacts</Button>
                    )
                  }
                />
              }
            />
            <Pagination
              total={leads.data?.total || 0}
              limit={page.limit}
              offset={page.offset}
              onNext={page.next}
              onPrevious={page.previous}
            />
          </>
        )}
      </Card>

      <AddLeadsDialog
        open={addOpen}
        onClose={() => setAddOpen(false)}
        campaignId={campaignId}
        onAdded={() => {
          campaign.refetch();
          leads.refetch();
        }}
      />
    </>
  );
}

/**
 * A campaign with no owner cannot run: its calls are placed in the owner's
 * name, and the dialer refuses rather than guessing whose. Campaigns carried
 * over from the old schema have none, because it had no such column.
 */
function CampaignAssistantCard({ campaign, onSaved }) {
  const { hasRole } = useAuth();
  const [draft, setDraft] = useState(campaign.assistant_id ?? null);
  const changed = draft !== (campaign.assistant_id ?? null);
  const save = useMutation(() => campaignsApi.update(campaign.id, { assistant_id: draft }), { onSuccess: onSaved });

  return (
    <Card>
      <CardHeader
        title="Assistant"
        description="The assistant that runs this campaign's calls. Applies to calls placed from now on."
        actions={
          changed && (
            <>
              <Button variant="outline" size="sm" onClick={() => setDraft(campaign.assistant_id ?? null)}>
                Reset
              </Button>
              <Button size="sm" isPending={save.isPending} onClick={() => save.mutate().catch(() => {})}>
                Save assistant
              </Button>
            </>
          )
        }
      />
      <div className="space-y-3 p-5">
        <ErrorState error={save.error} />
        <AssistantSelect
          value={draft}
          disabled={!hasRole('supervisor')}
          emptyLabel={
            campaign.agent_prompt || campaign.voice_agent_id
              ? 'Its own instructions (set up before assistants)'
              : 'Use the default assistant'
          }
          onChange={setDraft}
        />
        {campaign.assistant_id && (
          <Link to="/assistants" className="text-xs font-medium underline">
            Edit assistants
          </Link>
        )}
      </div>
    </Card>
  );
}

function CampaignVoiceCard({ campaign, onSaved }) {
  // Held locally while it is being edited, so moving a slider does not save on
  // every frame; the campaign's stored value is what it resets to.
  const [draft, setDraft] = useState(campaign.voice_settings || null);
  const stored = campaign.voice_settings || null;
  const changed = JSON.stringify(draft) !== JSON.stringify(stored);

  const save = useMutation(
    () => campaignsApi.update(campaign.id, { voice_settings: draft?.voice_id ? draft : null }),
    { onSuccess: onSaved },
  );

  return (
    <Card>
      <CardHeader
        title="Voice"
        description={
          stored
            ? 'How this campaign sounds. Changes apply to calls placed from now on.'
            : "This campaign speaks with your organisation's default voice."
        }
        actions={
          changed && (
            <>
              <Button variant="outline" size="sm" onClick={() => setDraft(stored)}>
                Reset
              </Button>
              <Button
                size="sm"
                isPending={save.isPending}
                onClick={() => save.mutate().catch(() => {})}
              >
                Save voice
              </Button>
            </>
          )
        }
      />
      <div className="space-y-4 p-5">
        <ErrorState error={save.error} />
        <VoicePicker provider={campaign.provider} value={draft} onChange={setDraft} />
      </div>
    </Card>
  );
}

function CampaignTransferCard({ campaign, onSaved }) {
  const [draft, setDraft] = useState(campaign.transfer_settings || null);
  const stored = campaign.transfer_settings || null;
  const changed = JSON.stringify(draft) !== JSON.stringify(stored);
  const engines = useQuery(({ signal }) => settingsApi.engines({ signal }));
  const engine = (engines.data || []).find((item) => item.provider === campaign.provider);

  const save = useMutation(
    () => campaignsApi.update(campaign.id, { transfer_settings: transferPayload(draft) }),
    { onSuccess: onSaved },
  );

  return (
    <Card>
      <CardHeader
        title="Transfer call"
        description={
          stored
            ? 'Where this campaign\'s assistant may transfer the call. Applies to calls placed from now on.'
            : "This campaign uses your organisation's transfer destinations, if any."
        }
        actions={
          changed && (
            <>
              <Button variant="outline" size="sm" onClick={() => setDraft(stored)}>
                Reset
              </Button>
              <Button
                size="sm"
                isPending={save.isPending}
                disabled={draft && !transferComplete(draft)}
                onClick={() => save.mutate().catch(() => {})}
              >
                Save transfers
              </Button>
            </>
          )
        }
      />
      <div className="space-y-4 p-5">
        <ErrorState error={save.error} />
        <TransferEditor
          provider={campaign.provider}
          supportsWarm={engine ? engine.supports_warm_transfer : true}
          value={draft}
          onChange={setDraft}
        />
      </div>
    </Card>
  );
}

function ClaimOwnershipNotice({ campaign, onClaimed }) {
  const { user, hasRole } = useAuth();
  const claim = useMutation(
    () => campaignsApi.update(campaign.id, { created_by_user_id: user.id }),
    { onSuccess: onClaimed },
  );

  return (
    <Callout
      tone="warning"
      title="This campaign has no owner"
      action={
        hasRole('admin') && (
          <Button
            variant="outline"
            size="sm"
            isPending={claim.isPending}
            onClick={() => claim.mutate().catch(() => {})}
          >
            Make me the owner
          </Button>
        )
      }
    >
      Its calls are placed in the owner&rsquo;s name, so it can&rsquo;t start until one is set.
      <ErrorState error={claim.error} className="mt-2" />
    </Callout>
  );
}

function AddLeadsDialog({ open, onClose, campaignId, onAdded }) {
  const [result, setResult] = useState(null);
  const { mutate, isPending, error, reset } = useMutation(
    () => campaignsApi.addLeads(campaignId, { all_contacts: true }),
    {
      onSuccess: (response) => {
        setResult(response);
        onAdded();
      },
    },
  );

  const close = () => {
    setResult(null);
    reset();
    onClose();
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      title="Add contacts to this campaign"
      footer={
        result ? (
          <Button onClick={close}>Done</Button>
        ) : (
          <>
            <Button variant="outline" onClick={close}>
              Cancel
            </Button>
            <Button isPending={isPending} onClick={() => mutate().catch(() => {})}>
              Add all contacts
            </Button>
          </>
        )
      }
    >
      {result ? (
        <div className="space-y-2 text-sm">
          <p>
            <span className="font-medium tabular-nums">{formatNumber(result.added)}</span> contacts
            added.
          </p>
          {result.already_present > 0 && (
            <p className="text-muted-foreground">
              {formatNumber(result.already_present)} were already in this campaign.
            </p>
          )}
          {result.skipped_unreachable > 0 && (
            <p className="text-warning">
              {formatNumber(result.skipped_unreachable)} skipped — their phone numbers cannot
              be read, so they could never be called.
            </p>
          )}
        </div>
      ) : (
        <div className="space-y-3">
          <ErrorState error={error} />
          <p className="text-sm text-muted-foreground">
            Every contact with a usable phone number that is not already in this campaign will
            be added. Contacts whose number could not be read are skipped and reported.
          </p>
        </div>
      )}
    </Dialog>
  );
}

function CreateCampaignDialog({ open, onClose, onCreated }) {
  const navigate = useNavigate();
  const settings = useQuery(({ signal }) => settingsApi.get({ signal }), { enabled: open });

  const [form, setForm] = useState({
    name: '',
    description: '',
    provider: '',
    assistant_id: null,
    max_concurrent_calls: 5,
    calls_per_minute: 20,
    max_attempts: 3,
    calling_window_start: '09:00',
    calling_window_end: '20:00',
    calling_days: [1, 2, 3, 4, 5],
    default_timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
  });

  const available = settings.data?.available_voice_providers || [];
  const studioReady = available.includes(ENGINE.STUDIO);
  // The Studio engine stays in the menu before it is connected. An empty menu
  // is what an operator hits the first time they open this field.
  const choices = studioReady ? available : [...available, ENGINE.STUDIO];
  const provider = form.provider || available[0] || '';
  const { mutate, isPending, error } = useMutation(
    () =>
      campaignsApi.create({
        ...form,
        provider,
        calling_window_start: `${form.calling_window_start}:00`,
        calling_window_end: `${form.calling_window_end}:00`,
        description: form.description || undefined,
        // Omitted rather than null, so the organisation's default assistant applies.
        assistant_id: form.assistant_id ?? undefined,
      }),
    {
      onSuccess: (campaign) => {
        onCreated();
        onClose();
        navigate(`/campaigns/${campaign.id}`);
      },
    },
  );

  const toggleDay = (day) =>
    setForm((current) => ({
      ...current,
      calling_days: current.calling_days.includes(day)
        ? current.calling_days.filter((value) => value !== day)
        : [...current.calling_days, day].sort(),
    }));

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Create campaign"
      description="It is created paused. Nothing is called until you start it."
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            isPending={isPending}
            disabled={
              !form.name || !provider || (form.transfer_settings && !transferComplete(form.transfer_settings))
            }
            onClick={() => mutate().catch(() => {})}
          >
            Create campaign
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <ErrorState error={error} />

        {available.length === 0 && !settings.isLoading && (
          <ErrorState
            error={{
              message:
                'No voice engine is connected yet. An administrator can connect one under Settings.',
              isNotConfigured: true,
            }}
          />
        )}

        <Field label="Name" required>
          <Input
            required
            value={form.name}
            placeholder="Spring solar outreach"
            onChange={(event) => setForm({ ...form, name: event.target.value })}
          />
        </Field>

        <Field label="Description">
          <Input
            value={form.description}
            onChange={(event) => setForm({ ...form, description: event.target.value })}
          />
        </Field>

        <Field label="Voice engine" required>
          <Select
            value={provider}
            onChange={(event) => setForm({ ...form, provider: event.target.value })}
          >
            {!provider && <option value="">Choose an engine</option>}
            {choices.map((option) => (
              <option key={option} value={option} disabled={option === ENGINE.STUDIO && !studioReady}>
                {option === ENGINE.STUDIO && !studioReady
                  ? `${ENGINE_LABELS[ENGINE.STUDIO]} — connect it in Settings`
                  : labelFor(ENGINE_LABELS, option)}
              </option>
            ))}
          </Select>
        </Field>

        <Field
          label="Assistant"
          hint="The assistant that runs these calls. Manage them under Assistants."
        >
          <AssistantSelect
            value={form.assistant_id}
            emptyLabel="Use the default assistant"
            onChange={(assistant_id) => setForm({ ...form, assistant_id })}
          />
        </Field>

        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Calls from" hint="In each contact's own timezone.">
            <Input
              type="time"
              value={form.calling_window_start}
              onChange={(event) =>
                setForm({ ...form, calling_window_start: event.target.value })
              }
            />
          </Field>
          <Field label="Calls until">
            <Input
              type="time"
              value={form.calling_window_end}
              onChange={(event) => setForm({ ...form, calling_window_end: event.target.value })}
            />
          </Field>
        </div>

        <FieldGroup label="Days" hint="Contacts are only called on these days, locally to them.">
          <div className="flex flex-wrap gap-1.5">
            {WEEKDAYS.map((day) => (
              <Button
                key={day.value}
                type="button"
                size="sm"
                variant={form.calling_days.includes(day.value) ? 'primary' : 'outline'}
                onClick={() => toggleDay(day.value)}
              >
                {day.label}
              </Button>
            ))}
          </div>
        </FieldGroup>

        <Callout tone="info" size="sm" title="Australian contacts are only called when the law allows">
          Weekdays 9am to 8pm and Saturdays 9am to 5pm, in the contact&apos;s own time. Never on a
          Sunday or a national public holiday, whatever is set above. When a contact&apos;s state or
          time zone isn&apos;t known, a mobile is only called in hours that are lawful everywhere in
          Australia.
        </Callout>

        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Concurrent calls" hint="At most">
            <Input
              type="number"
              min={1}
              max={200}
              value={form.max_concurrent_calls}
              onChange={(event) =>
                setForm({ ...form, max_concurrent_calls: Number(event.target.value) })
              }
            />
          </Field>
          <Field label="Calls per minute">
            <Input
              type="number"
              min={1}
              max={600}
              value={form.calls_per_minute}
              onChange={(event) =>
                setForm({ ...form, calls_per_minute: Number(event.target.value) })
              }
            />
          </Field>
          <Field label="Attempts per contact">
            <Input
              type="number"
              min={1}
              max={10}
              value={form.max_attempts}
              onChange={(event) => setForm({ ...form, max_attempts: Number(event.target.value) })}
            />
          </Field>
        </div>
      </div>
    </Dialog>
  );
}
