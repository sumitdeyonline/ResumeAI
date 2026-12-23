import React, { useEffect, useState } from "react";
import { Auth0Provider, useAuth0 } from "@auth0/auth0-react";
import { Sparkles } from "lucide-react";
import { api } from "../api";
import type { AuthConfigInfo } from "../types";
import App from "../App";

export interface Auth0Adapter {
  isLoading: boolean;
  isAuthenticated: boolean;
  error?: Error;
  userEmail?: string;
  userName?: string;
  userPicture?: string;
  loginWithRedirect: () => Promise<void>;
  logout: () => void;
  getAccessToken: () => Promise<string | null>;
}

const DEFAULT_AUTH_CONFIG: AuthConfigInfo = {
  auth_mode: "auth0",
  auth0_enabled: false,
  auth0_domain: "",
  auth0_client_id: "",
  auth0_audience: "",
  local_login_enabled: false,
};

const Auth0ConnectedApp: React.FC<{ authConfig: AuthConfigInfo }> = ({ authConfig }) => {
  const {
    isLoading,
    isAuthenticated,
    error,
    user,
    loginWithRedirect,
    logout,
    getAccessTokenSilently,
  } = useAuth0();

  const adapter: Auth0Adapter = {
    isLoading,
    isAuthenticated,
    error,
    userEmail: user?.email,
    userName: user?.name,
    userPicture: user?.picture,
    loginWithRedirect: () =>
      loginWithRedirect({
        authorizationParams: {
          audience: authConfig.auth0_audience,
          scope: "openid profile email",
        },
      }),
    logout: () => {
      logout({ logoutParams: { returnTo: window.location.origin } });
    },
    getAccessToken: async (): Promise<string | null> => {
      try {
        const tok = await getAccessTokenSilently({
          authorizationParams: {
            audience: authConfig.auth0_audience,
            scope: "openid profile email",
          },
        });
        return tok ?? null;
      } catch {
        return null;
      }
    },
  };

  return <App authConfig={authConfig} auth0={adapter} />;
};

export const Auth0Root: React.FC = () => {
  const [authConfig, setAuthConfig] = useState<AuthConfigInfo | null>(null);

  useEffect(() => {
    api
      .authConfig()
      .then((cfg) => setAuthConfig(cfg))
      .catch(() => setAuthConfig(DEFAULT_AUTH_CONFIG));
  }, []);

  if (!authConfig) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950 text-slate-300">
        <div className="flex items-center gap-2.5 text-sm">
          <Sparkles className="h-4 w-4 animate-pulse text-indigo-400" />
          Initializing ResumeAI Authentication...
        </div>
      </div>
    );
  }

  if (authConfig.auth0_enabled && authConfig.auth0_domain && authConfig.auth0_client_id) {
    return (
      <Auth0Provider
        domain={authConfig.auth0_domain}
        clientId={authConfig.auth0_client_id}
        authorizationParams={{
          redirect_uri: window.location.origin,
          audience: authConfig.auth0_audience,
          scope: "openid profile email",
        }}
        cacheLocation="localstorage"
        useRefreshTokens={true}
        onRedirectCallback={(appState) => {
          const target = appState?.returnTo || window.location.pathname;
          window.history.replaceState({}, document.title, target);
        }}
      >
        <Auth0ConnectedApp authConfig={authConfig} />
      </Auth0Provider>
    );
  }

  return <App authConfig={authConfig} auth0={null} />;
};
