import { within } from "@testing-library/react";
import { mockApi, status, user, type Mocked } from "@/test/utils";

export const auth = {
  "GET /api/auth/status": status({ authenticated: true, user }),
};

export const h2g = (
  game_id: number,
  name: string,
  over: Record<string, unknown> = {},
) => ({
  game_id,
  name,
  plays_together: 0,
  my_wins: 0,
  their_wins: 0,
  draws: 0,
  neither: 0,
  undecided: 0,
  my_win_rate: null,
  their_win_rate: null,
  cooperative_won: 0,
  cooperative_lost: 0,
  ...over,
});

export const h2h = (
  player_id: number,
  name: string,
  over: Record<string, unknown> = {},
) => ({
  player_id,
  name,
  archived: false,
  plays_together: 0,
  competitive_plays: 0,
  decided_plays: 0,
  my_wins: 0,
  their_wins: 0,
  draws: 0,
  neither: 0,
  undecided: 0,
  my_win_rate: null,
  their_win_rate: null,
  cooperative_plays: 0,
  cooperative_won: 0,
  cooperative_lost: 0,
  current_streak: 0,
  best_streak_me: 0,
  best_streak_them: 0,
  last_played_at: null,
  games: [],
  ...over,
});

// Ann: 10 plays together, 8 competitive (4 mine, 1 hers, 2 draws, 1 neither), 2 co-op (1 won, 1 lost).
export const ANN = h2h(2, "Ann", {
  plays_together: 10,
  competitive_plays: 8,
  decided_plays: 8,
  my_wins: 4,
  their_wins: 1,
  draws: 2,
  neither: 1,
  my_win_rate: 0.5,
  their_win_rate: 0.125,
  cooperative_plays: 2,
  cooperative_won: 1,
  cooperative_lost: 1,
  current_streak: 2,
  best_streak_me: 2,
  best_streak_them: 1,
  last_played_at: "2026-04-04T10:00:00Z",
  games: [
    h2g(10, "Azul", {
      plays_together: 8,
      my_wins: 4,
      their_wins: 1,
      draws: 2,
      neither: 1,
      my_win_rate: 0.5,
      their_win_rate: 0.125,
    }),
    h2g(12, "Pandemic", {
      plays_together: 2,
      cooperative_won: 1,
      cooperative_lost: 1,
    }),
  ],
});
// Bob: 5 together, 3 decided (1 mine, 1 his, 1 draw), 1 undecided, 1 co-op won.
export const BOB = h2h(3, "Bob", {
  plays_together: 5,
  competitive_plays: 4,
  decided_plays: 3,
  my_wins: 1,
  their_wins: 1,
  draws: 1,
  undecided: 1,
  my_win_rate: 0.3333,
  their_win_rate: 0.3333,
  cooperative_plays: 1,
  cooperative_won: 1,
  current_streak: -1,
  best_streak_me: 1,
  best_streak_them: 1,
  last_played_at: "2026-04-02T10:00:00Z",
  games: [
    h2g(10, "Azul", { plays_together: 3, my_wins: 1, their_wins: 1, draws: 1 }),
  ],
});
// Cy: lost every decided play to me except none: their rate 0, mine 1.
export const CY = h2h(4, "Cy", {
  plays_together: 2,
  competitive_plays: 2,
  decided_plays: 2,
  my_wins: 2,
  my_win_rate: 1,
  their_win_rate: 0,
  current_streak: 3,
  best_streak_me: 3,
  last_played_at: "2026-05-01T10:00:00Z",
  games: [
    h2g(11, "Brass", {
      plays_together: 2,
      my_wins: 2,
      my_win_rate: 1,
      their_win_rate: 0,
    }),
  ],
});
// Dee only played co-op with me: no win rates.
export const DEE = h2h(5, "Dee", {
  plays_together: 1,
  cooperative_plays: 1,
  cooperative_lost: 1,
  last_played_at: "2026-01-01T10:00:00Z",
  games: [h2g(12, "Pandemic", { plays_together: 1, cooperative_lost: 1 })],
});

