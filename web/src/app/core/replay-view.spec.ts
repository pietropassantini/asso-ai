import { Replay } from './api.models';
import { ReplayView } from './replay-view';
import fixture from '../../testing/replay-fixture.json';

const replay = fixture as unknown as Replay;

describe('ReplayView (real backend replay fixture)', () => {
  const view = new ReplayView(replay);

  it('has the deal plus 40 moves and clamps the step', () => {
    expect(view.lastIndex).toBe(40);
    expect(view.clamp(-3)).toBe(0);
    expect(view.clamp(99)).toBe(40);
    expect(view.clamp(Number.NaN)).toBe(0);
  });

  it('shows only the viewpoint hand face up by default (CP12 regression)', () => {
    const seats = view.seats(0, 1, false);
    expect(seats.map((s) => s.position)).toEqual([1, 2, 3, 4]);
    expect(seats[0].cards).toHaveLength(10);
    for (const other of seats.slice(1)) {
      expect(other.cards).toBeNull();
      expect(other.count).toBe(10);
    }
  });

  it('reveals every hand only on request', () => {
    const seats = view.seats(0, 2, true);
    expect(seats.every((s) => s.cards !== null && s.cards.length === 10)).toBe(true);
    const all = seats.flatMap((s) => s.cards ?? []);
    expect(new Set(all).size).toBe(40);
  });

  it('marks partners and the seat to move', () => {
    const seats = view.seats(0, 1, false);
    expect(seats.map((s) => s.partner)).toEqual([true, false, true, false]);
    const turn = replay.frames[0].turn;
    expect(seats.find((s) => s.isTurn)?.position).toBe(turn);
  });

  it('writes one Italian log line per move', () => {
    expect(view.log(0)).toEqual([]);
    const log = view.log(40);
    expect(log).toHaveLength(40);
    expect(log[0].text).toMatch(/^alpha gioca il .+/);
    expect(log.every((e) => e.player === 'alpha' || e.player === 'beta')).toBe(true);
  });

  it('publishes category outcomes only on the final frame', () => {
    const middle = view.scoreboard(20, 1);
    expect(middle.final).toBe(false);
    expect([middle.denari, middle.settebello, middle.primiera]).toEqual([
      'pending',
      'pending',
      'pending',
    ]);
    const end = view.scoreboard(40, 1);
    expect(end.final).toBe(true);
    expect(end.noi).toBe(replay.score!.hand_points.team_a);
    expect(end.loro).toBe(replay.score!.hand_points.team_b);
    expect(end.carte[0] + end.carte[1]).toBe(40);
    const flipped = view.scoreboard(40, 2);
    expect([flipped.noi, flipped.loro]).toEqual([end.loro, end.noi]);
  });

  it('agrees with the published play points (results consistent with backend)', () => {
    expect(replay.play.points).toEqual([
      replay.score!.hand_points.team_a,
      replay.score!.hand_points.team_b,
    ]);
  });

  it('refuses an empty replay (negative)', () => {
    expect(() => new ReplayView({ ...replay, frames: [] })).toThrow();
  });
});
