import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * Assistants, as the client asked for them: a new kind of AI call set up
 * in the portal — system prompt, purpose, what it must find out — with no
 * development and no visit to the engine's own console.
 */

vi.mock('../api/endpoints', () => ({
  assistants: {
    list: vi.fn(),
    get: vi.fn(),
    variables: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    sync: vi.fn(),
    remove: vi.fn(),
  },
  settings: { get: vi.fn(), engines: vi.fn() },
  voices: { list: vi.fn(), models: vi.fn() },
}));

vi.mock('../auth/AuthProvider', async () => {
  const actual = await vi.importActual('../auth/AuthProvider');
  return { ...actual, useAuth: () => ({ hasRole: () => true, user: { id: 1 } }) };
});

import { assistants as assistantsApi, settings as settingsApi } from '../api/endpoints';
import AssistantsPage, { fieldKey } from '../pages/AssistantsPage';

const SYSTEM_PROMPT = 'You are calling about an overdue invoice. Be brief, polite and clear.';

const saved = (overrides = {}) => ({
  id: 4,
  name: 'Payment reminder',
  purpose: 'Get a date they will pay.',
  first_message: null,
  system_prompt: SYSTEM_PROMPT,
  voice_settings: null,
  transfer_settings: null,
  structured_outputs: [{ key: 'promised_to_pay', label: 'Promised to pay', type: 'yes_no', options: [], description: null }],
  engine_sync_status: 'synced',
  engine_sync_error: null,
  campaign_count: 2,
  number_count: 1,
  is_default: true,
  ...overrides,
});

function renderPage() {
  return render(
    <MemoryRouter>
      <AssistantsPage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  assistantsApi.list.mockResolvedValue([]);
  assistantsApi.variables.mockResolvedValue([
    { name: 'first_name', description: "The contact's first name." },
    { name: 'invoice_number', description: 'From your imported contact data.' },
  ]);
  settingsApi.get.mockResolvedValue({ available_voice_providers: ['studio', 'express'], voice_catalogue_available: false });
  settingsApi.engines.mockResolvedValue([
    { provider: 'studio', supports_custom_voices: true, supports_warm_transfer: true },
    { provider: 'express', supports_custom_voices: false, supports_warm_transfer: false },
  ]);
});

describe('field keys', () => {
  it('turns a label into the key rules and reports address', () => {
    expect(fieldKey('Promised to pay?')).toBe('promised_to_pay');
    expect(fieldKey('  2nd contact date ')).toBe('f_2nd_contact_date');
  });
});

