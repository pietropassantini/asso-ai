import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';

import {
  AuditEvent,
  Entrant,
  ExecutionClass,
  Job,
  Tournament,
  TournamentCreate,
  TournamentMode,
} from '../../core/api.models';
import { ArenaApi, describeError } from '../../core/arena-api.service';
import { AuthService } from '../../core/auth.service';
import { EditionService } from '../../core/edition.service';
import { StatusChip } from '../../shared/status-chip';

export interface TournamentDraft {
  name: string;
  description: string;
  mode: TournamentMode;
  distributions: number;
  execution_class: ExecutionClass;
  sizing_reference: string;
}

/** Validate the create form before calling the API (which validates again). */
export function buildTournament(
  draft: TournamentDraft,
  editionId: string,
): TournamentCreate | string {
  const name = draft.name.trim();
  if (!editionId.trim()) {
    return 'Indica l’edizione.';
  }
  if (!name || name.length > 128) {
    return 'Il nome è obbligatorio (max 128 caratteri).';
  }
  if (!Number.isInteger(draft.distributions) || draft.distributions < 1) {
    return 'Le distribuzioni devono essere un intero ≥ 1.';
  }
  const sizing = draft.sizing_reference.trim();
  if (draft.execution_class === 'official' && !/^[0-9a-f]{64}$/.test(sizing)) {
    return 'Un torneo ufficiale richiede il digest (64 hex) del pilot di dimensionamento.';
  }
  return {
    name,
    description: draft.description.trim() || null,
    mode: draft.mode,
    distributions: draft.distributions,
    execution_class: draft.execution_class,
    edition_id: editionId.trim(),
    sizing_reference: draft.execution_class === 'official' ? sizing : null,
  };
}

@Component({
  selector: 'app-dashboard',
  imports: [FormsModule, RouterLink, DatePipe, StatusChip],
  templateUrl: './dashboard.html',
  styleUrl: './dashboard.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class DashboardPage {
  private readonly api = inject(ArenaApi);
  private readonly router = inject(Router);
  protected readonly auth = inject(AuthService);
  protected readonly edition = inject(EditionService);

  protected readonly tournaments = signal<Tournament[]>([]);
  protected readonly entrants = signal<Entrant[]>([]);
  protected readonly jobs = signal<Job[]>([]);
  protected readonly audit = signal<AuditEvent[]>([]);
  protected readonly error = signal<string | null>(null);
  protected readonly formError = signal<string | null>(null);
  protected readonly creating = signal(false);

  protected draft: TournamentDraft = {
    name: '',
    description: '',
    mode: 'clone',
    distributions: 100,
    execution_class: 'development',
    sizing_reference: '',
  };

  protected readonly kpis = computed(() => {
    const t = this.tournaments();
    const e = this.entrants();
    return [
      { label: 'Tornei in corso', value: t.filter((x) => x.status === 'running').length },
      { label: 'Tornei conclusi', value: t.filter((x) => x.status === 'completed').length },
      { label: 'Modelli attivi', value: e.filter((x) => x.status === 'active').length },
      { label: 'In validazione', value: e.filter((x) => x.status === 'pending_validation').length },
      { label: 'Rifiutati', value: e.filter((x) => x.status === 'rejected').length },
    ];
  });

  protected readonly failedJobs = computed(() =>
    this.jobs().filter((j) => j.status === 'failed' || j.status === 'interrupted'),
  );

  constructor() {
    this.refresh();
  }

  protected setEdition(value: string): void {
    this.edition.set(value);
    this.refresh();
  }

  protected refresh(): void {
    this.error.set(null);
    const edition = this.edition.current() || null;
    const fail = (err: unknown) => this.error.set(describeError(err));
    this.api.listTournaments({ editionId: edition }, 200).subscribe({
      next: (page) => {
        this.tournaments.set(page.items);
        // A global admin starts without an edition: adopt the first one seen.
        if (!edition && page.items.length) {
          this.setEdition(page.items[0].edition_id);
        }
      },
      error: fail,
    });
    if (edition) {
      this.api.listEntrants(edition, null, 200).subscribe({
        next: (page) => this.entrants.set(page.items),
        error: fail,
      });
    } else {
      this.entrants.set([]);
    }
    if (this.auth.isAdmin()) {
      this.api.jobs(20).subscribe({ next: (page) => this.jobs.set(page.items), error: fail });
      this.api.audit(20, 0, edition).subscribe({
        next: (page) => this.audit.set(page.items),
        error: fail,
      });
    }
  }

  protected create(): void {
    const body = buildTournament(this.draft, this.edition.current());
    if (typeof body === 'string') {
      this.formError.set(body);
      return;
    }
    this.formError.set(null);
    this.creating.set(true);
    this.api.createTournament(body).subscribe({
      next: (t) => {
        this.creating.set(false);
        void this.router.navigate(['/tornei', t.id]);
      },
      error: (err: unknown) => {
        this.creating.set(false);
        this.formError.set(describeError(err));
      },
    });
  }
}
