import type { ReactElement } from "react";
import type { RouteObject } from "react-router-dom";
import { Navigate } from "react-router-dom";
import { RequireAuth } from "@/auth/RequireAuth";
import { GroupPage } from "@/features/groups/GroupPage";
import { GroupsPage } from "@/features/groups/GroupsPage";
import { MediaPage } from "@/features/media/MediaPage";
import { AdminOnly, SettingsLayout } from "@/features/settings/SettingsLayout";
import { RedirectTo } from "@/layout/RedirectTo";
import { ModuleRoute } from "@/modules/ModuleRoute";
import { LegacyRedirect, MediaRedirect } from "@/modules/redirects";
import { Shell } from "@/layout/Shell";
import { AutomationPage } from "@/pages/AutomationPage";
import { CalendarPage } from "@/pages/CalendarPage";
import { GamePage } from "@/features/games/GamePage";
import { GamesHomePage } from "@/features/games/GamesHomePage";
import { GamesStatsRoute, ResultsRedirect } from "@/features/games/GamesStatsPage";
import { GameStatsPage } from "@/features/games/GameStatsPage";
import { OverallStatsPage } from "@/features/games/OverallStatsPage";
import { PlayerStatsListPage } from "@/features/games/PlayerStatsListPage";
import { PlayerStatsRoute } from "@/features/games/PlayerStatsPage";
import { GamesLibraryPage } from "@/features/games/GamesLibraryPage";
import { PlayersPage } from "@/features/games/PlayersPage";
import { PlayFormPage } from "@/features/games/PlayFormPage";
import { DiscoverPage } from "@/pages/DiscoverPage";
import { HomePage } from "@/pages/HomePage";
import { ReadHomePage } from "@/pages/ReadHomePage";
import { HubPage } from "@/features/hub/HubPage";
import { ImportExportPage } from "@/pages/ImportExportPage";
import { IntegrationsPage } from "@/pages/IntegrationsPage";
import { LibraryPage } from "@/pages/LibraryPage";
import { LoginPage } from "@/pages/LoginPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { SearchPage } from "@/pages/SearchPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { SourcesPage } from "@/pages/SourcesPage";
import { StatsPage } from "@/pages/StatsPage";
import { UiModeRoot } from "@/ui/UiModeRoot";
import { WrappedPage } from "@/features/wrapped/WrappedPage";

/**
 * The screens of a media module (Watch, Read); paths are relative to the module's base path.
 * `home` is the module's own home page.
 */
const mediaModuleRoutes = (home: ReactElement): RouteObject[] => [
  { index: true, element: <Navigate to="home" replace /> },
  { path: "home", element: home },
  { path: "library", element: <LibraryPage /> },
  { path: "search", element: <SearchPage /> },
  { path: "discover", element: <DiscoverPage /> },
  { path: "media/:id", element: <MediaPage /> },
  { path: "groups", element: <GroupsPage /> },
  { path: "groups/:id", element: <GroupPage /> },
  { path: "calendar", element: <CalendarPage /> },
  { path: "stats", element: <StatsPage /> },
  { path: "*", element: <NotFoundPage /> },
];

const gamesRoutes: RouteObject[] = [
  { index: true, element: <Navigate to="home" replace /> },
  { path: "home", element: <GamesHomePage /> },
  { path: "library", element: <GamesLibraryPage /> },
  { path: "players", element: <PlayersPage /> },
  { path: "stats", element: <GamesStatsRoute /> },
  { path: "stats/games", element: <GameStatsPage /> },
  { path: "stats/players", element: <PlayerStatsListPage /> },
  { path: "stats/overall", element: <OverallStatsPage /> },
  { path: "results", element: <ResultsRedirect /> },
  { path: "players/:id/stats", element: <PlayerStatsRoute /> },
  { path: "plays/new", element: <PlayFormPage /> },
  { path: "plays/:id/edit", element: <PlayFormPage /> },
  { path: ":id", element: <GamePage /> },
  { path: "*", element: <NotFoundPage /> },
];

/** Feature issues add their routes inside the authenticated shell below. */
export const routes: RouteObject[] = [
  {
    element: <UiModeRoot />,
    children: [
      { path: "/login", element: <LoginPage /> },
      {
        element: <RequireAuth />,
        children: [
          {
            element: <Shell />,
            children: [
              { path: "hub", element: <HubPage /> },
              { path: "wrapped", element: <WrappedPage /> },
              { path: "watch", element: <ModuleRoute module="watch" />, children: mediaModuleRoutes(<HomePage />) },
              { path: "read", element: <ModuleRoute module="read" />, children: mediaModuleRoutes(<ReadHomePage />) },
              { path: "games", element: <ModuleRoute module="games" />, children: gamesRoutes },
              // Pre-module URLs: same page inside the last used (else first enabled) module.
              { index: true, element: <LegacyRedirect /> },
              { path: "home", element: <LegacyRedirect /> },
              { path: "library", element: <LegacyRedirect /> },
              { path: "search", element: <LegacyRedirect /> },
              { path: "discover", element: <LegacyRedirect /> },
              { path: "groups", element: <LegacyRedirect /> },
              { path: "groups/:id", element: <LegacyRedirect /> },
              { path: "calendar", element: <LegacyRedirect /> },
              { path: "stats", element: <LegacyRedirect /> },
              { path: "media/:id", element: <MediaRedirect /> },
              {
                path: "automation",
                element: <RedirectTo to="/settings/automation" />,
              },
              {
                path: "import-export",
                element: <RedirectTo to="/settings/import-export" />,
              },
              {
                path: "settings",
                element: <SettingsLayout />,
                children: [
                  {
                    index: true,
                    element: <RedirectTo to="/settings/general" />,
                  },
                  { path: "general", element: <SettingsPage /> },
                  { path: "sources", element: <SourcesPage /> },
                  { path: "automation", element: <AutomationPage /> },
                  { path: "import-export", element: <ImportExportPage /> },
                  {
                    path: "integrations",
                    element: (
                      <AdminOnly>
                        <IntegrationsPage />
                      </AdminOnly>
                    ),
                  },
                ],
              },
              { path: "*", element: <NotFoundPage /> },
            ],
          },
        ],
      },
    ],
  },
];
