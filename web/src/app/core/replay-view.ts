import { HandScore, Replay, ReplayFrame, TeamKey } from './api.models';
import { parseCard, seatsAround, sortCards, teamOf } from './cards';

/** One line of the move log ("Registro mosse"). */
export interface LogEntry {
  move: number;
  position: number;
  player: string;
  text: string;
  kind: 'play' | 'capture' | 'scopa';
  card: string;
}

export type CategoryOutcome = 'noi' | 'loro' | 'pari' | 'pending';

export interface ScoreBoard {
  noi: number;
  loro: number;
  /** Captured cards so far: [noi, loro]. */
  carte: [number, number];
  scope: [number, number];
  denari: CategoryOutcome;
  settebello: CategoryOutcome;
  primiera: CategoryOutcome;
  carteOutcome: CategoryOutcome;
  final: boolean;
}

export interface SeatView {
  position: number;
  player: string;
  team: TeamKey;
  partner: boolean;
  /** Face-up cards, or null when the hand is hidden (only a count is shown). */
  cards: string[] | null;
  count: number;
  isTurn: boolean;
  justPlayed: string | null;
}

/**
 * Pure projection of a replay frame for the table view.
 *
 * The backend only serves replays of completed tournaments; on top of that
 * the view shows face-up only the viewpoint seat unless `revealAll` is set,
 * mirroring what that seat could see.
 */
export class ReplayView {
  constructor(readonly replay: Replay) {
    if (replay.frames.length === 0) {
      throw new Error('a replay needs at least the initial frame');
    }
  }

  get lastIndex(): number {
    return this.replay.frames.length - 1;
  }

  frame(index: number): ReplayFrame {
    return this.replay.frames[this.clamp(index)];
  }

  clamp(index: number): number {
    if (!Number.isFinite(index)) {
      return 0;
    }
    return Math.min(Math.max(Math.trunc(index), 0), this.lastIndex);
  }

  player(position: number): string {
    return this.replay.play.seats[position - 1] ?? `Posto ${position}`;
  }

  /** Seats in screen order: bottom (viewpoint), right, top (partner), left. */
  seats(index: number, viewpoint: number, revealAll: boolean): SeatView[] {
    const frame = this.frame(index);
    const myTeam = teamOf(viewpoint);
    return seatsAround(viewpoint).map((position) => {
      const hand = frame.hands[String(position)] ?? [];
      const visible = revealAll || position === viewpoint;
      return {
        position,
        player: this.player(position),
        team: teamOf(position),
        partner: teamOf(position) === myTeam,
        cards: visible ? sortCards(hand) : null,
        count: hand.length,
        isTurn: frame.turn === position,
        justPlayed: frame.position === position ? frame.card : null,
      };
    });
  }

  log(index: number): LogEntry[] {
    const entries: LogEntry[] = [];
    const upto = this.clamp(index);
    for (let i = 1; i <= upto; i++) {
      const frame = this.replay.frames[i];
      if (frame.position === null || frame.card === null) {
        continue;
      }
      const player = this.player(frame.position);
      const card = parseCard(frame.card).name;
      let text: string;
      let kind: LogEntry['kind'] = 'play';
      if (frame.capture.length === 0) {
        text = `${player} gioca il ${card}`;
      } else {
        const taken = frame.capture.map((id) => parseCard(id).name).join(', ');
        text = `${player} gioca il ${card} e prende ${taken}`;
        kind = frame.scopa ? 'scopa' : 'capture';
        if (frame.scopa) {
          text += ' — scopa!';
        }
      }
      entries.push({
        move: frame.move,
        position: frame.position,
        player,
        text,
        kind,
        card: frame.card,
      });
    }
    return entries;
  }

  scoreboard(index: number, viewpoint: number): ScoreBoard {
    const frame = this.frame(index);
    const mine = teamOf(viewpoint);
    const theirs: TeamKey = mine === 'team_a' ? 'team_b' : 'team_a';
    const final = this.clamp(index) === this.lastIndex && this.replay.score !== null;
    const score: HandScore | null = final ? this.replay.score : null;
    const outcome = (pointTo: TeamKey | null | undefined): CategoryOutcome => {
      if (!score) {
        return 'pending';
      }
      if (pointTo === null || pointTo === undefined) {
        return 'pari';
      }
      return pointTo === mine ? 'noi' : 'loro';
    };
    return {
      noi: score ? score.hand_points[mine] : frame.scope[mine],
      loro: score ? score.hand_points[theirs] : frame.scope[theirs],
      carte: [frame.piles[mine], frame.piles[theirs]],
      scope: [frame.scope[mine], frame.scope[theirs]],
      carteOutcome: outcome(score?.carte.point_to),
      denari: outcome(score?.denari.point_to),
      settebello: outcome(score?.settebello),
      primiera: outcome(score?.primiera.point_to),
      final,
    };
  }
}
