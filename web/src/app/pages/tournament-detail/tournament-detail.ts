import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { Entrant, Leaderboard, PlaySummary, Results, Tournament } from '../../core/api.models';
import { ArenaApi, ArenaApiError, describeError } from '../../core/arena-api.service';
import { AuthService } from '../../core/auth.service';
import { StatusChip } from '../../shared/status-chip';

type Tab = 'classifica' | 'risultati' | 'partite' | 'iscrizione';

const PLAYS_PAGE = 20;

@Component({
  selector: 'app-tournament-detail',
  imports: [RouterLink, DatePipe, DecimalPipe, FormsModule, StatusChip],
  templateUrl: './tournament-detail.html',
  styleUrl: './tournament-detail.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class TournamentDetailPage {
  private readonly api = inject(ArenaApi);
  protected readonly auth = inject(AuthService);

  readonly id = input.required<string>();

  protected readonly tournament = signal<Tournament | null>(null);
  protected readonly leaderboard = signal<Leaderboard | null>(null);
  protected readonly results = signal<Results | null>(null);
  protected readonly plays = signal<PlaySummary[]>([]);
  protected readonly playsTotal = signal(0);
  protected readonly playsOffset = signal(0);
  protected readonly playsNote = signal<string | null>(null);
  protected readonly entrants = signal<Entrant[]>([]);
  private readonly selectedTab = signal<Tab>('classifica');
  /** The enrollment tab only exists while the tournament is a draft. */
  protected readonly tab = computed<Tab>(() =>
    this.selectedTab() === 'iscrizione' && !this.canEnroll() ? 'classifica' : this.selectedTab(),
  );
  protected readonly error = signal<string | null>(null);
  protected readonly notice = signal<string | null>(null);
  protected readonly busy = signal(false);
  protected selectedEntrant = '';

  protected readonly completed = computed(() => this.tournament()?.status === 'completed');
  protected readonly canEnroll = computed(
    () => this.auth.isStaff() && this.tournament()?.status === 'draft',
  );
  protected readonly canStart = computed(
    () => this.auth.isAdmin() && this.tournament()?.status === 'draft',
  );
  protected readonly entrantRows = computed(() => {
    const summaries = this.results()?.results.entrants ?? {};
    return Object.entries(summaries).map(([name, s]) => ({ name, ...s }));
  });
  protected readonly verification = computed(() =>
    Object.entries(this.results()?.verification ?? {}).map(([key, value]) => ({
      key,
      value: typeof value === 'object' ? JSON.stringify(value) : String(value),
    })),
  );
  protected readonly lastPlayIndex = computed(() =>
    Math.min(this.playsOffset() + PLAYS_PAGE, this.playsTotal()),
  );

  constructor() {
    effect(() => {
      const id = this.id();
      untracked(() => this.load(id));
    });
  }

  protected select(tab: Tab): void {
    this.selectedTab.set(tab);
    if (tab === 'iscrizione' && this.canEnroll() && !this.entrants().length) {
      this.loadEntrants();
    }
  }

  protected load(id: string): void {
    this.error.set(null);
    this.api.getTournament(id).subscribe({
      next: (t) => {
        this.tournament.set(t);
        if (t.status === 'completed') {
          this.loadPublished(id);
        } else if (this.tab() !== 'iscrizione') {
          this.selectedTab.set(this.canEnroll() ? 'iscrizione' : 'classifica');
          if (this.canEnroll()) {
            this.loadEntrants();
          }
        }
      },
      error: (err: unknown) => this.error.set(describeError(err)),
    });
  }

  private loadPublished(id: string): void {
    this.api.leaderboard(id).subscribe({
      next: (board) => this.leaderboard.set(board),
      error: (err: unknown) => this.error.set(describeError(err)),
    });
    this.api.results(id).subscribe({
      next: (res) => this.results.set(res),
      error: (err: unknown) => this.error.set(describeError(err)),
    });
    this.loadPlays(0);
  }

  protected loadPlays(offset: number): void {
    this.api.plays(this.id(), PLAYS_PAGE, offset).subscribe({
      next: (page) => {
        this.plays.set(page.items);
        this.playsTotal.set(page.total);
        this.playsOffset.set(page.offset);
        this.playsNote.set(null);
      },
      error: (err: unknown) => {
        this.plays.set([]);
        this.playsNote.set(
          err instanceof ArenaApiError && err.code === 'replay_unavailable'
            ? 'Replay non disponibile per questo torneo (holdout ufficiale o log assenti).'
            : describeError(err),
        );
      },
    });
  }

  private loadEntrants(): void {
    const edition = this.tournament()?.edition_id;
    if (!edition) {
      return;
    }
    this.api.listEntrants(edition, 'active', 200).subscribe({
      next: (page) => this.entrants.set(page.items),
      error: (err: unknown) => this.error.set(describeError(err)),
    });
  }

  protected enroll(): void {
    const entrant = this.selectedEntrant;
    if (!entrant) {
      return;
    }
    this.busy.set(true);
    this.notice.set(null);
    this.error.set(null);
    this.api.enroll(this.id(), entrant).subscribe({
      next: (t) => {
        this.tournament.set(t);
        const label = this.entrants().find((e) => e.id === entrant)?.label ?? entrant;
        this.notice.set(`${label} iscritta al torneo.`);
        this.selectedEntrant = '';
        this.busy.set(false);
      },
      error: (err: unknown) => {
        this.error.set(
          err instanceof ArenaApiError && err.status === 404
            ? 'Puoi iscrivere solo modelli caricati da te e ancora attivi in questa edizione.'
            : describeError(err),
        );
        this.busy.set(false);
      },
    });
  }

  protected start(): void {
    this.busy.set(true);
    this.notice.set(null);
    this.error.set(null);
    this.api.start(this.id()).subscribe({
      next: (res) => {
        this.tournament.set(res.tournament);
        this.notice.set(`Torneo avviato: job ${res.job_id} (${res.job_status}).`);
        this.busy.set(false);
      },
      error: (err: unknown) => {
        this.error.set(describeError(err));
        this.busy.set(false);
      },
    });
  }

  protected teamLabel(seats: string[], team: 0 | 1): string {
    return team === 0 ? `${seats[0]} + ${seats[2]}` : `${seats[1]} + ${seats[3]}`;
  }
}
