import { Injectable, computed, inject, signal } from '@angular/core';

import { AuthService } from './auth.service';

const EDITION_KEY = 'asso.arena.edition';

/**
 * The edition the staff pages work on. Coaches and students are bound to
 * their own edition (from `GET /me`); a global admin picks one.
 */
@Injectable({ providedIn: 'root' })
export class EditionService {
  private readonly auth = inject(AuthService);
  private readonly picked = signal<string>(readPicked());

  readonly current = computed(() => this.auth.me()?.edition_id ?? this.picked());

  set(edition: string): void {
    const clean = edition.trim();
    this.picked.set(clean);
    try {
      sessionStorage.setItem(EDITION_KEY, clean);
    } catch {
      /* storage unavailable: keep it in memory */
    }
  }
}

function readPicked(): string {
  try {
    return sessionStorage.getItem(EDITION_KEY) ?? '';
  } catch {
    return '';
  }
}