describe('setting up an assistant', () => {
  it('invites the first assistant when there are none', async () => {
    renderPage();
    expect(await screen.findByText('No assistants yet')).toBeInTheDocument();
  });

  it('creates an assistant with a system prompt, placeholders and structured outputs', async () => {
    assistantsApi.create.mockResolvedValue(saved({ id: 9 }));
    renderPage();
    await userEvent.click((await screen.findAllByRole('button', { name: /Create assistant/i }))[0]);

    const dialog = await screen.findByRole('dialog');
    await userEvent.type(within(dialog).getByPlaceholderText('Payment reminder'), 'Payment reminder');
    await userEvent.type(within(dialog).getByLabelText(/Purpose/i), 'Get a date they will pay.');
    const prompt = within(dialog).getByLabelText(/^System prompt/i);
    fireEvent.change(prompt, { target: { value: SYSTEM_PROMPT + ' Invoice ' } });
    await userEvent.click(within(dialog).getByRole('button', { name: '{{invoice_number}}' }));
    expect(prompt.value).toContain('{{invoice_number}}');

    await userEvent.click(within(dialog).getByRole('button', { name: /Add an output/i }));
    await userEvent.type(within(dialog).getByLabelText('Output 1 label'), 'Promised to pay');
    expect(within(dialog).getByText('answers.promised_to_pay')).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole('button', { name: /Add an output/i }));
    await userEvent.type(within(dialog).getByLabelText('Output 2 label'), 'Mood');
    await userEvent.selectOptions(within(dialog).getByLabelText('Output 2 type'), 'choice');
    // A choice needs its options before the assistant can be saved.
    expect(within(dialog).getByRole('button', { name: /Create assistant/i })).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText('Output 2 options'), { target: { value: 'Happy, Upset' } });

    await userEvent.click(within(dialog).getByRole('button', { name: /Create assistant/i }));
    await waitFor(() => expect(assistantsApi.create).toHaveBeenCalled());
    const sent = assistantsApi.create.mock.calls[0][0];
    expect(sent.name).toBe('Payment reminder');
    expect(sent.system_prompt).toContain('{{invoice_number}}');
    expect(sent.structured_outputs).toEqual([
      { key: 'promised_to_pay', label: 'Promised to pay', type: 'yes_no', options: [], description: null },
      { key: 'mood', label: 'Mood', type: 'choice', options: ['Happy', 'Upset'], description: null },
    ]);
  });

  it('keeps a saved field’s key when its label changes', async () => {
    assistantsApi.list.mockResolvedValue([saved()]);
    assistantsApi.get.mockResolvedValue(saved());
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    const dialog = await screen.findByRole('dialog');
    const label = within(dialog).getByLabelText('Output 1 label');
    await userEvent.clear(label);
    await userEvent.type(label, 'Agreed to pay');
    expect(within(dialog).getByText('answers.promised_to_pay')).toBeInTheDocument();
  });
});

describe('the Studio engine copy', () => {
  it('lists each assistant with where it is used and whether the engine matches', async () => {
    assistantsApi.list.mockResolvedValue([saved(), saved({ id: 5, name: 'Survey', is_default: false, engine_sync_status: 'error' })]);
    renderPage();
    expect(await screen.findByText('Payment reminder')).toBeInTheDocument();
    expect(screen.getByText('Default')).toBeInTheDocument();
    expect(screen.getByText('Up to date')).toBeInTheDocument();
    expect(screen.getByText('Update failed')).toBeInTheDocument();
    expect(screen.queryByText(/vapi/i)).not.toBeInTheDocument();
    expect(screen.getAllByText(/2 campaigns · 1 number/).length).toBeGreaterThan(0);
  });

  it('says when the assistant was changed outside the platform, and puts it back', async () => {
    assistantsApi.list.mockResolvedValue([saved()]);
    assistantsApi.get.mockResolvedValueOnce(saved({ engine_sync_status: 'changed_in_engine' })).mockResolvedValue(saved());
    assistantsApi.sync.mockResolvedValue(saved());
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    const dialog = await screen.findByRole('dialog');

    expect(await within(dialog).findByText(/was changed outside the platform/i)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: /Update engine/i }));
    await waitFor(() => expect(assistantsApi.sync).toHaveBeenCalledWith(4));
  });

  it('shows why a sync failed', async () => {
    assistantsApi.list.mockResolvedValue([saved({ engine_sync_status: 'error' })]);
    assistantsApi.get.mockResolvedValue(saved({ engine_sync_status: 'error', engine_sync_error: 'The Studio engine key was rejected.' }));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    expect(await screen.findByText('The Studio engine key was rejected.')).toBeInTheDocument();
  });

  it('explains when an assistant cannot be deleted', async () => {
    assistantsApi.list.mockResolvedValue([saved()]);
    assistantsApi.get.mockResolvedValue(saved());
    assistantsApi.remove.mockRejectedValue(
      Object.assign(new Error("'Payment reminder' cannot be deleted: it is the default assistant."), {
        message: "'Payment reminder' cannot be deleted: it is the default assistant.",
      }),
    );
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: /^Delete$/ }));
    await userEvent.click(within(dialog).getByRole('button', { name: /Delete for good/i }));
    expect(await within(dialog).findByText(/it is the default assistant/)).toBeInTheDocument();
  });
});
