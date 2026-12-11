import React from 'react';
import { Callout } from '../ui';
import { formatDateTime } from '../../lib/format';

/**
 * Whether the organisation can call, when billing says it may soon not:
 * paused outright, or inside the grace period after a failed renewal.
 * Renders nothing while the account is in good standing.
 */
export default function StandingNotice({ account, isAdmin, size = 'md', action }) {
  if (!account) return null;
  if (account.paused_reason) {
    return (
      <Callout tone="critical" title="Calling is paused" size={size} action={action}>
        {account.paused_reason}
        {!isAdmin && ' An administrator can fix this.'}
      </Callout>
    );
  }
  if (account.grace_ends_at) {
    return (
      <Callout tone="warning" title="Your last payment didn’t go through" size={size} action={action}>
        Calling continues until {formatDateTime(account.grace_ends_at)}.{' '}
        {isAdmin ? 'Update your card in Manage billing to keep it running.' : 'Let an administrator know.'}
      </Callout>
    );
  }
  return null;
}
