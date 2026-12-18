import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";

import { ApiError } from "./api/client";
import { App } from "./App";
import { AuthProvider } from "./auth/AuthContext";
import { applyStoredThemeToDocument } from "./lib/enterpriseTheme";
import { registerOfflineShell } from "./lib/pwa";
import "./styles.css";

// P11-20 : thème mémorisé appliqué avant le premier rendu (écran de chargement, pages publiques).
applyStoredThemeToDocument();

if (import.meta.env.PROD) {
  window.addEventListener("load", () => {
    void registerOfflineShell().catch(() => undefined);
  });
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      // Pas de nouvelle tentative sur un refus ou une erreur métier : seulement sur incident réseau/serveur.
      retry: (count, error) => count < 2 && (!(error instanceof ApiError) || error.status === 0 || error.status >= 500),
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AuthProvider>
          <App />
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
