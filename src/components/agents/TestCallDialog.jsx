import React, { useEffect, useRef, useState } from 'react';
import { Mic, MicOff, PhoneOff } from 'lucide-react';
import { assistants as assistantsApi } from '../../api/endpoints';
import { CONVERSATION_STATUS, useAgentConversation } from '../../hooks/useAgentConversation';
import { Button, Callout, Dialog } from '../ui';
import Transcript from '../calls/Transcript';
import { cn } from '../../lib/utils';

/**
 * Talk to an assistant from the browser before it calls anyone.
 *
 * Runs the saved assistant on the built-in voice engine — same system prompt,
 * voice and transfers a caller gets — and shows the conversation as it is transcribed.
 */

const { idle, connecting, waiting, live, ended, failed } = CONVERSATION_STATUS;

const AGENT_STATE_LABELS = {
  initializing: 'Getting ready',
  idle: 'Listening',
  listening: 'Listening',
  thinking: 'Thinking',
  speaking: 'Speaking',
};

/** How long, and how often, to ask how a finished test went. The final
 * report follows the end of a conversation by up to the analysis time. */
const RESULT_POLL_MS = 1500;
const RESULT_POLL_ATTEMPTS = 16;

function clock(seconds) {
  const minutes = Math.floor(seconds / 60);
  return `${minutes}:${String(seconds % 60).padStart(2, '0')}`;
}

function statusLabel(status, agentState) {
  if (status === connecting) return 'Connecting';
  if (status === waiting) return 'Waiting for the assistant';
  if (status === live) return AGENT_STATE_LABELS[agentState] || 'Listening';
  if (status === ended) return 'Conversation ended';
  if (status === failed) return 'Test did not run';
  return 'Ready when you are';
}

function Presence({ status, agentState }) {
  const speaking = status === live && agentState === 'speaking';
  const thinking = status === live && agentState === 'thinking';
  const active = status === live;
  const pending = status === connecting || status === waiting;
  return (
    <div className="relative flex h-24 w-24 items-center justify-center" aria-hidden>
      <span
        className={cn(
          'absolute inset-0 rounded-full border transition-colors',
          active ? 'border-brand/30' : 'border-border',
          speaking && 'animate-ping border-brand/40 [animation-duration:1.6s]',
        )}
      />
      <span
        className={cn(
          'absolute inset-3 rounded-full border-2 border-transparent',
          (thinking || pending) && 'animate-spin border-t-brand/70 [animation-duration:1.2s]',
        )}
      />
      <span
        className={cn(
          'h-12 w-12 rounded-full transition-all duration-300',
          active ? 'bg-brand shadow-[0_0_32px_-4px_hsl(var(--brand)/0.6)]' : 'bg-muted',
          speaking && 'scale-110',
        )}
      />
    </div>
  );
}

export default function TestCallDialog({ assistant, onClose }) {
  const conversation = useAgentConversation();
  const { status, agentState, turns, error, elapsed, muted } = conversation;
  const [reference, setReference] = useState(null);
  const [starting, setStarting] = useState(false);
  const [finalTurns, setFinalTurns] = useState(null);
  const scrollRef = useRef(null);

  const inProgress = status === connecting || status === waiting || status === live;

  const begin = async () => {
    setStarting(true);
    setFinalTurns(null);
    let session;
    try {
      session = await assistantsApi.startTest(assistant.id);
    } catch (startError) {
      conversation.fail(startError?.message || 'The test could not be started.');
      return;
    } finally {
      setStarting(false);
    }
    setReference(session.reference);
    // Not awaited: connecting can wait on the browser's microphone prompt,
    // and the dialog follows the conversation's own status from here.
    conversation.start({ serverUrl: session.server_url, token: session.token });
  };

  // Once it is over (or while the agent is late), ask how it went: a failure inside the engine is explained
  // by the server, and its transcript is the record if the live one is thin.
  useEffect(() => {
    // While waiting too: a session the engine could not run never brings an
    // agent into the room, and the server knows why before any timeout does.
    if (!reference || ![waiting, ended, failed].includes(status)) return undefined;
    let cancelled = false;
    let attempts = 0;
    const poll = async () => {
      attempts += 1;
      try {
        const result = await assistantsApi.testResult(assistant.id, reference);
        if (cancelled) return;
        if (result.state === 'failed') {
          conversation.fail(result.message);
          return;
        }
        if (result.state === 'ended') {
          if (result.transcript?.length) setFinalTurns(result.transcript);
          return;
        }
      } catch {
        // The result is a nicety; the conversation already happened.
        return;
      }
      if (attempts < RESULT_POLL_ATTEMPTS) setTimeout(() => !cancelled && poll(), RESULT_POLL_MS);
    };
    poll();
    return () => {
      cancelled = true;
    };
    // `conversation.fail` is stable; re-polling is keyed on the session ending.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reference, status, assistant.id]);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' });
  }, [turns]);

  const shownTurns = turns.length ? turns : finalTurns || [];
  const close = () => {
    conversation.end();
    onClose();
  };

  return (
    <Dialog
      open
      onClose={close}
      title="Talk to assistant"
      description={`Talk to ${assistant.name} from your browser. It runs exactly as it would on a call.`}
      footer={
        inProgress ? (
          <>
            <Button variant="outline" onClick={conversation.toggleMute} disabled={status !== live}>
              {muted ? <MicOff aria-hidden /> : <Mic aria-hidden />}
              {muted ? 'Unmute' : 'Mute'}
            </Button>
            <Button variant="danger" onClick={conversation.end}>
              <PhoneOff aria-hidden /> End
            </Button>
          </>
        ) : (
          <>
            <Button variant="outline" onClick={close}>
              Close
            </Button>
            <Button onClick={begin} isPending={starting}>
              <Mic aria-hidden /> {status === idle ? 'Start test' : 'Start again'}
            </Button>
          </>
        )
      }
    >
      <div className="space-y-4">
        <div className="flex flex-col items-center gap-3 rounded-lg border border-border bg-muted/30 px-4 py-6">
          <Presence status={status} agentState={agentState} />
          <div className="text-center" aria-live="polite">
            <p className="text-sm font-medium">{statusLabel(status, agentState)}</p>
            <p className="text-xs tabular-nums text-muted-foreground">
              {status === live ? clock(elapsed) : status === idle ? 'Your microphone is used for the test.' : ' '}
            </p>
          </div>
        </div>

        {error && (
          <Callout tone="critical" size="sm">
            {error}
          </Callout>
        )}

        <div
          ref={scrollRef}
          className="max-h-72 min-h-24 overflow-y-auto rounded-lg border border-border p-3"
          aria-label="Conversation"
        >
          {shownTurns.length ? (
            <Transcript turns={shownTurns} contactLabel="You" />
          ) : (
            <p className="py-6 text-center text-xs text-muted-foreground">
              {inProgress ? 'The conversation will appear here as you speak.' : 'Nothing said yet.'}
            </p>
          )}
        </div>
      </div>
      {/* Where the assistant's voice plays. */}
      <div ref={conversation.audioRef} className="hidden" />
    </Dialog>
  );
}
