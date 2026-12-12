import React, { useEffect, useState } from 'react';
import { Check, KeyRound, Plus, ShieldBan, Trash2, UserPlus } from 'lucide-react';
import {
  apiKeys as apiKeysApi,
  auth as authApi,
  settings as settingsApi,
  suppressions as suppressionsApi,
  telephony as telephonyApi,
} from '../api/endpoints';
import { useMutation, usePagination, useQuery } from '../hooks/useApi';
import { useAuth } from '../auth/AuthProvider';
import CarrierRegistration from '../components/carrier/CarrierRegistration';
import VoicePicker from '../components/voice/VoicePicker';
import TransferEditor, { transferComplete, transferPayload } from '../components/transfer/TransferEditor';
import AssistantSelect from '../components/assistants/AssistantSelect';
import { strictestEngine } from '../lib/engines';
import { WebhookDeliveries, WebhookEventPicker } from '../components/settings/WebhooksPanel';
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
  Input,
  PageHeader,
  PageSections,
  Pagination,
  SectionLabel,
  Select,
  Spinner,
  Textarea,
  Toggle,
} from '../components/ui';
import {
  ENGINE,
  ENGINE_LABELS,
  NETWORK,
  ROLE_LABELS,
  USER_DEVICE_LABELS,
  formatDateTime,
  formatNumber,
  formatPhone,
  labelFor,
} from '../lib/format';
import { isModuleEnabled } from '../lib/productSurface';

/**
 * Organisation settings.
 *
 * Credentials are write-only. A stored key is shown only as a masked tail, so
 * an operator can confirm *which* key is saved without it being readable; the
 * previous screen loaded every API key in clear text on page load.
 *
 * Leaving a credential field untouched leaves it unchanged — which is what
 * makes it safe to open this page, edit something else and save.
 */

