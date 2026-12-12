import React from 'react';
import { Link } from 'react-router-dom';
import { assistants as assistantsApi } from '../../api/endpoints';
import { useQuery } from '../../hooks/useApi';
import { Select } from '../ui';

/**
 * Choose an assistant.
 *
 * One picker for every place an AI assistant runs — a campaign, a single call, an
 * inbound number, the organisation default — so they all read the same list.
 * `emptyLabel` names what choosing nothing means in that place: "Use the
 * default assistant", or "None" where there is nothing to fall back to.
 */
export default function AssistantSelect({ value, onChange, emptyLabel, disabled = false, id, ariaLabel }) {
  const list = useQuery(({ signal }) => assistantsApi.list({ signal }));
  const items = list.data || [];

  return (
    <div className="space-y-1">
      <Select
        id={id}
        aria-label={ariaLabel || 'Assistant'}
        value={value ?? ''}
        disabled={disabled || list.isInitialLoad}
        onChange={(event) => onChange(event.target.value ? Number(event.target.value) : null)}
      >
        <option value="">{emptyLabel}</option>
        {items.map((item) => (
          <option key={item.id} value={item.id}>
            {item.name}
            {item.engine_sync_status === 'error' ? ' — engine update failed' : ''}
          </option>
        ))}
      </Select>
      {!list.isInitialLoad && items.length === 0 && (
        <p className="text-xs text-muted-foreground">
          No assistants yet.{' '}
          <Link to="/assistants" className="font-medium underline">
            Create one
          </Link>
          .
        </p>
      )}
    </div>
  );
}
