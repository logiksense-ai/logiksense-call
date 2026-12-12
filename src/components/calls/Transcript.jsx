import React from 'react';
import { Bot, User } from 'lucide-react';
import { parseTranscript } from '../../lib/transcript';
import { cn } from '../../lib/utils';

/**
 * A call transcript, shown as the conversation it was: the agent on one side,
 * the contact on the other. Text that is not turn-by-turn is shown verbatim.
 *
 * Takes either stored ``text`` (parsed into turns) or live ``turns`` already
 * split by speaker, so a call log and a conversation in progress read alike.
 */
export default function Transcript({ text, turns: liveTurns, contactLabel = 'Contact', agentLabel = 'Assistant' }) {
  const parsed = React.useMemo(() => (liveTurns ? null : parseTranscript(text)), [liveTurns, text]);
  const turns = liveTurns || parsed;

  if (!turns) {
    return <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed">{text}</pre>;
  }

  return (
    <ol className="space-y-4" aria-label="Transcript">
      {turns.map((turn, index) => {
        const isAgent = turn.role === 'agent';
        const Icon = isAgent ? Bot : User;
        return (
          // Turns never reorder or change, so their position is their identity.
          <li key={turn.id ?? index} className={cn('flex gap-3', !isAgent && 'flex-row-reverse')}>
            <span
              className={cn(
                'mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-border',
                isAgent ? 'bg-brand/10 text-brand' : 'bg-muted text-muted-foreground',
              )}
              aria-hidden
            >
              <Icon className="h-3.5 w-3.5" />
            </span>
            <div className={cn('min-w-0 max-w-[80%] space-y-1', !isAgent && 'text-right')}>
              <p className="text-xs font-medium text-muted-foreground">{isAgent ? agentLabel : contactLabel}</p>
              <p
                className={cn(
                  'inline-block whitespace-pre-wrap rounded-lg px-3 py-2 text-left text-sm leading-relaxed',
                  isAgent ? 'bg-muted/70' : 'border border-border bg-card',
                )}
              >
                {turn.text}
              </p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