export default function SettingsPage() {
  const { hasRole } = useAuth();
  const query = useQuery(({ signal }) => settingsApi.get({ signal }));

  const [form, setForm] = useState(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (query.data && !form) {
      setForm({
        voice_ai_provider: query.data.voice_ai_provider || '',
        ai_agent_prompt: query.data.ai_agent_prompt || '',
        vapi_assistant_id: query.data.vapi_assistant_id || '',
        vapi_phone_number_id: query.data.vapi_phone_number_id || '',
        crm_endpoint: query.data.crm_endpoint || '',
        webhook_url: query.data.webhook_url || '',
        chatwoot_url: query.data.chatwoot_url || '',
        chatwoot_account_id: query.data.chatwoot_account_id || '',
        auto_rotation_enabled: query.data.auto_rotation_enabled,
        min_health_threshold: query.data.min_health_threshold,
        voice_settings: query.data.voice_settings || null,
        transfer_settings: query.data.transfer_settings || null,
        webhook_events: query.data.webhook_events ?? null,
        low_balance_threshold: query.data.low_balance_threshold ?? '0',
        default_assistant_id: query.data.default_assistant_id ?? null,
        record_calls: query.data.record_calls ?? true,
        recording_disclosure: query.data.recording_disclosure ?? '',
        recording_retention_days: query.data.recording_retention_days ?? null,
      });
    }
  }, [query.data, form]);

  // Only fields the user actually edited are sent, so an untouched credential
  // is never overwritten with its own mask.
  const [secrets, setSecrets] = useState({});

  const engines = useQuery(({ signal }) => settingsApi.engines({ signal }));
  const strictest = strictestEngine(engines.data, query.data?.available_voice_providers);

  const save = useMutation(
    () =>
      settingsApi.update({
        ...form,
        ...secrets,
        transfer_settings: transferPayload(form.transfer_settings),
        // Not chosen is not a choice: an empty engine would be refused.
        voice_ai_provider: form.voice_ai_provider || undefined,
        // The standard wording is stored as "standard", so it follows the
        // platform's if that ever changes.
        recording_disclosure:
          form.recording_disclosure.trim() === query.data.recording_disclosure_default
            ? null
            : form.recording_disclosure,
      }),
    {
      onSuccess: () => {
        setSecrets({});
        setSaved(true);
        query.refetch();
        setTimeout(() => setSaved(false), 3000);
      },
    },
  );

  if (query.isInitialLoad || !form) return <Spinner label="Loading settings" />;
  if (query.error) return <ErrorState error={query.error} onRetry={query.refetch} />;

  const data = query.data;
  const canEdit = hasRole('admin');

  return (
    <>
      <PageHeader
        title="Org settings"
        description="Integrations and calling policy for your organisation."
        actions={
          canEdit && (
            <Button isPending={save.isPending} onClick={() => save.mutate().catch(() => {})}>
              {saved ? <Check className="h-4 w-4" aria-hidden /> : null}
              {saved ? 'Saved' : 'Save changes'}
            </Button>
          )
        }
      />

      <ErrorState error={save.error} />

      {!canEdit && (
        <Callout>Only an administrator can change these settings.</Callout>
      )}

      {!data.webhooks_reachable && (
        <Callout tone="warning" title="Call events cannot reach this server">
          Call outcomes, transcripts and recordings will not arrive on their own, and inbound
          calls will not be answered. An administrator needs to set the server&rsquo;s public
          HTTPS address. Until then, use &ldquo;Refresh call&rdquo; on a call to pull its
          result.
        </Callout>
      )}

      <PageSections
        sections={SETTINGS_SECTIONS.filter(
          (section) =>
            (!section.module || isModuleEnabled(section.module)) &&
            (section.id !== 'recording' || data.recordings_available),
        )}
      >
        {isModuleEnabled('human_calling') && (
          <div id="my-device">
            <MyDeviceCard />
          </div>
        )}

        <Card id="voice-agent">
          <CardHeader
            title="Assistant defaults"
            description="Which engine runs your calls, and what the assistant says."
          />
          <div className="space-y-4 p-4 sm:p-5">
            <Field label="Voice engine">
              <Select
                disabled={!canEdit}
                value={form.voice_ai_provider}
                onChange={(event) => setForm({ ...form, voice_ai_provider: event.target.value })}
              >
                <option value="">Choose an engine</option>
                {data.available_voice_providers.map((provider) => (
                  <option key={provider} value={provider}>
                    {labelFor(ENGINE_LABELS, provider)}
                  </option>
                ))}
                {/* Listed even when unconfigured, so selecting it and pasting a
                    key in the same save works. */}
                {!data.available_voice_providers.includes(ENGINE.STUDIO) && (
                  <option value={ENGINE.STUDIO}>{ENGINE_LABELS[ENGINE.STUDIO]} (needs an API key below)</option>
                )}
              </Select>
            </Field>

            <Field
              label="Default assistant"
              hint="Used by single AI calls, inbound numbers and campaigns that do not choose their own. Create and edit them under Assistants."
            >
              <AssistantSelect
                value={form.default_assistant_id}
                disabled={!canEdit}
                emptyLabel="None"
                ariaLabel="Default assistant"
                onChange={(default_assistant_id) => setForm({ ...form, default_assistant_id })}
              />
            </Field>

            {/* Instructions entered before assistants existed. Kept working
                for an organisation that has not moved to assistants yet. */}
            {!form.default_assistant_id && form.ai_agent_prompt && (
              <Field
                label="Instructions (set up before assistants)"
                hint="Used only while no default assistant is chosen. Move them into an assistant to manage everything in one place."
              >
                <Textarea
                  disabled={!canEdit}
                  value={form.ai_agent_prompt}
                  onChange={(event) => setForm({ ...form, ai_agent_prompt: event.target.value })}
                />
              </Field>
            )}

            <SecretField
              label="Vapi API key"
              masked={data.vapi_api_key_masked}
              disabled={!canEdit}
              value={secrets.vapi_api_key}
              onChange={(value) => setSecrets({ ...secrets, vapi_api_key: value })}
            />

            <div className="grid gap-4 sm:grid-cols-2">
              {!form.default_assistant_id && form.vapi_assistant_id && (
                <Field label="Vapi assistant ID (set up before assistants)" hint="Used only while no default assistant is chosen.">
                  <Input
                    disabled={!canEdit}
                    value={form.vapi_assistant_id}
                    onChange={(event) => setForm({ ...form, vapi_assistant_id: event.target.value })}
                  />
                </Field>
              )}
              <Field label="Vapi phone number ID">
                <Input
                  disabled={!canEdit}
                  value={form.vapi_phone_number_id}
                  onChange={(event) =>
                    setForm({ ...form, vapi_phone_number_id: event.target.value })
                  }
                />
              </Field>
            </div>

            {canEdit && (
              <TestConnectionButton
                label="Test Vapi"
                action={() => settingsApi.testVapi(secrets.vapi_api_key)}
              />
            )}
          </div>
        </Card>

        <Card id="carrier">
          <CardHeader
            title="Carrier"
            description="Where your Australian phone numbers come from."
          />
          <div className="space-y-4 p-4 sm:p-5">
            <SecretField
              label="Crazytel API key"
              masked={data.crazytel_api_key_masked}
              disabled={!canEdit}
              value={secrets.crazytel_api_key}
              onChange={(value) => setSecrets({ ...secrets, crazytel_api_key: value })}
            />
            <p className="text-xs text-muted-foreground">
              Your own Crazytel account, so number and call charges stay with you.
              Australian landline and mobile numbers, dialled through a SIP trunk
              this platform sets up for you the first time you buy one.
            </p>

            {data.crazytel_api_key_masked ? (
              <CarrierRegistration provider={NETWORK.AUSTRALIAN} disabled={!canEdit} />
            ) : (
              <p className="text-sm text-muted-foreground">
                Add a Crazytel API key above to register a service address and buy
                Australian numbers.
              </p>
            )}
          </div>
        </Card>

        <Card id="voice">
          <CardHeader
            title="Voice"
            description="How your assistants sound, unless a campaign chooses otherwise."
          />
          <div className="space-y-4 p-4 sm:p-5">
            <SecretField
              label="ElevenLabs API key"
              masked={data.elevenlabs_api_key_masked}
              disabled={!canEdit}
              value={secrets.elevenlabs_api_key}
              onChange={(value) => setSecrets({ ...secrets, elevenlabs_api_key: value })}
            />
            <p className="text-xs text-muted-foreground">
              Optional. Stock voices are available without one. Add your own key to
              use voices you cloned or designed &mdash; and connect the same key to
              Vapi, which is what actually speaks them.
            </p>

            {data.voice_catalogue_available ? (
              <Field
                label="Default voice"
                hint="Used by every campaign that does not pick its own."
              >
                <VoicePicker
                  provider={form.voice_ai_provider || data.available_voice_providers[0] || ''}
                  value={form.voice_settings}
                  disabled={!canEdit}
                  onChange={(voice) => setForm({ ...form, voice_settings: voice })}
                />
              </Field>
            ) : (
              <p className="text-sm text-muted-foreground">
                No voice catalogue is available yet. Add an ElevenLabs key above, or
                ask an administrator to configure a platform key, to choose a voice.
              </p>
            )}
          </div>
        </Card>

        <Card id="transfer">
          <CardHeader
            title="Transfer call"
            description="Where your assistants may transfer a call, unless a campaign chooses otherwise."
          />
          <div className="space-y-4 p-4 sm:p-5">
            <TransferEditor
              provider={strictest?.provider || form.voice_ai_provider}
              supportsWarm={strictest ? strictest.supports_warm_transfer : true}
              value={form.transfer_settings}
              disabled={!canEdit}
              onChange={(transfer) => setForm({ ...form, transfer_settings: transfer })}
            />
            {form.transfer_settings && !transferComplete(form.transfer_settings) && (
              <p className="text-xs text-muted-foreground">
                Each destination needs a name, an address and a description of when to use it.
              </p>
            )}
          </div>
        </Card>

        <Card id="reputation">
          <CardHeader
            title="Caller-ID reputation"
            description="How aggressively numbers are retired when their measured performance drops."
          />
          <div className="space-y-4 p-4 sm:p-5">
            <Toggle
              disabled={!canEdit}
              checked={form.auto_rotation_enabled}
              onChange={(value) => setForm({ ...form, auto_rotation_enabled: value })}
              label="Replace numbers automatically"
              description="Only acts on numbers with enough recorded calls to be scored. A number with no evidence against it is never replaced."
            />
            <Field
              label="Replace below a health score of"
              hint="0–100. A number is also replaced if a carrier blocks it or complaints accumulate, whatever its score."
            >
              <Input
                type="number"
                min={0}
                max={100}
                disabled={!canEdit || !form.auto_rotation_enabled}
                value={form.min_health_threshold}
                onChange={(event) =>
                  setForm({ ...form, min_health_threshold: Number(event.target.value) })
                }
              />
            </Field>
          </div>
        </Card>

        {data.recordings_available && (
          <Card id="recording">
            <CardHeader
              title="Call recording"
              description="Calls answered by your assistants are recorded in two channels — assistant and caller — and kept with the call."
            />
            <div className="space-y-4 p-4 sm:p-5">
              <Toggle
                disabled={!canEdit}
                checked={form.record_calls}
                onChange={(value) => setForm({ ...form, record_calls: value })}
                label="Record calls"
                description="Talking to an assistant in the browser is never recorded."
              />
              <Field
                label="Recording consent message"
                hint="Said once, straight after the greeting. Leave it empty to say nothing — check that suits the law where you call."
              >
                <Textarea
                  rows={2}
                  maxLength={300}
                  disabled={!canEdit || !form.record_calls}
                  value={form.recording_disclosure}
                  onChange={(event) => setForm({ ...form, recording_disclosure: event.target.value })}
                />
              </Field>
              {canEdit && form.record_calls && form.recording_disclosure.trim() !== data.recording_disclosure_default && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setForm({ ...form, recording_disclosure: data.recording_disclosure_default })}
                >
                  Use the standard wording
                </Button>
              )}
              <Field label="Keep recordings for" hint="After that the audio is deleted; the transcript and call record stay.">
                <Select
                  className="w-48"
                  disabled={!canEdit}
                  value={form.recording_retention_days ?? ''}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      recording_retention_days: event.target.value ? Number(event.target.value) : null,
                    })
                  }
                >
                  {RETENTION_CHOICES.map((choice) => (
                    <option key={choice.label} value={choice.days ?? ''}>
                      {choice.label}
                    </option>
                  ))}
                  {form.recording_retention_days &&
                    !RETENTION_CHOICES.some((choice) => choice.days === form.recording_retention_days) && (
                      <option value={form.recording_retention_days}>{form.recording_retention_days} days</option>
                    )}
                </Select>
              </Field>
            </div>
          </Card>
        )}

        {isModuleEnabled('inbox') && <Card id="inbox">
          <CardHeader
            title="Shared inbox"
            description="Connect your Chatwoot account to handle messages alongside calls."
          />
          <div className="space-y-4 p-4 sm:p-5">
            <Field label="Chatwoot URL" hint="Must be https. Your own instance, or https://app.chatwoot.com">
              <Input
                disabled={!canEdit}
                value={form.chatwoot_url}
                placeholder="https://app.chatwoot.com"
                onChange={(event) => setForm({ ...form, chatwoot_url: event.target.value })}
              />
            </Field>
            <Field label="Account ID">
              <Input
                disabled={!canEdit}
                value={form.chatwoot_account_id}
                onChange={(event) => setForm({ ...form, chatwoot_account_id: event.target.value })}
              />
            </Field>
            <SecretField
              label="Access token"
              masked={data.chatwoot_access_token_masked}
              disabled={!canEdit}
              value={secrets.chatwoot_access_token}
              onChange={(value) => setSecrets({ ...secrets, chatwoot_access_token: value })}
            />
            {canEdit && (
              <TestConnectionButton label="Test Chatwoot" action={settingsApi.testChatwoot} />
            )}

            <div className="border-t border-border pt-4">
              <p className="text-sm font-medium">New contacts from Chatwoot</p>
              <p className="mt-1 text-xs text-muted-foreground">
                Chatwoot tells this platform when a contact is created or changed, so someone
                who messages you on WhatsApp or Messenger appears here as a contact. In Chatwoot
                go to Settings &rsaquo; Integrations &rsaquo; Webhooks, add the address below,
                tick <span className="font-medium">contact_created</span> and{' '}
                <span className="font-medium">contact_updated</span>, and paste the secret
                Chatwoot shows into the field underneath.
              </p>
            </div>
            <Field
              label="Webhook address"
              hint={
                data.chatwoot_webhook_url
                  ? 'Register this address in Chatwoot.'
                  : 'Available once an administrator sets the server\u2019s public HTTPS address.'
              }
            >
              <Input value={data.chatwoot_webhook_url || ''} readOnly className="font-mono" />
            </Field>
            <SecretField
              label="Webhook secret"
              masked={data.chatwoot_webhook_secret_set ? '••••••••' : ''}
              disabled={!canEdit}
              value={secrets.chatwoot_webhook_secret}
              onChange={(value) => setSecrets({ ...secrets, chatwoot_webhook_secret: value })}
            />
          </div>
        </Card>}

        <Card id="contact-source">
          <CardHeader
            title="Contact source"
            description="An endpoint the platform may pull contacts from."
          />
          <div className="space-y-4 p-4 sm:p-5">
            <Field
              label="Endpoint"
              hint="The host must be on the server's outbound allowlist. If it is not, saving will say so."
            >
              <Input
                disabled={!canEdit}
                value={form.crm_endpoint}
                placeholder="https://crm.example.com/api"
                onChange={(event) => setForm({ ...form, crm_endpoint: event.target.value })}
              />
            </Field>
            <SecretField
              label="API key"
              masked={data.crm_api_key_masked}
              disabled={!canEdit}
              value={secrets.crm_api_key}
              onChange={(value) => setSecrets({ ...secrets, crm_api_key: value })}
            />
          </div>
        </Card>

        <Card id="webhooks">
          <CardHeader
            title="Webhooks"
            description="We tell your systems what happened, as it happens. Every delivery is signed and retried."
          />
          <div className="space-y-4 p-4 sm:p-5">
            <Field label="Endpoint" hint="An HTTPS URL on a host your administrator has allowed.">
              <Input
                disabled={!canEdit}
                value={form.webhook_url}
                placeholder="https://crm.example.com/hooks/outcalling"
                onChange={(event) => setForm({ ...form, webhook_url: event.target.value })}
              />
            </Field>
            <SecretField
              label="Signing secret"
              masked={data.webhook_secret_set ? '••••••••' : ''}
              disabled={!canEdit}
              value={secrets.webhook_secret}
              onChange={(value) => setSecrets({ ...secrets, webhook_secret: value })}
            />
            <p className="text-xs text-muted-foreground">
              Each request carries <span className="font-mono">X-Webhook-Signature: t=&lt;timestamp&gt;,v1=&lt;hmac&gt;</span>{' '}
              — an HMAC-SHA256 of <span className="font-mono">timestamp.body</span> with this secret. Give the same
              value to the receiving system so it can verify.
            </p>

            <WebhookEventPicker
              value={form.webhook_events}
              disabled={!canEdit}
              onChange={(events) => setForm({ ...form, webhook_events: events })}
            />

            <Field
              label="Low-balance alert"
              hint="Sends wallet.low once when the balance falls to this amount. 0 turns it off."
            >
              <Input
                type="number"
                min={0}
                step="1"
                disabled={!canEdit}
                value={form.low_balance_threshold}
                onChange={(event) => setForm({ ...form, low_balance_threshold: event.target.value })}
                className="w-40"
              />
            </Field>

            <SectionLabel className="pt-2">
              Recent deliveries
            </SectionLabel>
            <WebhookDeliveries canEdit={canEdit} />
          </div>
        </Card>
      </PageSections>
    </>
  );
}

