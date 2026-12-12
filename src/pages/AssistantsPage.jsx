import React, { Suspense, lazy, useRef, useState } from 'react';
import { AudioLines, Plus, RefreshCw, Trash2, Workflow } from 'lucide-react';
import { assistants as assistantsApi, settings as settingsApi } from '../api/endpoints';
import { useAuth } from '../auth/AuthProvider';
import { useMutation, useQuery } from '../hooks/useApi';
import VoicePicker from '../components/voice/VoicePicker';
import TransferEditor, { transferComplete, transferPayload } from '../components/transfer/TransferEditor';
import {
  Badge,
  Button,
  Card,
  DataTable,
  Dialog,
  EmptyState,
  ErrorState,
  Field,
  FieldGroup,
  Input,
  PageHeader,
  Select,
  Spinner,
  Textarea,
} from '../components/ui';
import {
  STRUCTURED_OUTPUT_TYPE_LABELS,
  ENGINE,
  ENGINE_LABELS,
  ENGINE_SYNC_LABELS,
  ENGINE_SYNC_TONES,
  labelFor,
} from '../lib/format';
import { strictestEngine } from '../lib/engines';

// Loaded on first use: the media client is large, and most visits never test.
const TestCallDialog = lazy(() => import('../components/agents/TestCallDialog'));

/**
 * Assistants.
 *
 * The client's requirement in their words: set up a new kind of AI call
 * themselves — the system prompt, the purpose, the structured outputs — without
 * new development each time. Each assistant is used by campaigns, single calls
 * and inbound numbers, and is kept on the Studio engine automatically, so
 * nobody edits it anywhere else.
 */

const EMPTY_ASSISTANT = {
  name: '',
  purpose: '',
  first_message: '',
  system_prompt: '',
  voice_settings: null,
  transfer_settings: null,
  structured_outputs: [],
};

