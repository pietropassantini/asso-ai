import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { Replay, Tournament } from '../../core/api.models';
import { ArenaApi, ArenaApiError, describeError } from '../../core/arena-api.service';
import { parseCard, teamOf } from '../../core/cards';
import { CategoryOutcome, ReplayView } from '../../core/replay-view';
import { RequestScope } from '../../core/request-scope';
import { CardComponent } from '../../shared/card/card';

const SPEEDS = [
  { label: 'Lenta', ms: 2200 },
  { label: 'Normale', ms: 1300 },
  { label: 'Veloce', ms: 600 },
] as const;

/**
 * Table view of a completed play (concept "Tavolo"). The API only serves
 * replays of completed tournaments; by default only the viewpoint seat's hand
 * is face up, as that seat saw the game.
 */
@Component({
  selector: 'app-replay',
  imports: [RouterLink, CardComponent],
  templateUrl: './replay.html',
  styleUrl: './replay.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { '(document:keydown)': 'onKey($event)' },
})
export class ReplayPage {
  private readonly api = inject(ArenaApi);
  private readonly router = inject(Router);

  readonly id = input.required<string>();
  readonly index = input.required<string>();

  protected readonly view = signal<ReplayView | null>(null);
  protected readonly tournament = signal<Tournament | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly step = signal(0);
  protected readonly viewpoint = signal(1);
  protected readonly revealAll = signal(false);
  protected readonly playing = signal(false);
  protected readonly speed = signal(1);
  protected readonly speeds = SPEEDS;

  protected readonly totalPlays = signal<number | null>(null);
  protected readonly playIndex = computed(() => Number.parseInt(this.index(), 10));
  protected readonly frame = computed(() => this.view()?.frame(this.step()) ?? null);
  protected readonly seats = computed(
    () => this.view()?.seats(this.step(), this.viewpoint(), this.revealAll()) ?? [],
  );
  protected readonly board = computed(
    () => this.view()?.scoreboard(this.step(), this.viewpoint()) ?? null,
  );
  protected readonly log = computed(() => (this.view()?.log(this.step()) ?? []).slice().reverse());
  protected readonly lastIndex = computed(() => this.view()?.lastIndex ?? 0);
  protected readonly team = computed(() => {
    const v = this.view();
    if (!v) {
      return [];
    }
    const me = this.viewpoint();
    const partner = ((me + 1) % 4) + 1;
    return [me, partner].map((p) => ({ position: p, player: v.player(p) }));
  });
  protected readonly status = computed(() => {
    const v = this.view();
    const f = this.frame();
    if (!v || !f) {
      return '';
    }
    if (this.step() === v.lastIndex) {
      return v.replay.play.forfeit ? 'Smazzata interrotta: forfait tecnico' : 'Smazzata conclusa';
    }
    const who = f.turn ? v.player(f.turn) : '';
    if (f.turn === this.viewpoint()) {
      return `Tocca a ${who} (il tuo punto di vista)`;
    }
    return `Tocca a ${who}`;
  });
  protected readonly lastMove = computed(() => {
    const f = this.frame();
    if (!f || f.card === null || f.position === null) {
      return null;
    }
    return {
      card: f.card,
      capture: f.capture,
      scopa: f.scopa,
      player: this.view()?.player(f.position) ?? '',
    };
  });

  constructor() {
    effect(() => {
      const id = this.id();
      const index = this.playIndex();
      untracked(() => this.load(id, index));
    });
    effect((onCleanup) => {
      if (!this.playing()) {
        return;
      }
      const timer = setInterval(() => {
        if (this.step() >= this.lastIndex()) {
          this.playing.set(false);
        } else {
          this.step.update((s) => s + 1);
        }
      }, SPEEDS[this.speed()].ms);
      onCleanup(() => clearInterval(timer));
    });
    inject(DestroyRef).onDestroy(() => {
      this.playing.set(false);
      this.requests.dispose();
    });
  }

  /** Reads of the current (tournament, play) only: older ones are cancelled. */
  private readonly requests = new RequestScope();

  private load(id: string, index: number): void {
    this.requests.reset();
    this.error.set(null);
    this.view.set(null);
    this.tournament.set(null);
    this.totalPlays.set(null);
    this.step.set(0);
    this.playing.set(false);
    if (!Number.isInteger(index) || index < 0) {
      this.error.set('Smazzata non valida.');
      return;
    }
    this.requests.run(this.api.getTournament(id), {
      next: (t) => this.tournament.set(t),
      error: () => undefined,
    });
    this.requests.run(this.api.plays(id, 1, 0), {
      next: (page) => this.totalPlays.set(page.total),
      error: () => this.totalPlays.set(null),
    });
    this.requests.run(this.api.replay(id, index), {
      next: (replay: Replay) => {
        this.view.set(new ReplayView(replay));
      },
      error: (err: unknown) => {
        this.error.set(
          err instanceof ArenaApiError && err.code === 'replay_unavailable'
            ? 'Replay non disponibile: il torneo non è concluso oppure è un holdout ufficiale. Le mani non vengono mai mostrate durante una gara.'
            : describeError(err),
        );
      },
    });
  }

  protected goto(step: number): void {
    const v = this.view();
    if (v) {
      this.step.set(v.clamp(step));
    }
  }

  protected toggle(): void {
    if (!this.playing() && this.step() >= this.lastIndex()) {
      this.step.set(0);
    }
    this.playing.update((p) => !p);
  }

  protected setViewpoint(value: string): void {
    const seat = Number.parseInt(value, 10);
    if (seat >= 1 && seat <= 4) {
      this.viewpoint.set(seat);
    }
  }

  protected openPlay(delta: number): void {
    const next = this.playIndex() + delta;
    const total = this.totalPlays();
    if (next >= 0 && (total === null || next < total)) {
      void this.router.navigate(['/tornei', this.id(), 'replay', next]);
    }
  }

  protected onKey(event: KeyboardEvent): void {
    const target = event.target as HTMLElement | null;
    if (target && ['INPUT', 'SELECT', 'TEXTAREA'].includes(target.tagName)) {
      return;
    }
    switch (event.key) {
      case 'ArrowRight':
        this.playing.set(false);
        this.goto(this.step() + 1);
        break;
      case 'ArrowLeft':
        this.playing.set(false);
        this.goto(this.step() - 1);
        break;
      case 'Home':
        this.goto(0);
        break;
      case 'End':
        this.goto(this.lastIndex());
        break;
      case ' ':
        if (target?.tagName === 'BUTTON') {
          return;
        }
        this.toggle();
        break;
      default:
        return;
    }
    event.preventDefault();
  }

  protected cardName(id: string): string {
    return parseCard(id).name;
  }

  protected isMine(position: number): boolean {
    return teamOf(position) === teamOf(this.viewpoint());
  }

  protected outcome(value: CategoryOutcome): string {
    return { noi: 'NOI', loro: 'LORO', pari: 'Pari', pending: '—' }[value];
  }

  protected range(count: number): number[] {
    return Array.from({ length: count }, (_, i) => i);
  }

  protected initial(name: string): string {
    return name.trim().charAt(0).toUpperCase() || '?';
  }
}
