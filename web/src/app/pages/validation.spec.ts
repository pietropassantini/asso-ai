import { safeNext } from './login/login';
import { MAX_ARCHIVE_BYTES, checkArchive } from './entrants/entrants';
import { TournamentDraft, buildTournament } from './dashboard/dashboard';

function file(name: string, size: number): File {
  const f = new File(['x'], name);
  Object.defineProperty(f, 'size', { value: size });
  return f;
}

describe('login redirect', () => {
  it('accepts in-app paths only (no open redirect)', () => {
    expect(safeNext('/tornei/1')).toBe('/tornei/1');
    for (const bad of [
      undefined,
      '',
      'https://evil.test',
      '//evil.test',
      '/\\evil.test',
      'tornei',
    ]) {
      expect(safeNext(bad)).toBe('/arena');
    }
  });
});

describe('upload checks', () => {
  it('accepts a valid archive and label', () => {
    expect(checkArchive(file('kai.asso', 1024), 'Kai v2')).toBeNull();
  });

  it('rejects missing, wrong, empty, oversized archives and bad labels', () => {
    expect(checkArchive(null, 'x')).not.toBeNull();
    expect(checkArchive(file('kai.zip', 10), 'Kai')).toMatch(/\.asso/);
    expect(checkArchive(file('kai.asso', 0), 'Kai')).toMatch(/vuoto/);
    expect(checkArchive(file('kai.asso', MAX_ARCHIVE_BYTES + 1), 'Kai')).toMatch(/grande/);
    expect(checkArchive(file('kai.asso', 10), '  ')).not.toBeNull();
    expect(checkArchive(file('kai.asso', 10), 'Kai, Minerva')).toMatch(/non valido/);
    expect(checkArchive(file('kai.asso', 10), '-kai')).toMatch(/non valido/);
  });
});

describe('tournament form', () => {
  const base: TournamentDraft = {
    name: ' Rookie Cup ',
    description: '',
    mode: 'clone',
    distributions: 100,
    execution_class: 'development',
    sizing_reference: 'ignored',
  };

  it('builds a development tournament without a sizing reference', () => {
    expect(buildTournament(base, 'ed1')).toEqual({
      name: 'Rookie Cup',
      description: null,
      mode: 'clone',
      distributions: 100,
      execution_class: 'development',
      edition_id: 'ed1',
      sizing_reference: null,
    });
  });

  it('requires edition, name, positive integer distributions', () => {
    expect(typeof buildTournament(base, '')).toBe('string');
    expect(typeof buildTournament({ ...base, name: '' }, 'ed1')).toBe('string');
    expect(typeof buildTournament({ ...base, distributions: 0 }, 'ed1')).toBe('string');
    expect(typeof buildTournament({ ...base, distributions: 1.5 }, 'ed1')).toBe('string');
  });

  it('requires a 64-hex sizing digest for official tournaments', () => {
    const official = { ...base, execution_class: 'official' as const };
    expect(typeof buildTournament({ ...official, sizing_reference: 'abc' }, 'ed1')).toBe('string');
    const ok = buildTournament({ ...official, sizing_reference: 'a'.repeat(64) }, 'ed1');
    expect(ok).toMatchObject({ execution_class: 'official', sizing_reference: 'a'.repeat(64) });
  });
});
