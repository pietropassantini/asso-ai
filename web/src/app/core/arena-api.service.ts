import { HttpClient, HttpErrorResponse, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, throwError } from 'rxjs';

import {
  AuditEvent,
  Entrant,
  EntrantStatus,
  ErrorEnvelope,
  Health,
  Job,
  Leaderboard,
  Me,
  Page,
  PlaysPage,
  Replay,
  Results,
  Tournament,
  TournamentCreate,
  TournamentStart,
  TournamentStatus,
} from './api.models';

export const API_BASE = '/api/v1';

/** A failed call, normalised from the P06/P11 error envelope. */
export class ArenaApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = 'ArenaApiError';
  }
}

/** Italian, user-facing text for an API error (never the raw stack). */
export function describeError(error: unknown): string {
  if (error instanceof ArenaApiError) {
    switch (error.status) {
      case 0:
        return 'Arena non raggiungibile. Controlla la connessione.';
      case 401:
        return 'Credenziale non valida o scaduta.';
      case 403:
        return 'Non hai i permessi per questa operazione.';
      case 404:
        return 'Risorsa non trovata.';
      case 413:
        return 'Archivio troppo grande.';
      case 429:
        return 'Troppe richieste o quota esaurita: riprova più tardi.';
      case 503:
        return 'Servizio temporaneamente non disponibile.';
      default:
        return error.message || 'Errore inatteso.';
    }
  }
  return 'Errore inatteso.';
}

export function toApiError(response: HttpErrorResponse): ArenaApiError {
  const body = response.error as Partial<ErrorEnvelope> | null;
  const envelope = body && typeof body === 'object' ? body.error : undefined;
  if (envelope && typeof envelope.code === 'string') {
    return new ArenaApiError(response.status, envelope.code, envelope.message ?? '');
  }
  return new ArenaApiError(response.status, response.status === 0 ? 'network' : 'http_error', '');
}

function params(values: Record<string, string | number | null | undefined>): HttpParams {
  let result = new HttpParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== null && value !== undefined && value !== '') {
      result = result.set(key, String(value));
    }
  }
  return result;
}

/** Typed client of the Arena REST API. Authentication is added by the interceptor. */
@Injectable({ providedIn: 'root' })
export class ArenaApi {
  private readonly http = inject(HttpClient);

  private wrap<T>(source: Observable<T>): Observable<T> {
    return source.pipe(catchError((err: HttpErrorResponse) => throwError(() => toApiError(err))));
  }

  health(): Observable<Health> {
    return this.wrap(this.http.get<Health>(`${API_BASE}/health`));
  }

  me(token?: string): Observable<Me> {
    const headers = token ? { Authorization: `Bearer ${token}` } : undefined;
    return this.wrap(this.http.get<Me>(`${API_BASE}/me`, { headers }));
  }

  // --- entrants ---

  listEntrants(
    editionId: string,
    status?: EntrantStatus | null,
    limit = 100,
    offset = 0,
  ): Observable<Page<Entrant>> {
    return this.wrap(
      this.http.get<Page<Entrant>>(`${API_BASE}/entrants`, {
        params: params({ edition_id: editionId, status, limit, offset }),
      }),
    );
  }

  getEntrant(id: string): Observable<Entrant> {
    return this.wrap(this.http.get<Entrant>(`${API_BASE}/entrants/${encodeURIComponent(id)}`));
  }

  uploadEntrant(editionId: string, label: string, file: File): Observable<Entrant> {
    const form = new FormData();
    form.append('edition_id', editionId);
    form.append('label', label);
    form.append('archive', file, file.name);
    return this.wrap(this.http.post<Entrant>(`${API_BASE}/entrants`, form));
  }

  archiveEntrant(id: string): Observable<Entrant> {
    return this.wrap(this.http.delete<Entrant>(`${API_BASE}/entrants/${encodeURIComponent(id)}`));
  }

  // --- tournaments ---

  listTournaments(
    options: { status?: TournamentStatus | null; editionId?: string | null } = {},
    limit = 100,
    offset = 0,
  ): Observable<Page<Tournament>> {
    return this.wrap(
      this.http.get<Page<Tournament>>(`${API_BASE}/tournaments`, {
        params: params({
          status: options.status,
          edition_id: options.editionId,
          limit,
          offset,
        }),
      }),
    );
  }

  getTournament(id: string): Observable<Tournament> {
    return this.wrap(
      this.http.get<Tournament>(`${API_BASE}/tournaments/${encodeURIComponent(id)}`),
    );
  }

  createTournament(body: TournamentCreate): Observable<Tournament> {
    return this.wrap(this.http.post<Tournament>(`${API_BASE}/tournaments`, body));
  }

  enroll(tournamentId: string, entrantId: string): Observable<Tournament> {
    return this.wrap(
      this.http.post<Tournament>(
        `${API_BASE}/tournaments/${encodeURIComponent(tournamentId)}/entrants`,
        { entrant_id: entrantId },
      ),
    );
  }

  start(tournamentId: string): Observable<TournamentStart> {
    return this.wrap(
      this.http.post<TournamentStart>(
        `${API_BASE}/tournaments/${encodeURIComponent(tournamentId)}/start`,
        {},
      ),
    );
  }

  results(tournamentId: string): Observable<Results> {
    return this.wrap(
      this.http.get<Results>(`${API_BASE}/tournaments/${encodeURIComponent(tournamentId)}/results`),
    );
  }

  leaderboard(tournamentId: string): Observable<Leaderboard> {
    return this.wrap(
      this.http.get<Leaderboard>(
        `${API_BASE}/tournaments/${encodeURIComponent(tournamentId)}/leaderboard`,
      ),
    );
  }

  plays(tournamentId: string, limit = 50, offset = 0): Observable<PlaysPage> {
    return this.wrap(
      this.http.get<PlaysPage>(
        `${API_BASE}/tournaments/${encodeURIComponent(tournamentId)}/plays`,
        {
          params: params({ limit, offset }),
        },
      ),
    );
  }

  replay(tournamentId: string, index: number): Observable<Replay> {
    return this.wrap(
      this.http.get<Replay>(
        `${API_BASE}/tournaments/${encodeURIComponent(tournamentId)}/plays/${index}`,
      ),
    );
  }

  // --- admin ---

  jobs(limit = 50, offset = 0, status?: string | null): Observable<Page<Job>> {
    return this.wrap(
      this.http.get<Page<Job>>(`${API_BASE}/jobs`, { params: params({ limit, offset, status }) }),
    );
  }

  audit(limit = 50, offset = 0, editionId?: string | null): Observable<Page<AuditEvent>> {
    return this.wrap(
      this.http.get<Page<AuditEvent>>(`${API_BASE}/audit`, {
        params: params({ limit, offset, edition_id: editionId }),
      }),
    );
  }
}
