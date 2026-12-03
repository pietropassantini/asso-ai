import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';

import { ArenaApiError, toApiError } from './arena-api.service';
import { authInterceptor, isArenaRequest } from './auth.interceptor';
import { AuthService, TOKEN_KEY } from './auth.service';
import { HttpErrorResponse } from '@angular/common/http';

const ME = { id: 'p1', label: 'Pietra', role: 'student', edition_id: 'e1' };

describe('AuthService + interceptor', () => {
  let http: HttpTestingController;
  let auth: AuthService;

  beforeEach(() => {
    sessionStorage.clear();
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    http = TestBed.inject(HttpTestingController);
    auth = TestBed.inject(AuthService);
  });

  afterEach(() => http.verify());

  it('keeps a token only after GET /me accepts it', () => {
    auth.login('  asso_good ').subscribe();
    const req = http.expectOne('/api/v1/me');
    expect(req.request.headers.get('Authorization')).toBe('Bearer asso_good');
    req.flush(ME);
    expect(sessionStorage.getItem(TOKEN_KEY)).toBe('asso_good');
    expect(auth.role()).toBe('student');
    expect(auth.isStaff()).toBe(false);
  });

  it('does not keep a rejected token (negative)', () => {
    let error: unknown;
    auth.login('asso_bad').subscribe({ error: (e: unknown) => (error = e) });
    http
      .expectOne('/api/v1/me')
      .flush(
        { error: { code: 'authentication_required', message: 'no' } },
        { status: 401, statusText: 'x' },
      );
    expect(error).toBeInstanceOf(ArenaApiError);
    expect((error as ArenaApiError).code).toBe('authentication_required');
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
    expect(auth.isAuthenticated()).toBe(false);
  });

  it('adds the bearer only to Arena API calls, never to other origins', () => {
    auth.login('asso_tok').subscribe();
    http.expectOne('/api/v1/me').flush(ME);
    const client = TestBed.inject(HttpClient);
    client.get('/api/v1/tournaments').subscribe();
    client.get('https://example.org/api/v1/tournaments').subscribe();
    client.get('/assets/x.json').subscribe();
    expect(http.expectOne('/api/v1/tournaments').request.headers.get('Authorization')).toBe(
      'Bearer asso_tok',
    );
    expect(
      http.expectOne('https://example.org/api/v1/tournaments').request.headers.has('Authorization'),
    ).toBe(false);
    expect(http.expectOne('/assets/x.json').request.headers.has('Authorization')).toBe(false);
    expect(isArenaRequest('/api/v1x')).toBe(false);
  });

  it('ends the session on a 401 from the API', () => {
    const router = TestBed.inject(Router);
    const navigate = vi.spyOn(router, 'navigate').mockResolvedValue(true);
    auth.login('asso_tok').subscribe();
    http.expectOne('/api/v1/me').flush(ME);
    TestBed.inject(HttpClient)
      .get('/api/v1/tournaments')
      .subscribe({ error: () => undefined });
    http.expectOne('/api/v1/tournaments').flush({}, { status: 401, statusText: 'x' });
    expect(auth.isAuthenticated()).toBe(false);
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
    expect(navigate).toHaveBeenCalledWith(['/accesso'], { queryParams: { scaduta: 1 } });
  });

  it('logout clears storage and state', () => {
    auth.login('asso_tok').subscribe();
    http.expectOne('/api/v1/me').flush(ME);
    auth.logout();
    expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull();
    expect(auth.me()).toBeNull();
  });

  it('maps non-envelope errors to stable codes', () => {
    const network = toApiError(new HttpErrorResponse({ status: 0 }));
    expect(network.code).toBe('network');
    const html = toApiError(new HttpErrorResponse({ status: 502, error: '<html>' }));
    expect(html.code).toBe('http_error');
  });
});
