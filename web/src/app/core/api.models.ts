/**
 * Wire types of the Arena API (`src/asso/arena/schemas.py`, P11 + P12).
 * Keep these in step with the Pydantic schemas: the UI never invents fields.
 */

export type Role = 'admin' | 'coach' | 'student';

export interface Me {
  id: string;
  label: string;
  role: Role;
  edition_id: string | null;
}

export type EntrantStatus = 'pending_validation' | 'active' | 'rejected' | 'suspended' | 'archived';

export interface Entrant {
  id: string;
  edition_id: string;
  label: string;
  status: EntrantStatus;
  package_sha256: string;
  package_size_bytes: number;
  manifest_name: string | null;
  input_dim: number | null;
  output_rank: number | null;
  opset: number | null;
  rejection_reason: string | null;
  created_at: string;
  updated_at: string;
  validated_at: string | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export type TournamentStatus = 'draft' | 'running' | 'completed' | 'failed' | 'cancelled';
export type TournamentMode = 'clone' | 'mixed';
export type ExecutionClass = 'development' | 'official';

export interface RosterEntry {
  entrant_id: string;
  label: string;
  package_sha256: string;
}

export interface Tournament {
  id: string;
  edition_id: string;
  name: string;
  description: string | null;
  status: TournamentStatus;
  mode: TournamentMode;
  distributions: number;
  execution_class: ExecutionClass;
  sizing_reference: string | null;
  snapshot_digest: string | null;
  roster: RosterEntry[];
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  failure_reason: string | null;
}

export interface TournamentCreate {
  name: string;
  description?: string | null;
  mode: TournamentMode;
  distributions: number;
  execution_class: ExecutionClass;
  edition_id: string;
  sizing_reference?: string | null;
}

export interface TournamentStart {
  tournament: Tournament;
  job_id: string;
  job_status: string;
}

export interface LeaderboardEntry {
  rank: number;
  entrant: string;
  entrant_id: string | null;
  rating: number;
  rating_ci: number[];
  mean_diff_per_hand: number | null;
}

export interface Leaderboard {
  tournament_id: string;
  mode: TournamentMode;
  certified: boolean;
  leaderboard: LeaderboardEntry[];
}

export interface EntrantSummary {
  hands: number;
  wins: number;
  draws: number;
  losses: number;
  mean_team_points: number | null;
  forfeits_caused: number;
}

export interface PairResult {
  first: string;
  second: string;
  hands: number;
  wins: number;
  draws: number;
  losses: number;
  mean_diff_per_hand: number;
  block_summary?: { ci?: number[] | null };
  p_value?: number | null;
  p_holm?: number | null;
  verdict?: string;
}

/** P10 `results` block: only the fields the UI reads are typed. */
export interface BenchResults {
  mode?: TournamentMode;
  blocks?: number;
  pairs?: PairResult[];
  entrants?: Record<string, EntrantSummary>;
  [key: string]: unknown;
}

export interface Results {
  tournament_id: string;
  status: TournamentStatus;
  mode: TournamentMode;
  certified: boolean;
  results_digest: string;
  results: BenchResults;
  verification: Record<string, unknown>;
}

export interface Forfeit {
  seat: number;
  entrant: string;
  team: number;
  move_number: number;
  reason: string;
}

export interface PlaySummary {
  index: number;
  distribution: number;
  rotation: number;
  swap: number;
  seats: string[];
  points: number[] | null;
  forfeit: Forfeit | null;
}

export interface PlaysPage extends Page<PlaySummary> {
  tournament_id: string;
}

export type TeamKey = 'team_a' | 'team_b';

export interface ReplayFrame {
  move: number;
  position: number | null;
  card: string | null;
  capture: string[];
  scopa: boolean;
  table: string[];
  hands: Record<string, string[]>;
  piles: Record<TeamKey, number>;
  scope: Record<TeamKey, number>;
  turn: number | null;
}

export interface CategoryScore {
  team_a: number;
  team_b: number;
  point_to: TeamKey | null;
}

export interface HandScore {
  carte: CategoryScore;
  denari: CategoryScore;
  settebello: TeamKey;
  primiera: CategoryScore;
  scope_points: Record<TeamKey, number>;
  hand_points: Record<TeamKey, number>;
  [key: string]: unknown;
}

export interface Replay {
  replay_version: string;
  tournament_id: string;
  play: PlaySummary;
  dealer: number;
  frames: ReplayFrame[];
  score: HandScore | null;
}

export interface Job {
  id: string;
  job_type: 'validation' | 'tournament';
  entity_id: string;
  snapshot_digest: string;
  status: string;
  tournament_id: string | null;
  worker_id: string | null;
  attempts: number;
  last_error: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface AuditEvent {
  id: string;
  at: string;
  actor: string;
  action: string;
  resource_type: string;
  resource_id: string;
  edition_id: string | null;
  outcome: string;
  correlation_id: string | null;
  detail: Record<string, unknown> | null;
}

export interface Health {
  status: string;
  version: string;
}

/** P06/P11 error envelope. */
export interface ErrorEnvelope {
  error: { code: string; message: string };
}
