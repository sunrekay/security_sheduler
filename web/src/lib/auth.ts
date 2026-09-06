// OIDC Authorization Code + PKCE через Keycloak (клиент web). Токен обновляется тихо, роли приходят из GET /me.
import { UserManager, WebStorageStateStore, type User } from "oidc-client-ts";

const kc = import.meta.env.VITE_KEYCLOAK_URL ?? "http://localhost:8180/auth";
const realm = import.meta.env.VITE_KEYCLOAK_REALM ?? "shifts";

export const userManager = new UserManager({
  authority: `${kc}/realms/${realm}`,
  client_id: import.meta.env.VITE_KEYCLOAK_CLIENT_ID ?? "web",
  redirect_uri: `${window.location.origin}/callback`,
  post_logout_redirect_uri: window.location.origin,
  response_type: "code",
  scope: "openid profile",
  automaticSilentRenew: true,
  userStore: new WebStorageStateStore({ store: window.sessionStorage }),
});

export async function currentUser(): Promise<User | null> {
  const user = await userManager.getUser();
  return user && !user.expired ? user : null;
}

export async function accessToken(): Promise<string | null> {
  const user = await currentUser();
  return user?.access_token ?? null;
}

export function login(returnTo?: string): Promise<void> {
  return userManager.signinRedirect({ state: returnTo ?? window.location.pathname + window.location.search });
}

export function logout(): Promise<void> {
  return userManager.signoutRedirect();
}