export const gameStat = (
  game_id: number,
  name: string,
  over: Record<string, unknown> = {},
) => ({
  game_id,
  name,
  archived: false,
  plays: 0,
  my_plays: 0,
  my_wins: 0,
  my_losses: 0,
  my_draws: 0,
  my_win_rate: null,
  cooperative_plays: 0,
  cooperative_won: 0,
  cooperative_lost: 0,
  average_score: null,
  my_average_score: null,
  opponents: [],
  last_played_at: null,
  ...over,
});

export const playerStat = (
  player_id: number,
  name: string,
  over: Record<string, unknown> = {},
) => ({
  player_id,
  name,
  is_me: false,
  archived: false,
  plays: 0,
  competitive_plays: 0,
  wins: 0,
  losses: 0,
  draws: 0,
  undecided: 0,
  win_rate: null,
  cooperative_plays: 0,
  cooperative_won: 0,
  cooperative_lost: 0,
  average_score: null,
  average_rank: null,
  ...over,
});

export const months = Array.from({ length: 12 }, (_, i) => ({
  period: `2026-${String(i + 1).padStart(2, "0")}`,
  plays: i === 0 ? 2 : i === 3 ? 4 : 0,
}));

// Friends and Work split the plays; the all-groups view also has untagged plays.
export const GROUPS = [
  {
    group_id: 1,
    name: "Friends",
    archived: false,
    plays: 9,
    my_wins: 4,
    my_losses: 2,
    my_draws: 1,
    my_win_rate: 0.5714,
  },
  {
    group_id: 2,
    name: "Work",
    archived: true,
    plays: 2,
    my_wins: 1,
    my_losses: 1,
    my_draws: 0,
    my_win_rate: 0.5,
  },
];

export const stats = (over: Record<string, unknown> = {}) => ({
  filters: {
    year: null,
    game_id: null,
    player_id: null,
    include_archived: true,
    group_id: null,
  },
  groups: GROUPS,
  has_me: true,
  totals: {
    plays: 13,
    games: 3,
    players: 5,
    hours_played: 3.25,
    plays_with_duration: 4,
    my_plays: 12,
    my_competitive_plays: 10,
    my_wins: 5,
    my_losses: 2,
    my_draws: 2,
    my_undecided: 1,
    my_win_rate: 0.5556,
    cooperative_plays: 2,
    cooperative_won: 1,
    cooperative_lost: 1,
  },
  head_to_head: [ANN, BOB, CY, DEE],
  by_game: [
    gameStat(10, "Azul", {
      plays: 10,
      my_plays: 9,
      my_wins: 5,
      my_losses: 2,
      my_draws: 2,
      my_win_rate: 0.5556,
      average_score: 27.5,
      my_average_score: 28,
      last_played_at: "2026-04-04T10:00:00Z",
      opponents: [
        { player_id: 2, name: "Ann", plays: 8, wins: 1, win_rate: 0.125 },
      ],
    }),
    gameStat(12, "Pandemic", {
      plays: 2,
      my_plays: 2,
      cooperative_plays: 2,
      cooperative_won: 1,
      cooperative_lost: 1,
    }),
    gameStat(11, "Brass", {
      plays: 1,
      my_plays: 1,
      last_played_at: "2026-03-02T10:00:00Z",
    }),
  ],
  players: [
    playerStat(1, "admin", {
      is_me: true,
      plays: 12,
      wins: 5,
      losses: 2,
      draws: 2,
      win_rate: 0.5556,
      average_rank: 1.5,
    }),
    playerStat(2, "Ann", {
      plays: 10,
      wins: 1,
      losses: 3,
      draws: 2,
      win_rate: 0.1667,
      average_score: 30,
    }),
  ],
  activity: {
    granularity: "year",
    periods: [
      { period: "2025", plays: 1 },
      { period: "2026", plays: 12 },
    ],
    most_played_games: [
      { game_id: 10, name: "Azul", plays: 10 },
      { game_id: 12, name: "Pandemic", plays: 2 },
    ],
    frequent_opponents: [
      { player_id: 2, name: "Ann", plays: 10 },
      { player_id: 3, name: "Bob", plays: 5 },
    ],
    available_years: [2026, 2025],
  },
  ...over,
});

