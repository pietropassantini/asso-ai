import { parseCard, seatsAround, sortCards, teamOf } from './cards';

describe('cards', () => {
  it('parses canonical ids with Italian names', () => {
    expect(parseCard('7D').name).toBe('7 di denari');
    expect(parseCard('10C')).toMatchObject({
      rank: '10',
      suit: 'C',
      value: 10,
      corner: 'R',
      figure: true,
    });
    expect(parseCard('AS').name).toBe('Asso di spade');
    expect(parseCard('8B').name).toBe('Fante di bastoni');
    expect(parseCard('9D').corner).toBe('C');
  });

  it('rejects ids outside the frozen deck (negative)', () => {
    for (const bad of ['', '1D', '11C', '7X', 'd7', '7d', '10', 'A']) {
      expect(() => parseCard(bad)).toThrow();
    }
  });

  it('sorts by suit then value without mutating the input', () => {
    const input = ['10B', 'AD', '7C', '3D'];
    expect(sortCards(input)).toEqual(['AD', '3D', '7C', '10B']);
    expect(input).toEqual(['10B', 'AD', '7C', '3D']);
  });

  it('maps seats to teams and screen positions', () => {
    expect([1, 2, 3, 4].map(teamOf)).toEqual(['team_a', 'team_b', 'team_a', 'team_b']);
    expect(seatsAround(1)).toEqual([1, 2, 3, 4]);
    expect(seatsAround(3)).toEqual([3, 4, 1, 2]);
    expect(seatsAround(4)).toEqual([4, 1, 2, 3]);
  });
});
