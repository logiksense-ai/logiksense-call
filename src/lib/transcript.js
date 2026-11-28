/**
 * Reading a call transcript as a conversation.
 *
 * Voice engines deliver transcripts as text, one "Speaker: words" line per
 * turn. Vapi writes "AI" / "User"; the platform's own fallback (built from
 * provider messages) and SignalWire write "Assistant" / "Caller"; the built-in
 * engine writes "Agent" / "Contact". A long turn
 * may wrap onto lines with no speaker, which belong to the turn above.
 *
 * Anything that does not read as turns comes back as `null`, and the caller
 * shows the text exactly as the provider sent it — a transcript is never
 * dropped for being in an unexpected shape.
 */

const AGENT_SPEAKERS = new Set(['ai', 'assistant', 'bot', 'agent']);
const CONTACT_SPEAKERS = new Set(['user', 'caller', 'customer', 'human', 'contact']);
const TURN = /^\s*([A-Za-z]+)\s*:\s?(.*)$/;

/** @returns {{ role: 'agent' | 'contact', text: string }[] | null} */
export function parseTranscript(text) {
  if (typeof text !== 'string' || !text.trim()) return null;

  const turns = [];
  for (const line of text.split(/\r?\n/)) {
    const match = TURN.exec(line);
    const speaker = match?.[1].toLowerCase();
    const role = AGENT_SPEAKERS.has(speaker) ? 'agent' : CONTACT_SPEAKERS.has(speaker) ? 'contact' : null;

    if (role) {
      turns.push({ role, text: match[2].trim() });
    } else if (line.trim()) {
      // Text before any speaker means this is not a turn-by-turn transcript.
      if (!turns.length) return null;
      const last = turns[turns.length - 1];
      last.text = last.text ? `${last.text}\n${line.trim()}` : line.trim();
    }
  }

  const spoken = turns.filter((turn) => turn.text);
  return spoken.length ? spoken : null;
}