/**
 * The organisation settings page, in order. `module` hides a section whose
 * product module is not delivered; ids are the in-page anchors.
 */
const SETTINGS_SECTIONS = [
  { id: 'my-device', label: 'My device', module: 'human_calling' },
  { id: 'voice-agent', label: 'Assistant defaults' },
  { id: 'carrier', label: 'Carrier' },
  { id: 'voice', label: 'Voice' },
  { id: 'transfer', label: 'Transfer call' },
  { id: 'reputation', label: 'Caller-ID reputation' },
  { id: 'recording', label: 'Call recording' },
  { id: 'inbox', label: 'Shared inbox', module: 'inbox' },
  { id: 'contact-source', label: 'Contact source' },
  { id: 'webhooks', label: 'Webhooks' },
];

/** How long recordings can be kept; null keeps them until deleted. */
const RETENTION_CHOICES = [
  { days: 30, label: '30 days' },
  { days: 90, label: '90 days' },
  { days: 180, label: '6 months' },
  { days: 365, label: '1 year' },
  { days: 730, label: '2 years' },
  { days: 2555, label: '7 years' },
  { days: null, label: 'Until deleted' },
];

/**
 * A credential input.
 *
 * Shows the masked tail of what is stored and starts empty. Typing replaces
 * the stored value; leaving it alone keeps it. Clearing it explicitly requires
 * the "Remove" action, so an accidental blur cannot delete a working key.
 */
