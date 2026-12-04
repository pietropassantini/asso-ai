import { Routes } from '@angular/router';

import { authGuard, roleGuard } from './core/guards';

export const routes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: 'arena' },
  {
    path: 'accesso',
    title: 'Accesso · ASSO Arena',
    loadComponent: () => import('./pages/login/login').then((m) => m.LoginPage),
  },
  {
    path: '',
    canActivate: [authGuard],
    children: [
      {
        path: 'arena',
        title: 'Arena · ASSO Arena',
        loadComponent: () => import('./pages/arena/arena').then((m) => m.ArenaPage),
      },
      {
        path: 'tornei',
        title: 'Tornei · ASSO Arena',
        loadComponent: () =>
          import('./pages/tournaments/tournaments').then((m) => m.TournamentsPage),
      },
      {
        path: 'tornei/:id',
        title: 'Torneo · ASSO Arena',
        loadComponent: () =>
          import('./pages/tournament-detail/tournament-detail').then((m) => m.TournamentDetailPage),
      },
      {
        path: 'tornei/:id/replay/:index',
        title: 'Replay · ASSO Arena',
        loadComponent: () => import('./pages/replay/replay').then((m) => m.ReplayPage),
      },
      {
        path: 'le-mie-ai',
        title: 'Le mie AI · ASSO Arena',
        canActivate: [roleGuard('admin', 'coach')],
        loadComponent: () => import('./pages/entrants/entrants').then((m) => m.EntrantsPage),
      },
      {
        path: 'docente',
        title: 'Dashboard docente · ASSO Arena',
        canActivate: [roleGuard('admin', 'coach')],
        loadComponent: () => import('./pages/dashboard/dashboard').then((m) => m.DashboardPage),
      },
    ],
  },
  { path: '**', redirectTo: 'arena' },
];
