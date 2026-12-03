import { Subject } from 'rxjs';

import { RequestScope } from './request-scope';

describe('RequestScope', () => {
  it('delivers answers of the current generation', () => {
    const scope = new RequestScope();
    const source = new Subject<number>();
    const seen: number[] = [];
    scope.run(source, { next: (v) => seen.push(v) });
    source.next(1);
    expect(seen).toEqual([1]);
  });

  it('cancels reads on reset: late answers never arrive', () => {
    const scope = new RequestScope();
    const source = new Subject<number>();
    const seen: number[] = [];
    scope.run(source, { next: (v) => seen.push(v) });
    scope.reset();
    source.next(1);
    expect(seen).toEqual([]);
    expect(source.observed).toBe(false);
  });

  it('keeps mutations running but ignores their stale answers', () => {
    const scope = new RequestScope();
    const source = new Subject<string>();
    const seen: string[] = [];
    const errors: unknown[] = [];
    scope.run(
      source,
      { next: (v) => seen.push(v), error: (e) => errors.push(e) },
      { cancel: false },
    );
    scope.reset();
    expect(source.observed).toBe(true);
    source.next('late');
    source.error(new Error('late'));
    expect(seen).toEqual([]);
    expect(errors).toEqual([]);
  });

  it('dispose cancels everything', () => {
    const scope = new RequestScope();
    const source = new Subject<number>();
    scope.run(source, {});
    scope.dispose();
    expect(source.observed).toBe(false);
  });
});
