import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter } from 'rxjs';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';

import { AuthService } from './core/auth.service';

const ROLE_LABEL = { admin: 'Amministratore', coach: 'Docente', student: 'Discente' } as const;

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  templateUrl: './app.html',
  styleUrl: './app.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class App {
  protected readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  protected readonly menuOpen = signal(false);
  protected readonly userOpen = signal(false);
  protected readonly roleLabel = ROLE_LABEL;

  constructor() {
    this.router.events
      .pipe(
        filter((event) => event instanceof NavigationEnd),
        takeUntilDestroyed(),
      )
      .subscribe(() => {
        this.menuOpen.set(false);
        this.userOpen.set(false);
      });
  }

  protected initial(label: string): string {
    return label.trim().charAt(0).toUpperCase() || '?';
  }

  protected logout(): void {
    this.auth.logout();
    void this.router.navigate(['/accesso']);
  }
}
