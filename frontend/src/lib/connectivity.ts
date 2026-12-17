import { useEffect, useState } from "react";

import { onServerReachabilityChange, serverRecentlyReachable } from "./serverReachability";

function browserIsOnline(): boolean {
  return typeof navigator === "undefined" || navigator.onLine;
}

/**
 * Réseau disponible : annoncé par le navigateur, ou prouvé par une réponse du serveur reçue depuis la dernière coupure
 * (voir `serverReachability`). Aucune requête de contrôle n'est émise.
 */
export function isOnline(): boolean {
  return browserIsOnline() || serverRecentlyReachable();
}

/**
 * Suit l'état réseau. Relu aussi au retour au premier plan (`visibilitychange`, `pageshow`, `focus`) : une application
 * installée iOS peut reprendre sans recevoir l'événement « online ».
 */
export function useConnectivity(): boolean {
  const [online, setOnline] = useState(isOnline);

  useEffect(() => {
    const update = () => setOnline(isOnline());
    const onVisible = () => {
      if (typeof document === "undefined" || document.visibilityState === "visible") update();
    };
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    window.addEventListener("pageshow", update);
    window.addEventListener("focus", update);
    document.addEventListener("visibilitychange", onVisible);
    const stop = onServerReachabilityChange(update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
      window.removeEventListener("pageshow", update);
      window.removeEventListener("focus", update);
      document.removeEventListener("visibilitychange", onVisible);
      stop();
    };
  }, []);

  return online;
}

/**
 * Déclenche `callback` quand l'application revient au premier plan ou que le réseau revient : retour d'arrière-plan,
 * réouverture depuis l'icône (`pageshow`), focus, événement « online », première réponse du serveur après une coupure.
 */
export function onForegroundOrReconnect(callback: () => void): () => void {
  const onVisible = () => {
    if (document.visibilityState === "visible") callback();
  };
  window.addEventListener("online", callback);
  window.addEventListener("pageshow", callback);
  window.addEventListener("focus", callback);
  document.addEventListener("visibilitychange", onVisible);
  const stop = onServerReachabilityChange(() => {
    if (serverRecentlyReachable()) callback();
  });
  return () => {
    window.removeEventListener("online", callback);
    window.removeEventListener("pageshow", callback);
    window.removeEventListener("focus", callback);
    document.removeEventListener("visibilitychange", onVisible);
    stop();
  };
}