export const gameRow = (id: number, name: string) => ({
  id,
  name,
  year: null,
  image_url: null,
  bgg_id: null,
  min_players: null,
  max_players: null,
  playing_time_minutes: null,
  weight: null,
  designers: [],
  categories: [],
  source: "manual",
  notes: null,
  archived: false,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  play_count: 1,
  last_played_at: null,
  my_play_count: 1,
  my_wins: 0,
});
export const playerRow = (id: number, name: string, is_me = false) => ({
  id,
  name,
  colour: null,
  archived: false,
  is_me,
  created_at: "2026-01-01T00:00:00Z",
  play_count: 1,
});

/**
 * Placement of Ann (`GET /api/games/players/2/placements`), hand-computed. Six used plays, one per row:
 *   2 players: Azul 0, Azul 0, Brass 1             (raw 1, 1, 2)
 *   3 players: Azul 0.75                           (raw 2.5)
 *   4 players: Brass 0.5                           (raw 2.5)
 *   5 players: Azul 0.25                           (raw 2)
 * Overall average 2.5 / 6 = 0.4167 (raw 11 / 6 = 1.83); histogram 2, 0, 1, 0, 0, 1, 0, 1, 0, 1.
 * Skipped: one no-order play and one cooperative play. No 6+ play, so that bucket is empty.
 */
export const annPlacement = (over: Record<string, unknown> = {}) => ({
  player_id: 2,
  name: "Ann",
  filters: { year: null, game_id: null, group_id: null, kind: null },
  plays: 6,
  skipped: { no_order: 1, cooperative: 1, solo: 0 },
  histogram: bins10([2, 0, 1, 0, 0, 1, 0, 1, 0, 1]),
  average_normalised: 0.4167,
  average_raw: 1.83,
  players_average_raw: 3,
  win_rate: 0.5,
  by_player_count: [
    {
      min_players: 2,
      max_players: 2,
      plays: 3,
      average_normalised: 0.3333,
      average_raw: 1.33,
      win_rate: 0.6667,
      histogram: bins5([2, 0, 0, 0, 1]),
    },
    {
      min_players: 3,
      max_players: 3,
      plays: 1,
      average_normalised: 0.75,
      average_raw: 2.5,
      win_rate: 1,
      histogram: bins5([0, 0, 0, 1, 0]),
    },
    {
      min_players: 4,
      max_players: 4,
      plays: 1,
      average_normalised: 0.5,
      average_raw: 2.5,
      win_rate: 0,
      histogram: bins5([0, 0, 1, 0, 0]),
    },
    {
      min_players: 5,
      max_players: 5,
      plays: 1,
      average_normalised: 0.25,
      average_raw: 2,
      win_rate: null,
      histogram: bins5([0, 1, 0, 0, 0]),
    },
    {
      min_players: 6,
      max_players: null,
      plays: 0,
      average_normalised: null,
      average_raw: null,
      win_rate: null,
      histogram: bins5([0, 0, 0, 0, 0]),
    },
  ],
  by_game: [
    {
      game_id: 10,
      name: "Azul",
      plays: 4,
      average_normalised: 0.25,
      win_rate: 0.5,
    },
    {
      game_id: 11,
      name: "Brass",
      plays: 2,
      average_normalised: 0.75,
      win_rate: 0.5,
    },
  ],
  ...over,
});

/** A player with no used play: every figure empty. */
export const emptyPlacement = (player_id: number) =>
  annPlacement({
    player_id,
    name: `Player ${player_id}`,
    plays: 0,
    skipped: { no_order: 0, cooperative: 0, solo: 0 },
    histogram: bins10([0, 0, 0, 0, 0, 0, 0, 0, 0, 0]),
    average_normalised: null,
    average_raw: null,
    players_average_raw: null,
    win_rate: null,
    by_player_count: [2, 3, 4, 5, 6].map((n, i) => ({
      min_players: n,
      max_players: i === 4 ? null : n,
      plays: 0,
      average_normalised: null,
      average_raw: null,
      win_rate: null,
      histogram: bins5([0, 0, 0, 0, 0]),
    })),
    by_game: [],
  });

