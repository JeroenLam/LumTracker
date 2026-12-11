import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { registerServiceWorker } from "./pwa/register";
import { restoreQueryCache, startPersisting } from "./pwa/persist";
import { routes } from "./routes";
import "./index.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 15_000, refetchOnWindowFocus: false, refetchOnReconnect: false } },
});

// Offline support: last-loaded library (per user, localStorage) + production-only service worker.
startPersisting(queryClient, restoreQueryCache(queryClient));
registerServiceWorker();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={createBrowserRouter(routes)} />
    </QueryClientProvider>
  </StrictMode>,
);
