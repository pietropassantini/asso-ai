import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { Entrant, EntrantStatus } from '../../core/api.models';
import { ArenaApi, describeError } from '../../core/arena-api.service';
import { AuthService } from '../../core/auth.service';
import { EditionService } from '../../core/edition.service';
import { StatusChip } from '../../shared/status-chip';

/** Mirrors `RuntimeLimits.max_archive_bytes` (21 MiB); the API remains the authority. */
export const MAX_ARCHIVE_BYTES = 21 * 1024 * 1024;

/** Mirrors `asso.arena.entrant_service._LABEL_RE` (no commas: P10 roster names). */
export const LABEL_RE = /^[A-Za-z0-9][A-Za-z0-9._ -]{0,127}$/;

export function checkArchive(file: File | null, label: string): string | null {
  if (!file) {
    return 'Scegli un archivio .asso.';
  }
  if (!file.name.toLowerCase().endsWith('.asso')) {
    return "L'archivio deve avere estensione .asso.";
  }
  if (file.size === 0) {
    return "L'archivio è vuoto.";
  }
  if (file.size > MAX_ARCHIVE_BYTES) {
    return 'Archivio troppo grande (massimo 21 MiB).';
  }
  if (!label.trim()) {
    return 'Dai un nome al modello.';
  }
  if (!LABEL_RE.test(label.trim())) {
    return 'Nome non valido: lettere, cifre, spazi, punti e trattini (max 128), inizia con lettera o cifra.';
  }
  return null;
}

@Component({
  selector: 'app-entrants',
  imports: [FormsModule, DatePipe, DecimalPipe, StatusChip],
  templateUrl: './entrants.html',
  styleUrl: './entrants.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class EntrantsPage {
  private readonly api = inject(ArenaApi);
  protected readonly auth = inject(AuthService);
  protected readonly edition = inject(EditionService);

  protected readonly items = signal<Entrant[]>([]);
  protected readonly loading = signal(false);
  protected readonly error = signal<string | null>(null);
  protected readonly notice = signal<string | null>(null);
  protected readonly uploading = signal(false);
  protected readonly status = signal<EntrantStatus | ''>('');
  protected readonly dragOver = signal(false);
  protected readonly file = signal<File | null>(null);
  protected label = '';

  protected readonly pending = computed(
    () => this.items().filter((e) => e.status === 'pending_validation').length,
  );

  constructor() {
    this.load();
  }

  protected load(): void {
    const edition = this.edition.current();
    if (!edition) {
      this.items.set([]);
      return;
    }
    this.loading.set(true);
    this.error.set(null);
    this.api.listEntrants(edition, this.status() || null, 200).subscribe({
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

  protected setEdition(value: string): void {
    this.edition.set(value);
    this.load();
  }

  protected setStatus(value: EntrantStatus | ''): void {
    this.status.set(value);
    this.load();
  }

  protected pick(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.choose(input.files?.[0] ?? null);
  }

  protected drop(event: DragEvent): void {
    event.preventDefault();
    this.dragOver.set(false);
    this.choose(event.dataTransfer?.files?.[0] ?? null);
  }

  private choose(file: File | null): void {
    this.file.set(file);
    if (file && !this.label) {
      this.label = file.name
        .replace(/\.asso$/i, '')
        .replace(/[^A-Za-z0-9._ -]/g, '-')
        .slice(0, 128);
    }
  }

  protected upload(): void {
    const edition = this.edition.current();
    const file = this.file();
    const problem = edition ? checkArchive(file, this.label) : 'Indica l’edizione.';
    this.notice.set(null);
    if (problem || !file || !edition) {
      this.error.set(problem);
      return;
    }
    this.error.set(null);
    this.uploading.set(true);
    this.api.uploadEntrant(edition, this.label.trim(), file).subscribe({
      next: (entrant) => {
        this.uploading.set(false);
        this.notice.set(
          `«${entrant.label}» caricato: validazione stretta in coda. Lo stato si aggiorna qui sotto.`,
        );
        this.file.set(null);
        this.label = '';
        this.load();
      },
      error: (err: unknown) => {
        this.uploading.set(false);
        this.error.set(describeError(err));
      },
    });
  }

  protected archive(entrant: Entrant): void {
    if (!confirm(`Archiviare «${entrant.label}»? Non potrà più essere iscritto a nuovi tornei.`)) {
      return;
    }
    this.api.archiveEntrant(entrant.id).subscribe({
      next: () => this.load(),
      error: (err: unknown) => this.error.set(describeError(err)),
    });
  }
}