/** Ten equal bins over [0, 1]. */
function bins10(counts: number[]) {
  return counts.map((plays, i) => ({ low: i / 10, high: (i + 1) / 10, plays }));
}

/** Five equal bins over [0, 1]: `counts[i]` plays in `[i/5, (i+1)/5)`. */
function bins5(counts: number[]) {
  return counts.map((plays, i) => ({ low: i / 5, high: (i + 1) / 5, plays }));
}

// Who beats whom (`GET /api/games/rivalries`) for the three-player history of the backend test
// (tests/test_games_rivalries.py): admin ("me", id 1), Ann (2) and Bob (3). Hand-computed there:
// admin placed above Ann once, below once, tied once, undecided once (4 plays together, 3 decided).
export const rivalryCell = (
  player_id: number,
  opponent_id: number,
  wins: number,
  losses: number,
  ties: number,
  undecided_plays: number,
) => ({
  player_id,
  opponent_id,
  plays: wins + losses + ties + undecided_plays,
  decided_plays: wins + losses + ties,
  wins,
  losses,
  ties,
  undecided_plays,
});

const rivalryPlayer = (
  player_id: number,
  name: string,
  plays: number,
  decided_plays: number,
  is_me = false,
) => ({
  player_id,
  name,
  is_me,
  archived: false,
  plays,
  decided_plays,
});

// A pair's plays are its decided plays plus the one undecided play (the history's P4) every pair shares.
const rivalryPair = (
  player_id: number,
  name: string,
  opponent_id: number,
  opponent_name: string,
  wins: number,
  losses: number,
  ties: number,
) => ({
  player_id,
  name,
  opponent_id,
  opponent_name,
  plays: wins + losses + ties + 1,
  decided_plays: wins + losses + ties,
  wins,
  losses,
  ties,
});

export const RIVALRY_PLAYERS = [
  rivalryPlayer(3, "Bob", 6, 5),
  rivalryPlayer(1, "admin", 5, 4, true),
  rivalryPlayer(2, "Ann", 5, 4),
];

/** The matrix of the three-player history: Bob first (most plays), then admin, then Ann. */
export const rivalries = (over: Record<string, unknown> = {}) => ({
  filters: { year: null, game_id: null, group_id: null, kind: null },
  totals: { plays: 6, decided_plays: 5, undecided_plays: 1 },
  players: RIVALRY_PLAYERS,
  cells: [
    rivalryCell(3, 1, 1, 2, 1, 1), // Bob v admin
    rivalryCell(1, 3, 2, 1, 1, 1), // admin v Bob
    rivalryCell(1, 2, 1, 1, 1, 1), // admin v Ann
    rivalryCell(2, 1, 1, 1, 1, 1), // Ann v admin
    rivalryCell(2, 3, 3, 1, 0, 1), // Ann v Bob
    rivalryCell(3, 2, 1, 3, 0, 1), // Bob v Ann
  ],
  top_rivalries: [
    rivalryPair(3, "Bob", 1, "admin", 1, 2, 1),
    rivalryPair(3, "Bob", 2, "Ann", 1, 3, 0),
    rivalryPair(1, "admin", 2, "Ann", 1, 1, 1),
  ],
  ...over,
});

/**
 * Ratings (`GET /api/games/ratings`), hand-computed for players 1 (admin, me), 2 (Ann) and 3 (Bob).
 * Four rated plays of Azul (10), each between admin and Ann, so the change is zero-sum:
 *   Ann:   1500 -> 1516.0 (+16.0) -> 1500.0 (-16.0) -> 1516.0 (+16.0) -> 1515.2 (-0.8)
 *   admin: 1500 -> 1484.0 (-16.0) -> 1500.0 (+16.0) -> 1484.0 (-16.0) -> 1484.8 (+0.8)
 * Final ratings 1515.2 and 1484.8 (change +15.2 and -15.2). Bob has no rated play (no rating, no history).
 */