/** A field label as the key rules and reports address it by. */
export function fieldKey(label) {
  return (label || '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .replace(/^(\d)/, 'f_$1')
    .slice(0, 40);
}

export default function AssistantsPage() {
  const { hasRole } = useAuth();
  const canEdit = hasRole('supervisor');
  const list = useQuery(({ signal }) => assistantsApi.list({ signal }));
  const [editing, setEditing] = useState(null);
  const [testing, setTesting] = useState(null);

  const rows = list.data || [];

  return (
    <>
      <PageHeader
        title="Assistants"
        description="Configure each assistant: its purpose, system prompt, voice, transfers and structured outputs."
        actions={
          canEdit && (
            <Button onClick={() => setEditing({ ...EMPTY_ASSISTANT })}>
              <Plus className="h-4 w-4" aria-hidden /> Create assistant
            </Button>
          )
        }
      />

      <Card>
        {list.error ? (
          <div className="p-4">
            <ErrorState error={list.error} onRetry={list.refetch} />
          </div>
        ) : list.isInitialLoad ? (
          <Spinner label="Loading assistants" />
        ) : rows.length === 0 ? (
          <EmptyState
            icon={Workflow}
            title="No assistants yet"
            description="Create one for each kind of call the AI makes or answers — a payment reminder, an appointment confirmation, a follow-up survey."
            action={
              canEdit && (
                <Button onClick={() => setEditing({ ...EMPTY_ASSISTANT })}>
                  <Plus className="h-4 w-4" aria-hidden /> Create assistant
                </Button>
              )
            }
          />
        ) : (
          <DataTable
            columns={[
              {
                key: 'name',
                header: 'Assistant',
                render: (item) => (
                  <div className="min-w-0">
                    <p className="flex flex-wrap items-center gap-2 font-medium">
                      {item.name}
                      {item.is_default && <Badge tone="info">Default</Badge>}
                    </p>
                    {item.purpose && (
                      <p className="line-clamp-1 text-xs text-muted-foreground">{item.purpose}</p>
                    )}
                  </div>
                ),
              },
              {
                key: 'structured_outputs',
                header: 'Structured outputs',
                render: (item) =>
                  item.structured_outputs.length ? (
                    <span className="text-sm">{item.structured_outputs.map((field) => field.label).join(', ')}</span>
                  ) : (
                    <span className="text-xs text-muted-foreground">A summary only</span>
                  ),
              },
              {
                key: 'usage',
                header: 'Used by',
                render: (item) => (
                  <span className="text-xs text-muted-foreground">
                    {item.campaign_count} campaign{item.campaign_count === 1 ? '' : 's'} · {item.number_count} number
                    {item.number_count === 1 ? '' : 's'}
                  </span>
                ),
              },
              {
                key: 'engine_sync_status',
                header: ENGINE_LABELS[ENGINE.STUDIO],
                render: (item) => (
                  <Badge tone={ENGINE_SYNC_TONES[item.engine_sync_status] || 'neutral'}>
                    {labelFor(ENGINE_SYNC_LABELS, item.engine_sync_status)}
                  </Badge>
                ),
              },
              {
                key: 'actions',
                header: '',
                align: 'right',
                render: (item) => (
                  <div className="flex justify-end gap-1">
                    {canEdit && (
                      <Button variant="outline" size="sm" onClick={() => setTesting(item)}>
                        <AudioLines aria-hidden /> Talk to assistant
                      </Button>
                    )}
                    <Button variant="ghost" size="sm" onClick={() => setEditing(item)}>
                      {canEdit ? 'Edit' : 'View'}
                    </Button>
                  </div>
                ),
              },
            ]}
            rows={rows}
          />
        )}
      </Card>

      {editing && (
        <AssistantDialog
          initial={editing}
          canEdit={canEdit}
          onClose={() => setEditing(null)}
          onSaved={() => list.refetch()}
        />
      )}

      {testing && (
        <Suspense fallback={null}>
          <TestCallDialog assistant={testing} onClose={() => setTesting(null)} />
        </Suspense>
      )}
    </>
  );
}

// ================================================================ editor
function AssistantDialog({ initial, canEdit, onClose, onSaved }) {
  const isNew = !initial.id;
  const [form, setForm] = useState(() => ({
    ...EMPTY_ASSISTANT,
    ...initial,
    purpose: initial.purpose || '',
    first_message: initial.first_message || '',
  }));
  const [confirmDelete, setConfirmDelete] = useState(false);
  const promptRef = useRef(null);

  // The saved assistant, with a live check for edits made on the Studio engine.
  const saved = useQuery(({ signal }) => assistantsApi.get(initial.id, { signal }), {
    deps: [initial.id],
    enabled: !isNew,
  });
  const variables = useQuery(({ signal }) => assistantsApi.variables({ signal }));
  const settings = useQuery(({ signal }) => settingsApi.get({ signal }));
  const engines = useQuery(({ signal }) => settingsApi.engines({ signal }));
  const strictest = strictestEngine(engines.data, settings.data?.available_voice_providers);

  const set = (patch) => setForm((current) => ({ ...current, ...patch }));

  const payload = () => ({
    name: form.name.trim(),
    purpose: form.purpose.trim() || null,
    first_message: form.first_message.trim() || null,
    system_prompt: form.system_prompt,
    voice_settings: form.voice_settings?.voice_id ? form.voice_settings : null,
    transfer_settings: transferPayload(form.transfer_settings),
    structured_outputs: form.structured_outputs.map(({ key, label, type, options, description }) => ({
      key,
      label: label.trim(),
      type,
      options: type === 'choice' ? options : [],
      description: description?.trim() || null,
    })),
  });

  const save = useMutation(
    () => (isNew ? assistantsApi.create(payload()) : assistantsApi.update(initial.id, payload())),
    {
      onSuccess: (result) => {
        onSaved();
        if (isNew || result.engine_sync_status !== 'error') onClose();
        else saved.refetch();
      },
    },
  );
  const sync = useMutation(() => assistantsApi.sync(initial.id), {
    onSuccess: () => {
      saved.refetch();
      onSaved();
    },
  });
  const remove = useMutation(() => assistantsApi.remove(initial.id), {
    onSuccess: () => {
      onSaved();
      onClose();
    },
  });

  const insertVariable = (name) => {
    const placeholder = `{{${name}}}`;
    const element = promptRef.current;
    if (!element) {
      set({ system_prompt: form.system_prompt + placeholder });
      return;
    }
    const start = element.selectionStart ?? form.system_prompt.length;
    const end = element.selectionEnd ?? start;
    set({ system_prompt: form.system_prompt.slice(0, start) + placeholder + form.system_prompt.slice(end) });
    requestAnimationFrame(() => {
      element.focus();
      element.setSelectionRange(start + placeholder.length, start + placeholder.length);
    });
  };

  const outputsValid = form.structured_outputs.every(
    (output) => output.label.trim() && output.key && (output.type !== 'choice' || output.options.length >= 2),
  );
  const keys = form.structured_outputs.map((output) => output.key);
  const keysDistinct = new Set(keys).size === keys.length;
  const ready =
    form.name.trim() &&
    form.system_prompt.trim().length >= 20 &&
    outputsValid &&
    keysDistinct &&
    (!form.transfer_settings || transferComplete(form.transfer_settings));

  const status = saved.data?.engine_sync_status;
  const studioConnected = (settings.data?.available_voice_providers || []).includes(ENGINE.STUDIO);

  return (
    <Dialog
      open
      onClose={onClose}
      size="lg"
      title={isNew ? 'Create assistant' : form.name || 'Assistant'}
      description="Everything the assistant needs for this kind of call. Saved here; every engine runs what is saved."
      footer={
        canEdit ? (
          <div className="flex w-full flex-wrap items-center justify-between gap-2">
            {!isNew ? (
              confirmDelete ? (
                <span className="flex items-center gap-2">
                  <Button variant="danger" size="sm" isPending={remove.isPending} onClick={() => remove.mutate().catch(() => {})}>
                    Delete for good
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => setConfirmDelete(false)}>
                    Keep it
                  </Button>
                </span>
              ) : (
                <Button variant="ghost" size="sm" onClick={() => setConfirmDelete(true)}>
                  <Trash2 className="h-4 w-4" aria-hidden /> Delete
                </Button>
              )
            ) : (
              <span />
            )}
            <span className="flex gap-2">
              <Button variant="outline" onClick={onClose}>
                Cancel
              </Button>
              <Button isPending={save.isPending} disabled={!ready} onClick={() => save.mutate().catch(() => {})}>
                {isNew ? 'Create assistant' : 'Save changes'}
              </Button>
            </span>
          </div>
        ) : (
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
        )
      }
    >
      <div className="space-y-5">
        <ErrorState error={save.error || remove.error || sync.error} />

        {!isNew && studioConnected && status && (
          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-border p-3 text-sm">
            <Badge tone={ENGINE_SYNC_TONES[status] || 'neutral'}>{labelFor(ENGINE_SYNC_LABELS, status)}</Badge>
            <span className="min-w-0 flex-1 text-muted-foreground">
              {status === 'synced' && 'The Studio engine is running exactly what you see here.'}
              {status === 'changed_in_engine' &&
                'This assistant was changed outside the platform. Update the engine to put back what is saved here.'}
              {status === 'error' && (saved.data?.engine_sync_error || 'The last update to the Studio engine failed.')}
              {status === 'not_synced' && 'Not on the Studio engine yet. Update it before a Studio engine campaign uses it.'}
            </span>
            {canEdit && status !== 'synced' && (
              <Button size="sm" variant="outline" isPending={sync.isPending} onClick={() => sync.mutate().catch(() => {})}>
                <RefreshCw className="h-4 w-4" aria-hidden /> Update engine
              </Button>
            )}
          </div>
        )}

        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Name" required>
            <Input
              value={form.name}
              disabled={!canEdit}
              placeholder="Payment reminder"
              onChange={(event) => set({ name: event.target.value })}
            />
          </Field>
          <Field label="First message" hint="Spoken word for word when the call connects. Leave blank to let the assistant open.">
            <Input
              value={form.first_message}
              disabled={!canEdit}
              placeholder="Hi {{first_name}}, it's Sam from…"
              onChange={(event) => set({ first_message: event.target.value })}
            />
          </Field>
        </div>

        <Field label="Purpose" hint="What this call is for. The assistant is given it as its goal.">
          <Textarea
            value={form.purpose}
            disabled={!canEdit}
            className="min-h-[64px]"
            placeholder="Get a date the customer will pay their overdue invoice."
            onChange={(event) => set({ purpose: event.target.value })}
          />
        </Field>

        <Field label="System prompt" required hint="How the assistant should behave and what it should say. At least a couple of sentences.">
          <Textarea
            ref={promptRef}
            value={form.system_prompt}
            disabled={!canEdit}
            className="min-h-[200px] font-mono text-xs"
            placeholder="You are calling {{first_name}} about invoice {{invoice_number}} for {{amount_owed}}…"
            onChange={(event) => set({ system_prompt: event.target.value })}
          />
        </Field>
        {canEdit && (variables.data || []).length > 0 && (
          <div className="-mt-3 flex flex-wrap items-center gap-1.5" aria-label="Insert a contact detail">
            <span className="text-xs text-muted-foreground">Insert:</span>
            {variables.data.map((variable) => (
              <button
                key={variable.name}
                type="button"
                title={variable.description}
                className="rounded-md border border-border px-1.5 py-0.5 font-mono text-[11px] hover:bg-accent"
                onClick={() => insertVariable(variable.name)}
              >
                {`{{${variable.name}}}`}
              </button>
            ))}
          </div>
        )}

        <StructuredOutputsEditor
          value={form.structured_outputs}
          disabled={!canEdit}
          onChange={(structured_outputs) => set({ structured_outputs })}
        />

        {settings.data?.voice_catalogue_available && strictest && (
          <Field label="Voice" hint="How the assistant sounds. Leave unset to use your organisation's default voice.">
            <VoicePicker
              provider={strictest.provider}
              value={form.voice_settings}
              disabled={!canEdit}
              onChange={(voice) => set({ voice_settings: voice })}
            />
          </Field>
        )}

        <FieldGroup label="Transfer call" hint="Where the assistant may transfer the call. Leave empty if it should not.">
          <TransferEditor
            provider={strictest?.provider}
            supportsWarm={strictest ? strictest.supports_warm_transfer : true}
            value={form.transfer_settings}
            disabled={!canEdit}
            onChange={(transfer_settings) => set({ transfer_settings })}
          />
        </FieldGroup>

        {!isNew && saved.data && (
          <p className="text-xs text-muted-foreground">
            Used by {saved.data.campaign_count} campaign{saved.data.campaign_count === 1 ? '' : 's'} and{' '}
            {saved.data.number_count} number{saved.data.number_count === 1 ? '' : 's'}
            {saved.data.is_default ? ', and it is your default assistant' : ''}. Changes apply to calls placed from now on.
          </p>
        )}
      </div>
    </Dialog>
  );
}