function SecretField({ label, masked, value, onChange, disabled }) {
  const [editing, setEditing] = useState(false);
  const hasStored = Boolean(masked);

  if (!editing && hasStored && value === undefined) {
    return (
      <Field label={label} hint="Stored and encrypted. It cannot be shown again.">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <Input value={masked} readOnly disabled className="min-w-0 flex-1 font-mono" />
          {!disabled && (
            <>
              <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
                Replace
              </Button>
              <Button variant="ghost" size="sm" onClick={() => onChange('')}>
                Remove
              </Button>
            </>
          )}
        </div>
      </Field>
    );
  }

  return (
    <Field
      label={label}
      hint={hasStored ? 'Replaces the stored value when you save.' : 'Stored encrypted.'}
    >
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <Input
          type="password"
          autoComplete="off"
          disabled={disabled}
          value={value ?? ''}
          placeholder="Paste the key"
          className="min-w-0 flex-1"
          onChange={(event) => onChange(event.target.value)}
        />
        {hasStored && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              setEditing(false);
              onChange(undefined);
            }}
          >
            Cancel
          </Button>
        )}
      </div>
    </Field>
  );
}

function TestConnectionButton({ label, action }) {
  const test = useMutation(action);

  return (
    <div className="space-y-2">
      <Button
        variant="outline"
        size="sm"
        isPending={test.isPending}
        onClick={() => test.mutate().catch(() => {})}
      >
        {label}
      </Button>
      {test.data?.message && (
        <p className="text-xs text-success">{test.data.message}</p>
      )}
      <ErrorState error={test.error} />
    </div>
  );
}

