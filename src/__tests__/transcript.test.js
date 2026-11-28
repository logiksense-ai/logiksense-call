import { parseTranscript } from '../lib/transcript';

describe('parseTranscript', () => {
  it('reads Vapi speakers as agent and contact turns', () => {
    expect(parseTranscript('AI: Hi, it is Ava.\nUser: Oh hi.')).toEqual([
      { role: 'agent', text: 'Hi, it is Ava.' },
      { role: 'contact', text: 'Oh hi.' },
    ]);
  });

  it('reads the platform fallback speakers too', () => {
    expect(parseTranscript('Assistant: Hello\nCaller: Hi')).toEqual([
      { role: 'agent', text: 'Hello' },
      { role: 'contact', text: 'Hi' },
    ]);
  });

  it('reads the built-in engine speakers', () => {
    expect(parseTranscript('Agent: Hi Mia\nContact: Friday works')).toEqual([
      { role: 'agent', text: 'Hi Mia' },
      { role: 'contact', text: 'Friday works' },
    ]);
  });

  it('keeps a wrapped line with the turn above it', () => {
    expect(parseTranscript('AI: First line\nsecond line\nUser: ok')).toEqual([
      { role: 'agent', text: 'First line\nsecond line' },
      { role: 'contact', text: 'ok' },
    ]);
  });

  it('keeps a colon inside what was said', () => {
    expect(parseTranscript('User: call me at 3:30')).toEqual([{ role: 'contact', text: 'call me at 3:30' }]);
  });

  it('gives up on text that is not turn by turn, so it is shown as sent', () => {
    expect(parseTranscript('The caller asked about pricing.')).toBeNull();
    expect(parseTranscript('Note: summary only')).toBeNull();
    expect(parseTranscript('')).toBeNull();
    expect(parseTranscript(null)).toBeNull();
  });
});
