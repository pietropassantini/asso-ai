import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

const LABELS: Record<string, string> = {
  draft: 'Bozza',
  running: 'In corso',
  completed: 'Concluso',
  failed: 'Fallito',
  cancelled: 'Annullato',
  pending_validation: 'In validazione',
  active: 'Attivo',
  rejected: 'Rifiutato',
  suspended: 'Sospeso',
  archived: 'Archiviato',
  pending: 'In coda',
  claimed: 'In esecuzione',
  interrupted: 'Interrotto',
};

/** Status badge with an Italian label (colour is never the only signal). */
@Component({
  selector: 'app-status-chip',
  template: `<span class="chip" [class]="'chip chip--' + status()">{{ label() }}</span>`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class StatusChip {
  readonly status = input.required<string>();
  protected readonly label = computed(() => LABELS[this.status()] ?? this.status());
}