// ==================================================================== team
export function TeamPage() {
  const [inviteOpen, setInviteOpen] = useState(false);
  const query = useQuery(({ signal }) => authApi.listUsers({ signal }));
  const { user } = useAuth();

  const deactivate = useMutation((userId) => authApi.deactivateUser(userId), {
    onSuccess: query.refetch,
  });

  return (
    <>
      <PageHeader
        title="Members"
        description="Who can sign in, and what they are allowed to do."
        actions={
          <Button onClick={() => setInviteOpen(true)}>
            <UserPlus className="h-4 w-4" aria-hidden /> Invite member
          </Button>
        }
      />

      <ErrorState error={query.error || deactivate.error} onRetry={query.refetch} />

      <Card>
        {query.isInitialLoad ? (
          <Spinner label="Loading members" />
        ) : (
          <DataTable
            columns={[
              {
                key: 'name',
                header: 'Person',
                render: (member) => (
                  <div className="min-w-0">
                    <p className="truncate font-medium">{member.full_name || member.email}</p>
                    <p className="truncate text-xs text-muted-foreground">{member.email}</p>
                  </div>
                ),
              },
              {
                key: 'role',
                header: 'Role',
                render: (member) => (
                  <Badge tone={member.role === 'admin' ? 'info' : 'neutral'}>
                    {labelFor(ROLE_LABELS, member.role)}
                  </Badge>
                ),
              },
              {
                key: 'last_login_at',
                header: 'Last signed in',
                render: (member) => (
                  <span className="text-xs text-muted-foreground">
                    {member.last_login_at ? formatDateTime(member.last_login_at) : 'Never'}
                  </span>
                ),
              },
              {
                key: 'is_active',
                header: 'Status',
                render: (member) => (
                  <Badge tone={member.is_active ? 'positive' : 'neutral'}>
                    {member.is_active ? 'Active' : 'Disabled'}
                  </Badge>
                ),
              },
              {
                key: 'actions',
                header: '',
                align: 'right',
                render: (member) =>
                  member.is_active && member.id !== user?.id ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => deactivate.mutate(member.id).catch(() => {})}
                    >
                      Disable
                    </Button>
                  ) : null,
              },
            ]}
            rows={query.data || []}
            emptyState={<EmptyState title="No members yet" />}
          />
        )}
      </Card>

      <InviteDialog
        open={inviteOpen}
        onClose={() => setInviteOpen(false)}
        onInvited={query.refetch}
      />
    </>
  );
}

