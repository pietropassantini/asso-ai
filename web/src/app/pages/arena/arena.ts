import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';

import { Tournament } from '../../core/api.models';
import { ArenaApi, describeError } from '../../core/arena-api.service';
import { AuthService } from '../../core/auth.service';
import { CardComponent } from '../../shared/card/card';
import { StatusChip } from '../../shared/status-chip';

/** Home: recent completed tournaments, quick access to replays and rankings. */
@Component({
  selector: 'app-arena',
  imports: [RouterLink, DatePipe, CardComponent, StatusChip],
  templateUrl: './arena.html',
  styleUrl: './arena.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ArenaPage {
  private readonly api = inject(ArenaApi);
  protected readonly auth = inject(AuthService);
  protected readonly completed = signal<Tournament[]>([]);
  protected readonly running = signal<Tournament[]>([]);
  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);

  constructor() {
    this.api.listTournaments({}, 100).subscribe({
      next: (page) => {
        const byDate = (t: Tournament) => t.completed_at ?? t.started_at ?? t.created_at;
        const sorted = [...page.items].sort((a, b) => byDate(b).localeCompare(byDate(a)));
        this.completed.set(sorted.filter((t) => t.status === 'completed').slice(0, 6));
        this.running.set(sorted.filter((t) => t.status === 'running'));
        this.loading.set(false);
      },
      error: (err: unknown) => {
        this.error.set(describeError(err));
        this.loading.set(false);
      },
    });
  }
}
