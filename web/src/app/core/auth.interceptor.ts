import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { Router } from '@angular/router';
import { catchError, throwError } from 'rxjs';

import { API_BASE } from './arena-api.service';
import { AuthService } from './auth.service';

/** True only for relative calls to the Arena API: the token never leaves the origin. */
export function isArenaRequest(url: string): boolean {
  return url.startsWith(`${API_BASE}/`);
}

/**
 * Adds `Authorization: Bearer <token>` to Arena API calls that do not carry
 * one already, and ends the session on a 401.
 */
export const authInterceptor: HttpInterceptorFn = (request, next) => {
  if (!isArenaRequest(request.url)) {
    return next(request);
  }
  const auth = inject(AuthService);
  const router = inject(Router);
  const token = auth.token();
  const explicit = request.headers.has('Authorization');
  const outgoing =
    token && !explicit
      ? request.clone({ setHeaders: { Authorization: `Bearer ${token}` } })
      : request;
  return next(outgoing).pipe(
    catchError((error: unknown) => {
      if (error instanceof HttpErrorResponse && error.status === 401 && !explicit) {
        auth.logout();
        void router.navigate(['/accesso'], { queryParams: { scaduta: 1 } });
      }
      return throwError(() => error);
    }),
  );
};