function InviteDialog({ open, onClose, onInvited }) {
  const [form, setForm] = useState({ email: '', full_name: '', password: '', role: 'agent' });
  const { mutate, isPending, error, reset } = useMutation(() => authApi.inviteUser(form), {
    onSuccess: () => {
      onInvited();
      onClose();
      setForm({ email: '', full_name: '', password: '', role: 'agent' });
    },
  });

  return (
    <Dialog
      open={open}
      onClose={() => {
        reset();
        onClose();
      }}
      title="Invite member"
      description="They will be able to sign in with the password you set here."
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button isPending={isPending} onClick={() => mutate().catch(() => {})}>
            Add member
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <ErrorState error={error} />
        <Field label="Email" required>
          <Input
            type="email"
            required
            value={form.email}
            onChange={(event) => setForm({ ...form, email: event.target.value })}
          />
        </Field>
        <Field label="Name">
          <Input
            value={form.full_name}
            onChange={(event) => setForm({ ...form, full_name: event.target.value })}
          />
        </Field>
        <Field
          label="Temporary password"
          required
          hint="At least 10 characters. Ask them to change it after signing in."
        >
          <Input
            type="password"
            required
            value={form.password}
            onChange={(event) => setForm({ ...form, password: event.target.value })}
          />
        </Field>
        <Field
          label="Role"
          hint="Agents make calls. Supervisors also run campaigns and monitor live calls. Administrators also manage settings, numbers and people."
        >
          <Select
            value={form.role}
            onChange={(event) => setForm({ ...form, role: event.target.value })}
          >
            <option value="agent">Agent</option>
            <option value="supervisor">Supervisor</option>
            <option value="admin">Administrator</option>
          </Select>
        </Field>
      </div>
    </Dialog>
  );
}

// ================================================================ api keys
export function ApiKeysPage() {
  const { hasRole } = useAuth();
  const [createOpen, setCreateOpen] = useState(false);
  const query = useQuery(({ signal }) => apiKeysApi.list({ signal }));
  const revoke = useMutation((id) => apiKeysApi.revoke(id), { onSuccess: query.refetch });

  return (
    <>
      <PageHeader
        title="API keys"
        description="For scripts and automation tools. A key acts as the person who created it, inside your organisation only."
        actions={
          hasRole('admin') && (
            <Button onClick={() => setCreateOpen(true)}>
              <Plus className="h-4 w-4" aria-hidden /> New key
            </Button>
          )
        }
      />

      <ErrorState error={query.error || revoke.error} onRetry={query.refetch} />

      <Card>
        {query.isInitialLoad ? (
          <Spinner label="Loading keys" />
        ) : (
          <DataTable
            columns={[
              { key: 'name', header: 'Name' },
              {
                key: 'key_prefix',
                header: 'Key',
                render: (key) => (
                  <code className="font-mono text-xs">{key.key_prefix}…</code>
                ),
              },
              {
                key: 'last_used_at',
                header: 'Last used',
                render: (key) => (
                  <span className="text-xs text-muted-foreground">
                    {key.last_used_at ? formatDateTime(key.last_used_at) : 'Never'}
                  </span>
                ),
              },
              {
                key: 'is_active',
                header: 'Status',
                render: (key) => (
                  <Badge tone={key.is_active ? 'positive' : 'neutral'}>
                    {key.is_active ? 'Active' : 'Revoked'}
                  </Badge>
                ),
              },
              {
                key: 'actions',
                header: '',
                align: 'right',
                render: (key) =>
                  key.is_active && hasRole('admin') ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => revoke.mutate(key.id).catch(() => {})}
                    >
                      <Trash2 className="h-4 w-4 text-muted-foreground" aria-hidden />
                    </Button>
                  ) : null,
              },
            ]}
            rows={query.data || []}
            emptyState={
              <EmptyState
                icon={KeyRound}
                title="No API keys"
                description="Create one to drive the platform from a script or an automation tool."
              />
            }
          />
        )}
      </Card>

      <CreateKeyDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={query.refetch}
      />
    </>
  );
}