const RATED = { plays: 4, skipped: { cooperative: 1, solo: 1, no_order: 0 } };
export const ratingStep = (
  play_id: number,
  played_at: string,
  rating: number,
  change: number,
) => ({
  play_id,
  game_id: 10,
  played_at,
  rating,
  change,
});
const ANN_HISTORY = [
  ratingStep(101, "2026-01-01T10:00:00Z", 1516, 16),
  ratingStep(102, "2026-01-02T10:00:00Z", 1500, -16),
  ratingStep(103, "2026-01-03T10:00:00Z", 1516, 16),
  ratingStep(104, "2026-01-04T10:00:00Z", 1515.2, -0.8),
];
const ADMIN_HISTORY = [
  ratingStep(101, "2026-01-01T10:00:00Z", 1484, -16),
  ratingStep(102, "2026-01-02T10:00:00Z", 1500, 16),
  ratingStep(103, "2026-01-03T10:00:00Z", 1484, -16),
  ratingStep(104, "2026-01-04T10:00:00Z", 1484.8, 0.8),
];

export const ratingRow = (
  player_id: number,
  name: string,
  rating: number | null,
  rated_plays: number,
  change: number | null,
) => ({ player_id, name, rating, rated_plays, rating_change: change });

export const playerRating = (
  player_id: number,
  name: string,
  rating: number | null,
  rated_plays: number,
  change: number | null,
  history: ReturnType<typeof ratingStep>[] = [],
) => ({
  ...ratingRow(player_id, name, rating, rated_plays, change),
  history,
  history_total: history.length,
  history_sampled: false,
});

export const ratingsOut = (over: Record<string, unknown> = {}) => ({
  constants: { start_rating: 1500, k_factor: 32, history_max_points: 200 },
  filters: {
    year: null,
    game_id: null,
    group_id: null,
    kind: null,
    player_id: null,
  },
  plays_used: RATED.plays,
  skipped: RATED.skipped,
  players: [
    playerRating(2, "Ann", 1515.2, 4, 15.2, ANN_HISTORY),
    playerRating(1, "admin", 1484.8, 4, -15.2, ADMIN_HISTORY),
    playerRating(3, "Bob", null, 0, null),
  ],
  by_game: [
    {
      game_id: 10,
      name: "Azul",
      plays_used: RATED.plays,
      players: [
        ratingRow(2, "Ann", 1515.2, 4, 15.2),
        ratingRow(1, "admin", 1484.8, 4, -15.2),
      ],
    },
  ],
  ...over,
});

/** Replaces one ordered pair's cell (and nothing else) in a matrix. */
export const withCell = (
  m: ReturnType<typeof rivalries>,
  cell: ReturnType<typeof rivalryCell>,
) => ({
  ...m,
  cells: m.cells.map((c) =>
    c.player_id === cell.player_id && c.opponent_id === cell.opponent_id
      ? cell
      : c,
  ),
});

/** Finishing comparisons of `playerId`: for me (1) against Ann; for Ann (2) against me; none otherwise. */
export function comparisonsOut(playerId: number) {
  const row =
    playerId === 1
      ? {
          player_id: 2,
          name: "Ann",
          archived: false,
          plays_compared: 4,
          higher: 1,
          lower: 2,
          equal: 1,
          higher_rate: 0.25,
          lower_rate: 0.5,
        }
      : playerId === 2
        ? {
            player_id: 1,
            name: "admin",
            archived: false,
            plays_compared: 4,
            higher: 2,
            lower: 1,
            equal: 1,
            higher_rate: 0.5,
            lower_rate: 0.25,
          }
        : null;
  return {
    player_id: playerId,
    name: playerId === 1 ? "admin" : `Player ${playerId}`,
    filters: { year: null, game_id: null, group_id: null, kind: null },
    skipped: { no_order: 0, cooperative: 1, solo: 0 },
    comparisons: row ? [row] : [],
  };
}

