import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { Tournament, TournamentStatus } from '../../core/api.models';
import { ArenaApi, describeError } from '../../core/arena-api.service';
import { StatusChip } from '../../shared/status-chip';

@Component({
  selector: 'app-tournaments',
  imports: [RouterLink, DatePipe, FormsModule, StatusChip],
  templateUrl: './tournaments.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class TournamentsPage {
  private readonly api = inject(ArenaApi);
  protected readonly items = signal<Tournament[]>([]);
  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);
  protected readonly status = signal<TournamentStatus | ''>('');
  protected readonly query = signal('');

  protected readonly filtered = computed(() => {
    const q = this.query().trim().toLowerCase();
    return this.items().filter((t) => !q || t.name.toLowerCase().includes(q));
  });

  constructor() {
    this.load();
  }

  protected setStatus(value: TournamentStatus | ''): void {
    this.status.set(value);
    this.load();
  }

  protected load(): void {
    this.loading.set(true);
    this.error.set(null);
    this.api.listTournaments({ status: this.status() || null }, 200).subscribe({
      next: (page) => {
        this.items.set(page.items);
        this.loading.set(false);
      },
      error: (err: unknown) => {
        this.error.set(describeError(err));
        this.loading.set(false);
      },
    });
  }
}