function CreateKeyDialog({ open, onClose, onCreated }) {
  const [name, setName] = useState('');
  const create = useMutation(() => apiKeysApi.create({ name }), { onSuccess: onCreated });

  const close = () => {
    setName('');
    create.reset();
    onClose();
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      title="New API key"
      footer={
        create.data ? (
          <Button onClick={close}>Done</Button>
        ) : (
          <>
            <Button variant="outline" onClick={close}>
              Cancel
            </Button>
            <Button
              isPending={create.isPending}
              disabled={!name.trim()}
              onClick={() => create.mutate().catch(() => {})}
            >
              Create key
            </Button>
          </>
        )
      }
    >
      {create.data ? (
        <div className="space-y-3">
          <p className="text-sm font-medium">Copy this key now.</p>
          <code className="block break-all rounded-lg bg-muted p-3 font-mono text-xs">
            {create.data.key}
          </code>
          <p className="text-xs text-muted-foreground">{create.data.warning}</p>
        </div>
      ) : (
        <div className="space-y-4">
          <ErrorState error={create.error} />
          <Field label="What is it for?" required>
            <Input
              required
              value={name}
              placeholder="n8n integration"
              onChange={(event) => setName(event.target.value)}
            />
          </Field>
        </div>
      )}
    </Dialog>
  );
}

