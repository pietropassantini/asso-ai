import { Observable, Observer, Subscription } from 'rxjs';

/**
 * Binds HTTP reads to the identifiers that started them (review P12 B1).
 *
 * `reset()` cancels every in-flight request and opens a new generation;
 * `run()` delivers a response only if its generation is still current, so a
 * late answer for a previous tournament or play can never reach the view.
 * Call `dispose()` when the owner is destroyed.
 *
 * Mutations pass `cancel: false`: the request is not aborted (the server may
 * already be applying it), only its late answer is ignored.
 */
export class RequestScope {
  private subscriptions = new Subscription();
  private generation = 0;

  reset(): void {
    this.subscriptions.unsubscribe();
    this.subscriptions = new Subscription();
    this.generation++;
  }

  run<T>(
    source: Observable<T>,
    observer: Partial<Observer<T>>,
    options: { cancel?: boolean } = {},
  ): void {
    const generation = this.generation;
    const current = () => generation === this.generation;
    const subscription = source.subscribe({
      next: (value) => current() && observer.next?.(value),
      error: (error: unknown) => current() && observer.error?.(error),
      complete: () => current() && observer.complete?.(),
    });
    if (options.cancel !== false) {
      this.subscriptions.add(subscription);
    }
  }

  dispose(): void {
    this.reset();
  }
}