// ===================================================== structured outputs
const NEW_OUTPUT = { key: '', label: '', type: 'yes_no', options: [], description: '', isNew: true };

function StructuredOutputsEditor({ value, onChange, disabled }) {
  const update = (index, patch) =>
    onChange(
      value.map((field, position) => {
        if (position !== index) return field;
        const next = { ...field, ...patch };
        // A new field's key follows its label; a saved field's key never
        // changes, because rules and reports already address it.
        if (field.isNew && 'label' in patch) next.key = fieldKey(patch.label);
        return next;
      }),
    );

  return (
    <FieldGroup
      label="Structured outputs"
      hint="What the assistant extracts from every call. Each answer is stored on the call, shown in history, and can trigger automations — for example, set a contact's status when they promise to pay."
    >
      <div className="space-y-3">
        {value.map((field, index) => (
          <div key={index} className="grid gap-2 rounded-lg border border-border p-3 sm:grid-cols-[minmax(0,1fr)_9rem_auto]">
            <Input
              aria-label={`Output ${index + 1} label`}
              value={field.label}
              disabled={disabled}
              placeholder="Promised to pay"
              onChange={(event) => update(index, { label: event.target.value })}
            />
            <Select
              aria-label={`Output ${index + 1} type`}
              value={field.type}
              disabled={disabled}
              onChange={(event) => update(index, { type: event.target.value })}
            >
              {Object.entries(STRUCTURED_OUTPUT_TYPE_LABELS).map(([type, label]) => (
                <option key={type} value={type}>
                  {label}
                </option>
              ))}
            </Select>
            {!disabled && (
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Remove output ${index + 1}`}
                onClick={() => onChange(value.filter((_, position) => position !== index))}
              >
                <Trash2 className="h-4 w-4" aria-hidden />
              </Button>
            )}
            {field.type === 'choice' && (
              <Input
                className="sm:col-span-3"
                aria-label={`Output ${index + 1} options`}
                value={field.options.join(', ')}
                disabled={disabled}
                placeholder="Options, separated by commas: Happy, Neutral, Upset"
                onChange={(event) =>
                  update(index, {
                    options: event.target.value
                      .split(',')
                      .map((option) => option.trim())
                      .filter(Boolean),
                  })
                }
              />
            )}
            <Input
              className="sm:col-span-3"
              aria-label={`Output ${index + 1} guidance`}
              value={field.description || ''}
              disabled={disabled}
              placeholder="Optional guidance for the assistant: how to ask, or what counts as yes"
              onChange={(event) => update(index, { description: event.target.value })}
            />
            {field.key && (
              <p className="text-[11px] text-muted-foreground sm:col-span-3">
                Stored as <span className="font-mono">answers.{field.key}</span>
              </p>
            )}
          </div>
        ))}
        {!disabled && value.length < 20 && (
          <Button variant="outline" size="sm" onClick={() => onChange([...value, { ...NEW_OUTPUT }])}>
            <Plus className="h-4 w-4" aria-hidden /> Add an output
          </Button>
        )}
      </div>
    </FieldGroup>
  );
}
