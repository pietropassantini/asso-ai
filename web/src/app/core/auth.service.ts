import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, catchError, firstValueFrom, map, of, tap } from 'rxjs';

import { Me, Role } from './api.models';
import { ArenaApi } from './arena-api.service';

/**
 * Session storage key of the bearer credential.
 *
 * ADR-0013: the Arena uses provisioned opaque bearer credentials. The UI keeps
 * the token in `sessionStorage` (one tab, cleared when it closes), never in
 * `localStorage`, cookies or URLs, and never renders it back.
 */
export const TOKEN_KEY = 'asso.arena.token';

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly api = inject(ArenaApi);
  private readonly tokenState = signal<string | null>(readToken());
  private readonly meState = signal<Me | null>(null);

  readonly token = this.tokenState.asReadonly();
  readonly me = this.meState.asReadonly();
  readonly isAuthenticated = computed(() => this.meState() !== null);
  readonly role = computed<Role | null>(() => this.meState()?.role ?? null);
  readonly isAdmin = computed(() => this.role() === 'admin');
  readonly isStaff = computed(() => this.role() === 'admin' || this.role() === 'coach');

  /** Verify a credential with `GET /me`; store it only when it is valid. */
  login(token: string): Observable<Me> {
    const clean = token.trim();
    return this.api.me(clean).pipe(
      tap((me) => {
        writeToken(clean);
        this.tokenState.set(clean);
        this.meState.set(me);
      }),
    );
  }

  /** Restore the session of this tab (app start). Invalid tokens are dropped. */
  restore(): Promise<Me | null> {
    if (!this.tokenState()) {
      return Promise.resolve(null);
    }
    return firstValueFrom(
      this.api.me().pipe(
        tap((me) => this.meState.set(me)),
        map((me): Me | null => me),
        catchError(() => {
          this.logout();
          return of(null);
        }),
      ),
    );
  }

  logout(): void {
    clearToken();
    this.tokenState.set(null);
    this.meState.set(null);
  }

  hasRole(...roles: Role[]): boolean {
    const role = this.role();
    return role !== null && roles.includes(role);
  }
}

function storage(): Storage | null {
  try {
    return typeof sessionStorage === 'undefined' ? null : sessionStorage;
  } catch {
    return null;
  }
}

function readToken(): string | null {
  return storage()?.getItem(TOKEN_KEY) ?? null;
}

function writeToken(token: string): void {
  storage()?.setItem(TOKEN_KEY, token);
}

function clearToken(): void {
  storage()?.removeItem(TOKEN_KEY);
}