export function setup(
  body: Mocked | ((req: Request) => Mocked) = { status: 200, body: stats() },
  placements?: Mocked | ((req: Request) => Mocked),
  matrix: Mocked | ((req: Request) => Mocked) = {
    status: 200,
    body: rivalries(),
  },
  ratings: Mocked | ((req: Request) => Mocked) = {
    status: 200,
    body: ratingsOut(),
  },
  overall: Mocked | ((req: Request) => Mocked) = {
    status: 200,
    body: overallOut(),
  },
  comparisons?: Mocked | ((req: Request) => Mocked),
) {
  const urls: URL[] = [];
  const handler = (req: Request): Mocked => {
    urls.push(new URL(req.url));
    return typeof body === "function" ? body(req) : body;
  };
  mockApi({
    ...auth,
    "GET /api/games/stats": handler,
    "GET /api/games/rivalries": matrix,
    "GET /api/games": {
      status: 200,
      body: {
        items: [
          gameRow(10, "Azul"),
          gameRow(11, "Brass"),
          gameRow(12, "Pandemic"),
        ],
        total: 3,
        limit: 200,
        offset: 0,
      },
    },
    "GET /api/games/players": {
      status: 200,
      body: {
        items: [
          playerRow(1, "admin", true),
          playerRow(2, "Ann"),
          playerRow(3, "Bob"),
        ],
      },
    },
    "GET /api/games/ratings": ratings,
    "GET /api/games/stats/overall": overall,
    // Placements of every player the stats mock lists: Ann's, and an empty one for the others.
    ...Object.fromEntries(
      [1, 2, 3, 4, 5].map((id) => [
        `GET /api/games/players/${id}/placements`,
        placements ?? {
          status: 200,
          body: id === 2 ? annPlacement() : emptyPlacement(id),
        },
      ]),
    ),
    // Finishing comparisons: me and Ann are compared (Ann above me once, below twice, level once).
    ...Object.fromEntries(
      [1, 2, 3, 4, 5].map((id) => [
        `GET /api/games/players/${id}/comparisons`,
        comparisons ?? { status: 200, body: comparisonsOut(id) },
      ]),
    ),
    "GET /api/games/groups": {
      status: 200,
      body: {
        items: [
          {
            id: 1,
            name: "Friends",
            colour: null,
            archived: false,
            created_at: "2026-01-01T00:00:00Z",
            play_count: 9,
          },
          {
            id: 2,
            name: "Work",
            colour: null,
            archived: true,
            created_at: "2026-01-01T00:00:00Z",
            play_count: 2,
          },
        ],
      },
    },
  });
  return urls;
}

export const last = (urls: URL[]) => urls[urls.length - 1]!;

export const firstCol = (table: HTMLElement) =>
  within(table)
    .getAllByRole("rowheader")
    .map((h) => h.textContent ?? "")
    .filter((t) => !t.startsWith("Games with"));

/** One row of `GET /api/games/stats/overall`; `favourite_game` and the figures default to a player with plays. */
export const overallRow = (
  player_id: number,
  name: string,
  over: Record<string, unknown> = {},
) => ({
  player_id,
  name,
  is_me: false,
  archived: false,
  plays: 0,
  wins: 0,
  losses: 0,
  draws: 0,
  win_rate: null,
  average_position_8: null,
  favourite_game: null,
  ...over,
});

/** Sample of `GET /api/games/stats/overall`: the server order (plays, then name). Neutral names only. */
export const overallOut = (over: Record<string, unknown> = {}) => ({
  filters: {
    year: null,
    game_id: null,
    group_id: null,
    kind: null,
    include_archived: true,
  },
  has_me: true,
  players: [
    overallRow(1, "admin", {
      is_me: true,
      plays: 12,
      wins: 5,
      losses: 2,
      draws: 2,
      win_rate: 0.5556,
      average_position_8: 2.1,
      favourite_game: { game_id: 10, name: "Azul", plays: 9 },
    }),
    overallRow(2, "Ann", {
      plays: 10,
      wins: 1,
      losses: 3,
      draws: 2,
      win_rate: 0.1667,
      average_position_8: 4.25,
      favourite_game: { game_id: 10, name: "Azul", plays: 8 },
    }),
    // Three plays with no decided result and no play with an order: the win rate and position are dashes.
    overallRow(3, "Bob", {
      plays: 3,
      favourite_game: { game_id: 12, name: "Pandemic", plays: 3 },
    }),
  ],
  ...over,
});
