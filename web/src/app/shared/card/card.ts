import { NgTemplateOutlet } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { CardInfo, parseCard } from '../../core/cards';

type Pip = readonly [number, number];

/** Pip layout per value on a 60×90 card (original artwork, no licensed assets). */
const PIPS: Record<number, readonly Pip[]> = {
  1: [[30, 45]],
  2: [
    [30, 26],
    [30, 64],
  ],
  3: [
    [30, 22],
    [30, 45],
    [30, 68],
  ],
  4: [
    [20, 27],
    [40, 27],
    [20, 63],
    [40, 63],
  ],
  5: [
    [20, 25],
    [40, 25],
    [30, 45],
    [20, 65],
    [40, 65],
  ],
  6: [
    [20, 23],
    [40, 23],
    [20, 45],
    [40, 45],
    [20, 67],
    [40, 67],
  ],
  7: [
    [20, 22],
    [40, 22],
    [30, 34],
    [20, 47],
    [40, 47],
    [20, 68],
    [40, 68],
  ],
};

const FIGURE_LABEL: Record<number, string> = { 8: 'Fante', 9: 'Cavallo', 10: 'Re' };

/**
 * A playing card drawn in SVG. Face-down when `card` is null.
 * The artwork is original (suit glyphs drawn here), per PRD §7 (licenze).
 */
@Component({
  selector: 'app-card',
  imports: [NgTemplateOutlet],
  templateUrl: './card.html',
  styleUrl: './card.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: {
    class: 'card',
    '[class.card--back]': '!info()',
    '[class.card--highlight]': 'highlight()',
    '[class.card--small]': 'size() === "small"',
    '[class.card--large]': 'size() === "large"',
    role: 'img',
    '[attr.aria-label]': 'label()',
  },
})
export class CardComponent {
  readonly card = input<string | null>(null);
  readonly highlight = input(false);
  readonly size = input<'small' | 'normal' | 'large'>('normal');

  protected readonly info = computed<CardInfo | null>(() => {
    const id = this.card();
    return id ? parseCard(id) : null;
  });

  protected readonly pips = computed<readonly Pip[]>(() => {
    const info = this.info();
    return info && !info.figure ? PIPS[info.value] : [];
  });

  protected readonly pipScale = computed(() => (this.info()?.value === 1 ? 2.1 : 1));

  protected readonly figureLabel = computed(() => {
    const info = this.info();
    return info?.figure ? FIGURE_LABEL[info.value] : '';
  });

  protected readonly label = computed(() => this.info()?.name ?? 'carta coperta');
}
