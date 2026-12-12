import { useCallback, useEffect, useRef, useState } from 'react';
import { ParticipantKind, Room, RoomEvent, Track } from 'livekit-client';

/**
 * A live voice conversation with one of the organisation's agents, from the
 * browser: the same agent, voice and system prompt a caller gets, over the built-in
 * voice engine.
 *
 * The hook owns the media connection; components only render what it reports.
 *
 * - `status`: idle → connecting → waiting (for the agent) → live → ended | failed
 * - `agentState`: what the agent is doing right now (listening, thinking, speaking)
 * - `turns`: the conversation so far, updated word by word as it is transcribed
 */

/** Transcript stream and agent-state attribute the voice runtime publishes. */
const TRANSCRIPTION_TOPIC = 'lk.transcription';
const SEGMENT_ATTRIBUTE = 'lk.segment_id';
const AGENT_STATE_ATTRIBUTE = 'lk.agent.state';

/** How long to wait for the agent to join before giving up. */
const AGENT_JOIN_TIMEOUT_MS = 20_000;

export const CONVERSATION_STATUS = {
  idle: 'idle',
  connecting: 'connecting',
  waiting: 'waiting',
  live: 'live',
  ended: 'ended',
  failed: 'failed',
};

function microphoneMessage(error) {
  if (error?.name === 'NotAllowedError') {
    return 'Microphone access is blocked. Allow it for this site in your browser, then start the test again.';
  }
  if (error?.name === 'NotFoundError') {
    return 'No microphone was found. Connect one, then start the test again.';
  }
  return 'The microphone could not be started.';
}

export function useAgentConversation() {
  const roomRef = useRef(null);
  const audioRef = useRef(null);
  const joinTimerRef = useRef(null);
  const startedAtRef = useRef(null);

  const [status, setStatus] = useState(CONVERSATION_STATUS.idle);
  const [agentState, setAgentState] = useState(null);
  const [turns, setTurns] = useState([]);
  const [muted, setMuted] = useState(false);
  const [error, setError] = useState(null);
  const [elapsed, setElapsed] = useState(0);

  const upsertTurn = useCallback((id, role, text) => {
    setTurns((previous) => {
      const index = previous.findIndex((turn) => turn.id === id);
      if (index === -1) return [...previous, { id, role, text }];
      const next = previous.slice();
      next[index] = { ...next[index], text };
      return next;
    });
  }, []);

  const teardown = useCallback(() => {
    clearTimeout(joinTimerRef.current);
    const room = roomRef.current;
    roomRef.current = null;
    if (room) {
      room.unregisterTextStreamHandler(TRANSCRIPTION_TOPIC);
      room.removeAllListeners();
      room.disconnect();
    }
    if (audioRef.current) audioRef.current.replaceChildren();
  }, []);

  const start = useCallback(
    async ({ serverUrl, token }) => {
      teardown();
      setTurns([]);
      setError(null);
      setAgentState(null);
      setMuted(false);
      setElapsed(0);
      setStatus(CONVERSATION_STATUS.connecting);

      const room = new Room({ adaptiveStream: true, dynacast: true });
      roomRef.current = room;

      const isAgent = (participant) => participant?.kind === ParticipantKind.AGENT;
      const agentJoined = (participant) => {
        clearTimeout(joinTimerRef.current);
        startedAtRef.current = Date.now();
        setAgentState(participant.attributes?.[AGENT_STATE_ATTRIBUTE] || 'initializing');
        setStatus(CONVERSATION_STATUS.live);
      };

      room
        .on(RoomEvent.ParticipantConnected, (participant) => {
          if (isAgent(participant)) agentJoined(participant);
        })
        .on(RoomEvent.ParticipantAttributesChanged, (changed, participant) => {
          if (isAgent(participant) && changed[AGENT_STATE_ATTRIBUTE]) setAgentState(changed[AGENT_STATE_ATTRIBUTE]);
        })
        .on(RoomEvent.ParticipantDisconnected, (participant) => {
          // The agent leaving is the conversation ending, from either side.
          if (isAgent(participant)) {
            teardown();
            setStatus(CONVERSATION_STATUS.ended);
          }
        })
        .on(RoomEvent.TrackSubscribed, (track) => {
          if (track.kind === Track.Kind.Audio && audioRef.current) audioRef.current.appendChild(track.attach());
        })
        .on(RoomEvent.Disconnected, () => {
          if (roomRef.current === room) {
            roomRef.current = null;
            setStatus((current) =>
              current === CONVERSATION_STATUS.failed ? current : CONVERSATION_STATUS.ended,
            );
          }
        });

      room.registerTextStreamHandler(TRANSCRIPTION_TOPIC, async (reader, participantInfo) => {
        const id = reader.info.attributes?.[SEGMENT_ATTRIBUTE] || reader.info.id;
        const role = participantInfo.identity === room.localParticipant.identity ? 'contact' : 'agent';
        let text = '';
        for await (const chunk of reader) {
          text += chunk;
          upsertTurn(id, role, text);
        }
      });

      try {
        await room.connect(serverUrl, token);
        // Called from the click that started the test, so playback is allowed.
        await room.startAudio();
      } catch {
        if (roomRef.current !== room) return;
        teardown();
        setError('Could not connect to the voice engine. Check your connection and try again.');
        setStatus(CONVERSATION_STATUS.failed);
        return;
      }

      // Ended or restarted while connecting: this attempt no longer owns the dialog.
      if (roomRef.current !== room) return;

      try {
        await room.localParticipant.setMicrophoneEnabled(true);
      } catch (microphoneError) {
        if (roomRef.current !== room) return;
        teardown();
        setError(microphoneMessage(microphoneError));
        setStatus(CONVERSATION_STATUS.failed);
        return;
      }

      if (roomRef.current !== room) return;
      const present = Array.from(room.remoteParticipants.values()).find(isAgent);
      if (present) {
        agentJoined(present);
      } else {
        setStatus(CONVERSATION_STATUS.waiting);
        joinTimerRef.current = setTimeout(() => {
          teardown();
          setError('The assistant did not join. Try again in a moment.');
          setStatus(CONVERSATION_STATUS.failed);
        }, AGENT_JOIN_TIMEOUT_MS);
      }
    },
    [teardown, upsertTurn],
  );

  const end = useCallback(() => {
    if (!roomRef.current) return;
    teardown();
    setStatus(CONVERSATION_STATUS.ended);
  }, [teardown]);

  const toggleMute = useCallback(async () => {
    const room = roomRef.current;
    if (!room) return;
    const next = !muted;
    await room.localParticipant.setMicrophoneEnabled(!next);
    setMuted(next);
  }, [muted]);

  /** For a failure the server explains better than the browser can. */
  const fail = useCallback(
    (message) => {
      teardown();
      setError(message);
      setStatus(CONVERSATION_STATUS.failed);
    },
    [teardown],
  );

  useEffect(() => {
    if (status !== CONVERSATION_STATUS.live) return undefined;
    const timer = setInterval(() => setElapsed(Math.floor((Date.now() - startedAtRef.current) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [status]);

  useEffect(() => teardown, [teardown]);

  return { status, agentState, turns, muted, error, elapsed, start, end, fail, toggleMute, audioRef };
}
