import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { Tournament } from '../../core/api.models';
import { AuthService } from '../../core/auth.service';
import { TournamentDetailPage } from './tournament-detail';

const T: Tournament = {
  id: 't1',
  edition_id: 'e1',
  name: 'Evolution Cup',
  description: null,
  status: 'draft',
  mode: 'clone',
  distributions: 50,
  execution_class: 'development',
  sizing_reference: null,
  snapshot_digest: null,
  roster: [],
  created_at: '2026-12-03T06:45:00Z',
  started_at: null,
  completed_at: null,
  failure_reason: null,
};

async function setup(role: 'admin' | 'student', tournament: Tournament) {
  sessionStorage.clear();
  TestBed.configureTestingModule({
    imports: [TournamentDetailPage],
    providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
  });
  const http = TestBed.inject(HttpTestingController);
  TestBed.inject(AuthService).login('asso_test').subscribe();
  http.expectOne('/api/v1/me').flush({ id: 'p', label: role, role, edition_id: 'e1' });
  const fixture = TestBed.createComponent(TournamentDetailPage);
  fixture.componentRef.setInput('id', tournament.id);
  fixture.detectChanges();
  http.expectOne('/api/v1/tournaments/t1').flush(tournament);
  return { fixture, http };
}

const tabs = (el: HTMLElement) =>
  Array.from(el.querySelectorAll('[role=tab]')).map((t) => t.textContent?.trim());

describe('TournamentDetailPage', () => {
  it('admin enrolls and starts a draft; the enrollment tab disappears after start', async () => {
    const { fixture, http } = await setup('admin', T);
    http
      .expectOne((r) => r.url === '/api/v1/entrants')
      .flush({ items: [], total: 0, limit: 200, offset: 0 });
    fixture.detectChanges();
    const el = fixture.nativeElement as HTMLElement;
    expect(tabs(el)).toContain('Iscrizione');
    expect(el.querySelector('#enroll-entrant')).not.toBeNull();

    const start = Array.from(el.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('avvia'),
    )!;
    start.click();
    http.expectOne('/api/v1/tournaments/t1/start').flush({
      tournament: { ...T, status: 'running', roster: [] },
      job_id: 'j1',
      job_status: 'pending',
    });
    fixture.detectChanges();
    expect(tabs(el)).not.toContain('Iscrizione');
    expect(el.querySelector('#enroll-entrant')).toBeNull();
    expect(el.textContent).toContain('job j1');
    http.verify();
  });

  it('a student sees neither enrollment nor start, and no plays before completion', async () => {
    const { fixture, http } = await setup('student', { ...T, status: 'running' });
    fixture.detectChanges();
    const el = fixture.nativeElement as HTMLElement;
    expect(tabs(el)).toEqual(['Classifica', 'Risultati', 'Partite']);
    expect(el.textContent).not.toContain('avvia');
    (el.querySelectorAll('[role=tab]')[2] as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(el.textContent).toContain('solo a torneo concluso');
    http.expectNone((r) => r.url.includes('/plays'));
    http.verify();
  });

  it("drops a previous tournament's published data when the route changes (review P12 B1)", async () => {
    const { fixture, http } = await setup('student', { ...T, status: 'completed' });
    const board = http.expectOne('/api/v1/tournaments/t1/leaderboard');
    const results = http.expectOne('/api/v1/tournaments/t1/results');
    const plays = http.expectOne((r) => r.url === '/api/v1/tournaments/t1/plays');

    fixture.componentRef.setInput('id', 't2');
    fixture.detectChanges();
    expect([board.cancelled, results.cancelled, plays.cancelled]).toEqual([true, true, true]);
    http
      .expectOne('/api/v1/tournaments/t2')
      .flush({ ...T, id: 't2', name: 'Grand', status: 'running' });
    fixture.detectChanges();

    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('h1')?.textContent).toContain('Grand');
    expect(el.querySelectorAll('table').length).toBe(0);
    expect(el.textContent).toContain('pubblicata alla fine');
    http.verify();
  });

  it('a stale plays page never replaces the newest page', async () => {
    const { fixture, http } = await setup('student', { ...T, status: 'completed' });
    http
      .expectOne('/api/v1/tournaments/t1/leaderboard')
      .flush({ tournament_id: 't1', mode: 'clone', certified: false, leaderboard: [] });
    http.expectOne('/api/v1/tournaments/t1/results').flush({
      tournament_id: 't1',
      status: 'completed',
      mode: 'clone',
      certified: false,
      results_digest: 'd',
      results: {},
      verification: {},
    });
    http
      .expectOne((r) => r.url === '/api/v1/tournaments/t1/plays' && r.params.get('offset') === '0')
      .flush({ tournament_id: 't1', items: [], total: 60, limit: 20, offset: 0 });
    const page = fixture.componentInstance as unknown as { loadPlays(o: number): void };
    page.loadPlays(20);
    const stale = http.expectOne((r) => r.params.get('offset') === '20');
    page.loadPlays(40);
    expect(stale.cancelled).toBe(true);
    http
      .expectOne((r) => r.params.get('offset') === '40')
      .flush({ tournament_id: 't1', items: [], total: 60, limit: 20, offset: 40 });
    http.verify();
  });
});
