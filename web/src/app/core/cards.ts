/**
 * Card ids of the frozen rules (`scopone-0.1.0`): `<rank><suit>`, rank
 * A,2..7,8 (Fante),9 (Cavallo),10 (Re), suit B/C/D/S.
 */

export type Suit = 'B' | 'C' | 'D' | 'S';

export interface CardInfo {
  id: string;
  rank: string;
  suit: Suit;
  value: number;
  /** Italian name, e.g. "7 di denari", "Re di coppe". */
  name: string;
  /** Short corner label: A, 2..7, F, C, R. */
  corner: string;
  figure: boolean;
}

const CARD_RE = /^(A|[2-9]|10)([BCDS])$/;

export const SUIT_NAMES: Record<Suit, string> = {
  B: 'bastoni',
  C: 'coppe',
  D: 'denari',
  S: 'spade',
};

const RANK_NAMES: Record<string, string> = {
  A: 'Asso',
  '8': 'Fante',
  '9': 'Cavallo',
  '10': 'Re',
};

const CORNERS: Record<string, string> = { A: 'A', '8': 'F', '9': 'C', '10': 'R' };

export function parseCard(id: string): CardInfo {
  const match = CARD_RE.exec(id);
  if (!match) {
    throw new Error(`invalid card id ${JSON.stringify(id)}`);
  }
  const rank = match[1];
  const suit = match[2] as Suit;
  const value = rank === 'A' ? 1 : Number(rank);
  return {
    id,
    rank,
    suit,
    value,
    name: `${RANK_NAMES[rank] ?? rank} di ${SUIT_NAMES[suit]}`,
    corner: CORNERS[rank] ?? rank,
    figure: value >= 8,
  };
}

const SUIT_ORDER: Record<Suit, number> = { D: 0, C: 1, S: 2, B: 3 };

/** Display order: suit (denari, coppe, spade, bastoni) then value. */
export function sortCards(ids: readonly string[]): string[] {
  return [...ids].sort((a, b) => {
    const x = parseCard(a);
    const y = parseCard(b);
    return SUIT_ORDER[x.suit] - SUIT_ORDER[y.suit] || x.value - y.value;
  });
}

/** Team of a seat: seats 1/3 are team_a, 2/4 team_b (P01). */
export function teamOf(position: number): 'team_a' | 'team_b' {
  return position % 2 === 1 ? 'team_a' : 'team_b';
}

/** Seats clockwise from `viewpoint`: [bottom, right, top, left]. */
export function seatsAround(viewpoint: number): [number, number, number, number] {
  const at = (offset: number) => ((viewpoint - 1 + offset) % 4) + 1;
  return [at(0), at(1), at(2), at(3)];
}
