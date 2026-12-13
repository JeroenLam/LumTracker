import type { RouteObject } from "react-router-dom";
import { Navigate } from "react-router-dom";
import { RequireAuth } from "@/auth/RequireAuth";
import { GroupPage } from "@/features/groups/GroupPage";
import { GroupsPage } from "@/features/groups/GroupsPage";
import { MediaPage } from "@/features/media/MediaPage";
import { AdminOnly, SettingsLayout } from "@/features/settings/SettingsLayout";
import { RedirectTo } from "@/layout/RedirectTo";
import { Shell } from "@/layout/Shell";
import { AutomationPage } from "@/pages/AutomationPage";
import { CalendarPage } from "@/pages/CalendarPage";
import { DiscoverPage } from "@/pages/DiscoverPage";
import { HomePage } from "@/pages/HomePage";
import { ImportExportPage } from "@/pages/ImportExportPage";
import { IntegrationsPage } from "@/pages/IntegrationsPage";
import { LibraryPage } from "@/pages/LibraryPage";
import { LoginPage } from "@/pages/LoginPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { SearchPage } from "@/pages/SearchPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { StatsPage } from "@/pages/StatsPage";
import { UiModeRoot } from "@/ui/UiModeRoot";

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
              { index: true, element: <Navigate to="/home" replace /> },
              { path: "home", element: <HomePage /> },
              { path: "library", element: <LibraryPage /> },
              { path: "search", element: <SearchPage /> },
              { path: "discover", element: <DiscoverPage /> },
              { path: "media/:id", element: <MediaPage /> },
              { path: "groups", element: <GroupsPage /> },
              { path: "groups/:id", element: <GroupPage /> },
              { path: "calendar", element: <CalendarPage /> },
              { path: "stats", element: <StatsPage /> },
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
