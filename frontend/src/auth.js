import Keycloak from "keycloak-js";

let keycloak = null;
let tokenTimer = null;

export function isAuthEnabled(cfg) {
  return Boolean(cfg?.keycloak?.enabled);
}

export function getKeycloak() {
  return keycloak;
}

export async function initAuth(cfg) {
  if (!cfg?.keycloak?.enabled) {
    return { enabled: false, keycloak: null };
  }

  const { url, realm, clientId } = cfg.keycloak;
  if (!url || !realm || !clientId) {
    throw new Error("Keycloak enabled but missing url/realm/clientId");
  }

  keycloak = new Keycloak({ url, realm, clientId });

  const authenticated = await keycloak.init({
    onLoad: "login-required",
    pkceMethod: "S256",
    checkLoginIframe: false
  });

  if (!authenticated) {
    throw new Error("Keycloak authentication failed");
  }

  const refreshSec = Math.max(10, parseInt(cfg.keycloak.minTokenValiditySec || "30", 10) || 30);

  if (tokenTimer) {
    clearInterval(tokenTimer);
  }

  tokenTimer = setInterval(() => {
    if (!keycloak) return;
    keycloak.updateToken(refreshSec).catch(() => {
      // ignore; UI will fail requests and can prompt re-login
    });
  }, 10_000);

  return { enabled: true, keycloak };
}

export async function getAccessToken() {
  if (!keycloak) return null;
  try {
    await keycloak.updateToken(30);
  } catch {
    // ignore
  }
  return keycloak.token || null;
}
