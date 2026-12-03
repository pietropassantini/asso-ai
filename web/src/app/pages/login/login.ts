import { ChangeDetectionStrategy, Component, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';

import { describeError } from '../../core/arena-api.service';
import { AuthService } from '../../core/auth.service';

/**
 * Access with a provisioned bearer credential (ADR-0013). The credential is
 * verified with `GET /me` before it is kept for this browser tab.
 */
@Component({
  selector: 'app-login',
  imports: [FormsModule],
  templateUrl: './login.html',
  styleUrl: './login.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LoginPage {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);

  /** Query params (component input binding). */
  readonly next = input<string | undefined>();
  readonly scaduta = input<string | undefined>();

  protected token = '';
  protected readonly busy = signal(false);
  protected readonly error = signal<string | null>(null);

  protected submit(): void {
    const token = this.token.trim();
    if (!token) {
      this.error.set('Inserisci la credenziale ricevuta dal docente.');
      return;
    }
    this.busy.set(true);
    this.error.set(null);
    this.auth.login(token).subscribe({
      next: () => {
        this.token = '';
        this.busy.set(false);
        void this.router.navigateByUrl(safeNext(this.next()));
      },
      error: (err: unknown) => {
        this.busy.set(false);
        this.error.set(describeError(err));
      },
    });
  }
}

/** Only same-app relative paths: no open redirect. */
export function safeNext(next: string | undefined): string {
  if (!next || !next.startsWith('/') || next.startsWith('//') || next.startsWith('/\\')) {
    return '/arena';
  }
  return next;
}
