import { describe, expect, it } from 'vitest';
import { recordingDownloadUrl } from '../api/client';

describe('recordingDownloadUrl', () => {
  it('asks this API for a file to save, keeping the signature', () => {
    expect(recordingDownloadUrl('/api/v1/calls/7/recording?exp=1&sig=abc')).toMatch(
      /\/api\/v1\/calls\/7\/recording\?exp=1&sig=abc&download=true$/,
    );
  });

  it("leaves a provider's own address alone", () => {
    expect(recordingDownloadUrl('https://files.example/rec.wav')).toBe('https://files.example/rec.wav');
    expect(recordingDownloadUrl(null)).toBe('');
  });
});
