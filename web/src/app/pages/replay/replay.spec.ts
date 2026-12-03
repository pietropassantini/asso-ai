import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import fixture from '../../../testing/replay-fixture.json';
import { ReplayPage } from './replay';

const T = 'fixture-tournament';

function setup(index = '0') {
  TestBed.configureTestingModule({
    imports: [ReplayPage],
    providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
  });
  const fixtureRef = TestBed.createComponent(ReplayPage);
  fixtureRef.componentRef.setInput('id', T);
  fixtureRef.componentRef.setInput('index', index);
  fixtureRef.detectChanges();
  return { fixture: fixtureRef, http: TestBed.inject(HttpTestingController) };
}

describe('ReplayPage', () => {
  it('renders the table with only the viewpoint hand face up', async () => {
    const { fixture: f, http } = setup();
    http.expectOne(`/api/v1/tournaments/${T}`).flush({ id: T, name: 'Fixture', mode: 'clone' });
    http
      .expectOne((r) => r.url === `/api/v1/tournaments/${T}/plays`)
      .flush({ items: [], total: 8, limit: 1, offset: 0, tournament_id: T });
    http.expectOne(`/api/v1/tournaments/${T}/plays/0`).flush(fixture);
    await f.whenStable();
    f.detectChanges();
    const el = f.nativeElement as HTMLElement;
    expect(el.querySelectorAll('.my-hand app-card').length).toBe(10);
    const backs = el.querySelectorAll('.hand--small app-card.card--back');
    expect(backs.length).toBe(30);
    expect(el.querySelector('.banner')?.textContent).toContain('Tocca a');
    expectAccessibleControls(el);
    http.verify();
  });

  it('shows no cards when the API refuses the replay (CP12 negative)', async () => {
    const { fixture: f, http } = setup();
    http.expectOne(`/api/v1/tournaments/${T}`).flush({ id: T, name: 'Running', status: 'running' });
    http
      .expectOne((r) => r.url === `/api/v1/tournaments/${T}/plays`)
      .flush(
        { error: { code: 'replay_unavailable', message: 'not completed' } },
        { status: 409, statusText: 'Conflict' },
      );
    http
      .expectOne(`/api/v1/tournaments/${T}/plays/0`)
      .flush(
        { error: { code: 'replay_unavailable', message: 'not completed' } },
        { status: 409, statusText: 'Conflict' },
      );
    await f.whenStable();
    f.detectChanges();
    const el = f.nativeElement as HTMLElement;
    expect(el.querySelector('[role=alert]')?.textContent).toContain('Replay non disponibile');
    expect(el.querySelectorAll('app-card').length).toBe(0);
    http.verify();
  });

  it('rejects a non-numeric play index without calling the API', () => {
    const { fixture: f, http } = setup('abc');
    f.detectChanges();
    expect((f.nativeElement as HTMLElement).textContent).toContain('Smazzata non valida');
    http.expectNone(`/api/v1/tournaments/${T}/plays/NaN`);
    http.verify();
  });
});

describe('ReplayPage navigation (review P12 B1: out-of-order responses)', () => {
  const refused = {
    error: { code: 'replay_unavailable', message: 'not completed' },
  };
  const conflict = { status: 409, statusText: 'Conflict' };

  it('a late replay of a completed tournament never shows under a running one', async () => {
    const { fixture: f, http } = setup();
    const oldTournament = http.expectOne(`/api/v1/tournaments/${T}`);
    const oldPlays = http.expectOne((r) => r.url === `/api/v1/tournaments/${T}/plays`);
    const oldReplay = http.expectOne(`/api/v1/tournaments/${T}/plays/0`);

    f.componentRef.setInput('id', 'running');
    f.detectChanges();
    expect(oldTournament.cancelled).toBe(true);
    expect(oldPlays.cancelled).toBe(true);
    expect(oldReplay.cancelled).toBe(true);

    http
      .expectOne('/api/v1/tournaments/running')
      .flush({ id: 'running', name: 'Live', status: 'running' });
    http.expectOne((r) => r.url === '/api/v1/tournaments/running/plays').flush(refused, conflict);
    http.expectOne('/api/v1/tournaments/running/plays/0').flush(refused, conflict);
    await f.whenStable();
    f.detectChanges();

    const el = f.nativeElement as HTMLElement;
    expect(el.querySelector('[role=alert]')?.textContent).toContain('Replay non disponibile');
    expect(el.querySelectorAll('app-card').length).toBe(0);
    expect(el.textContent).toContain('Live');
    expect(el.textContent).not.toContain('Fixture');
    http.verify();
  });

  it('switching between two valid plays shows only the newest one', async () => {
    const { fixture: f, http } = setup('0');
    http.expectOne(`/api/v1/tournaments/${T}`).flush({ id: T, name: 'Fixture', mode: 'clone' });
    http
      .expectOne((r) => r.url === `/api/v1/tournaments/${T}/plays`)
      .flush({ items: [], total: 8, limit: 1, offset: 0, tournament_id: T });
    const first = http.expectOne(`/api/v1/tournaments/${T}/plays/0`);

    f.componentRef.setInput('index', '1');
    f.detectChanges();
    expect(first.cancelled).toBe(true);
    http.expectOne(`/api/v1/tournaments/${T}`).flush({ id: T, name: 'Fixture', mode: 'clone' });
    http
      .expectOne((r) => r.url === `/api/v1/tournaments/${T}/plays`)
      .flush({ items: [], total: 8, limit: 1, offset: 0, tournament_id: T });
    const second = { ...fixture, play: { ...fixture.play, index: 1, distribution: 7 } };
    http.expectOne(`/api/v1/tournaments/${T}/plays/1`).flush(second);
    await f.whenStable();
    f.detectChanges();

    const el = f.nativeElement as HTMLElement;
    expect(el.querySelector('.crumbs')?.textContent).toContain('Smazzata 2');
    expect(el.textContent).toContain('distribuzione 7');
    http.verify();
  });

  it('cancels in-flight reads when the page is destroyed', () => {
    const { fixture: f, http } = setup();
    const replay = http.expectOne(`/api/v1/tournaments/${T}/plays/0`);
    f.destroy();
    expect(replay.cancelled).toBe(true);
  });
});

/** Basic accessibility (CP12): every control has a name, every field a label, cards a text. */
function expectAccessibleControls(root: HTMLElement): void {
  for (const button of Array.from(root.querySelectorAll('button'))) {
    const name = (button.getAttribute('aria-label') ?? button.textContent ?? '').trim();
    expect(name, button.outerHTML).not.toBe('');
  }
  for (const field of Array.from(root.querySelectorAll('input, select'))) {
    const id = field.getAttribute('id');
    const labelled = (id && root.querySelector(`label[for="${id}"]`)) || field.closest('label');
    expect(labelled, field.outerHTML).toBeTruthy();
  }
  for (const card of Array.from(root.querySelectorAll('app-card'))) {
    expect(card.getAttribute('role')).toBe('img');
    expect(card.getAttribute('aria-label')).toBeTruthy();
  }
}
