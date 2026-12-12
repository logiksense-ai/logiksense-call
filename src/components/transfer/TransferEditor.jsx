import React from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { ENGINE, ENGINE_LABELS, labelFor } from '../../lib/format';
import { Button, Callout, Field, Input, Textarea, Toggle } from '../ui';

/**
 * Where the assistant may transfer a live call to a person.
 *
 * Each destination is an extension or queue on the organisation's own PBX (a
 * SIP address) or a phone number, plus the sentence the agent reads to decide
 * *when* to transfer. That sentence is the only steering the model gets, so the
 * form asks for it as a description of the caller's situation, not a menu
 * label.
 *
 * Whether the person can be briefed before the caller is connected (a warm
 * transfer) is a property of the engine, published by the server. The switch
 * is disabled — with the reason — rather than allowed and downgraded later.
 */

const EMPTY = { label: '', target: '', description: '', warm: false, message: '' };

export default function TransferEditor({
  provider,
  value,
  onChange,
  supportsWarm = true,
  disabled = false,
  max = 8,
}) {
  const destinations = value?.destinations || [];

  const update = (index, patch) =>
    onChange({
      destinations: destinations.map((item, i) => (i === index ? { ...item, ...patch } : item)),
    });
  const remove = (index) => {
    const next = destinations.filter((_, i) => i !== index);
    onChange(next.length ? { destinations: next } : null);
  };
  const add = () => onChange({ destinations: [...destinations, { ...EMPTY }] });

  return (
    <div className="space-y-4">
      {!supportsWarm && provider && (
        <Callout size="sm">
            The {labelFor(ENGINE_LABELS, provider)} connects the caller straight
            through. Warm transfer is available on {ENGINE_LABELS[ENGINE.STUDIO]} campaigns.
          </Callout>
      )}

      {destinations.length === 0 && (
        <p className="text-sm text-muted-foreground">
          No transfer destinations. The assistant will finish every call itself.
        </p>
      )}

      <ul className="space-y-3">
        {destinations.map((item, index) => (
          <li key={index} className="space-y-3 rounded-lg border border-border p-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Name" hint="What the assistant calls it, e.g. Sales team">
                <Input
                  value={item.label}
                  disabled={disabled}
                  onChange={(event) => update(index, { label: event.target.value })}
                />
              </Field>
              <Field label="Destination" hint="sip:2001@pbx.example.com, or a phone number">
                <Input
                  value={item.target}
                  disabled={disabled}
                  placeholder="sip:sales@pbx.example.com"
                  onChange={(event) => update(index, { target: event.target.value })}
                />
              </Field>
            </div>
            <Field
              label="When to transfer"
              hint="Describe the caller's situation. The assistant reads this to decide."
            >
              <Textarea
                value={item.description}
                disabled={disabled}
                placeholder="The caller wants a quote, asks about pricing, or is ready to buy."
                onChange={(event) => update(index, { description: event.target.value })}
              />
            </Field>
            <Field label="Transfer message" hint="Optional. Spoken to the caller as the transfer begins.">
              <Input
                value={item.message || ''}
                disabled={disabled}
                placeholder="One moment, I'll put you through to the team."
                onChange={(event) => update(index, { message: event.target.value })}
              />
            </Field>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <Toggle
                checked={Boolean(item.warm)}
                disabled={disabled || !supportsWarm}
                onChange={(checked) => update(index, { warm: checked })}
                label="Warm transfer"
                description={
                  supportsWarm
                    ? 'The assistant briefs whoever answers on the conversation, then connects the caller.'
                    : 'Not available on this engine.'
                }
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={disabled}
                onClick={() => remove(index)}
                aria-label={`Remove ${item.label || 'destination'}`}
              >
                <Trash2 className="h-4 w-4" aria-hidden /> Remove
              </Button>
            </div>
          </li>
        ))}
      </ul>

      {destinations.length < max && (
        <Button type="button" variant="outline" size="sm" disabled={disabled} onClick={add}>
          <Plus className="h-4 w-4" aria-hidden /> Add a destination
        </Button>
      )}
    </div>
  );
}

/** True when every destination has what the server requires. */
export function transferComplete(value) {
  const items = value?.destinations || [];
  return (
    items.length > 0 &&
    items.every(
      (item) =>
        item.label?.trim() && item.target?.trim() && (item.description?.trim() || '').length >= 8,
    )
  );
}

/** Blank optional fields are omitted rather than sent as empty strings. */
export function transferPayload(value) {
  if (!value?.destinations?.length) return null;
  return {
    destinations: value.destinations.map(({ message, ...rest }) => ({
      ...rest,
      ...(message?.trim() ? { message: message.trim() } : {}),
    })),
  };
}
