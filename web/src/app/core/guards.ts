import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';

import { Role } from './api.models';
import { AuthService } from './auth.service';

/** Authenticated users only; others go to the login page. */
export const authGuard: CanActivateFn = (_route, state) => {
  const auth = inject(AuthService);
  if (auth.isAuthenticated()) {
    return true;
  }
  return inject(Router).createUrlTree(['/accesso'], { queryParams: { next: state.url } });
};

/** Role gate (UI only: the API enforces the same rule server side). */
export function roleGuard(...roles: Role[]): CanActivateFn {
  return () => {
    const auth = inject(AuthService);
    if (auth.hasRole(...roles)) {
      return true;
    }
    return inject(Router).createUrlTree(auth.isAuthenticated() ? ['/tornei'] : ['/accesso']);
  };
}