// ============================================================ suppressions
export function SuppressionsPage() {
  const { hasRole } = useAuth();
  const page = usePagination(25);
  const [phone, setPhone] = useState('');

  const query = useQuery(
    ({ signal }) =>
      suppressionsApi.list({ limit: page.limit, offset: page.offset }, { signal }),
    { deps: [page.limit, page.offset] },
  );

  const add = useMutation(() => suppressionsApi.add({ phone, reason: 'do_not_call' }), {
    onSuccess: () => {
      setPhone('');
      query.refetch();
    },
  });

  const remove = useMutation((number) => suppressionsApi.remove(number), {
    onSuccess: query.refetch,
  });

  return (
    <>
      <PageHeader
        title="Do-not-call list"
        description={
          isModuleEnabled('human_calling')
            ? 'Numbers on this list are never dialled — by a campaign or from the dialer.'
            : 'Numbers on this list are never dialled by a campaign or a single call.'
        }
      />

      <Card>
        <CardHeader title="Add a number" />
        <form
          className="flex flex-wrap items-end gap-3 p-4 sm:p-5"
          onSubmit={(event) => {
            event.preventDefault();
            add.mutate().catch(() => {});
          }}
        >
          <Field label="Phone number" className="flex-1 min-w-[220px]">
            <Input
              value={phone}
              placeholder="+61 491 570 156"
              onChange={(event) => setPhone(event.target.value)}
            />
          </Field>
          <Button type="submit" isPending={add.isPending} disabled={!phone.trim()}>
            Add to list
          </Button>
        </form>
        {add.error && (
          <div className="px-4 pb-4 sm:px-5">
            <ErrorState error={add.error} />
          </div>
        )}
      </Card>

      <Card>
        <CardHeader
          title={query.data ? `${formatNumber(query.data.total)} numbers` : 'Suppressed numbers'}
        />
        {query.error ? (
          <div className="p-4">
            <ErrorState error={query.error} onRetry={query.refetch} />
          </div>
        ) : query.isInitialLoad ? (
          <Spinner label="Loading list" />
        ) : (
          <>
            <DataTable
              columns={[
                {
                  key: 'phone_e164',
                  header: 'Number',
                  render: (row) => (
                    <span className="tabular-nums">{formatPhone(row.phone_e164)}</span>
                  ),
                },
                {
                  key: 'reason',
                  header: 'Reason',
                  render: (row) => <Badge>{row.reason.replace(/_/g, ' ')}</Badge>,
                },
                {
                  key: 'created_at',
                  header: 'Added',
                  render: (row) => (
                    <span className="text-xs text-muted-foreground">
                      {formatDateTime(row.created_at)}
                    </span>
                  ),
                },
                {
                  key: 'actions',
                  header: '',
                  align: 'right',
                  render: (row) =>
                    hasRole('admin') ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => remove.mutate(row.phone_e164).catch(() => {})}
                      >
                        Remove
                      </Button>
                    ) : null,
                },
              ]}
              rows={query.data?.items || []}
              emptyState={
                <EmptyState
                  icon={ShieldBan}
                  title="No suppressed numbers"
                  description="Add numbers here when someone asks not to be called again."
                />
              }
            />
            <Pagination
              total={query.data?.total || 0}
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


// ============================================================ my device
/**
 * How the platform reaches *you* for a call you make or take yourself.
 *
 * Every role edits this — it is the person's own, not the organisation's —
 * so it has its own save rather than the administrator-only page save. The
 * customer never sees the number or the address entered here.
 */
function MyDeviceCard() {
  const { user, refreshUser } = useAuth();
  const [form, setForm] = useState({
    device: user?.device || 'browser',
    phone: user?.phone_e164 || '',
    sip_uri: user?.sip_uri || '',
  });
  const [saved, setSaved] = useState(false);

  const save = useMutation(
    () =>
      authApi.updateMe({
        device: form.device,
        phone: form.phone,
        sip_uri: form.sip_uri,
      }),
    {
      onSuccess: async () => {
        setSaved(true);
        await refreshUser?.();
        setTimeout(() => setSaved(false), 3000);
      },
    },
  );
  const test = useMutation(() => telephonyApi.testDevice());

  const needsPhone = form.device === 'phone';
  const needsSip = form.device === 'sip';
  const complete =
    (form.device === 'browser') || (needsPhone && form.phone.trim()) || (needsSip && form.sip_uri.trim());

  return (
    <Card>
      <CardHeader
        title="Talk through my mobile or desk phone (optional)"
        description="By default you talk through this browser and nothing needs setting up. If you would rather be on your own mobile or desk phone, save it here and the platform rings it to put you on the line. It is never shown to customers: they are always rung from a purchased business number."
        actions={
          <Button
            size="sm"
            isPending={save.isPending}
            disabled={!complete}
            onClick={() => save.mutate().catch(() => {})}
          >
            {saved ? <Check className="h-4 w-4" aria-hidden /> : null}
            {saved ? 'Saved' : 'Save my device'}
          </Button>
        }
      />
      <div className="grid gap-4 p-4 sm:grid-cols-3 sm:p-5">
        <Field label="Ring me on by default">
          <Select
            value={form.device}
            onChange={(event) => setForm({ ...form, device: event.target.value })}
            aria-label="Ring me on by default"
          >
            {Object.entries(USER_DEVICE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
        <Field
          label="My personal mobile"
          hint={needsPhone ? 'The phone that rings for you. Required for this device.' : 'The phone that rings for you when you choose it on the Dialer.'}
        >
          <Input
            value={form.phone}
            placeholder="+61 4xx xxx xxx"
            onChange={(event) => setForm({ ...form, phone: event.target.value })}
            aria-label="My personal mobile"
          />
        </Field>
        <Field
          label="Desk phone SIP address"
          hint={needsSip ? 'Required for this device.' : 'An extension on your PBX, e.g. sip:2001@pbx.example.com'}
        >
          <Input
            value={form.sip_uri}
            placeholder="sip:2001@pbx.example.com"
            onChange={(event) => setForm({ ...form, sip_uri: event.target.value })}
            aria-label="Desk phone SIP address"
          />
        </Field>
        <div className="sm:col-span-3 space-y-2">
          <ErrorState error={save.error || test.error} />
          {form.device !== 'browser' && (
            <div className="flex flex-wrap items-center gap-3">
              <Button
                variant="outline"
                size="sm"
                isPending={test.isPending}
                disabled={!complete || save.isPending}
                onClick={() => test.mutate().catch(() => {})}
              >
                Ring me now
              </Button>
              <span className="text-xs text-muted-foreground">
                Rings the saved device with a spoken confirmation. Save first if you changed it.
              </span>
              {test.data?.message && (
                <span className="text-xs text-success">{test.data.message}</span>
              )}
            </div>
          )}
          {form.device === 'browser' && (
            <p className="text-xs text-muted-foreground">
              The browser softphone shows <span className="font-medium">Ready</span> on the Dialer when it
              is registered. Keep that page open to take calls.
            </p>
          )}
        </div>
      </div>
    </Card>
  );
}
