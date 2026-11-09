import { useEffect, useState } from "react";
import axios from "axios";
import { Link, useLocation } from "react-router-dom";
import api, { authService, getStoredAuthToken } from "../../services/api";

type AuthorizationParameters = {
  client_id: string;
  redirect_uri: string;
  state: string;
  code_challenge: string;
  code_challenge_method: string;
  device_public_jwk: { kty: string; crv: string; x: string; y: string };
};

function isPublicDeviceJwk(
  value: unknown,
): value is AuthorizationParameters["device_public_jwk"] {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const jwk = value as Record<string, unknown>;
  return (
    jwk.kty === "EC" &&
    jwk.crv === "P-256" &&
    typeof jwk.x === "string" &&
    /^[A-Za-z0-9_-]{43}$/.test(jwk.x) &&
    typeof jwk.y === "string" &&
    /^[A-Za-z0-9_-]{43}$/.test(jwk.y) &&
    Object.keys(jwk).every((key) => ["kty", "crv", "x", "y"].includes(key))
  );
}

function readAuthorizationParameters(search: string): AuthorizationParameters {
  const query = new URLSearchParams(search);
  const clientId = query.get("client_id") || "";
  const redirectUri = query.get("redirect_uri") || "";
  const state = query.get("state") || "";
  const challenge = query.get("code_challenge") || "";
  const method = query.get("code_challenge_method") || "";
  const appVersion = query.get("app_version") || "";
  let jwk: unknown;
  try {
    jwk = JSON.parse(query.get("device_public_jwk") || "");
  } catch {
    throw new Error("The Desktop authorization request is malformed.");
  }
  const callback = new URL(redirectUri);
  if (
    clientId !== "aeroguard-desktop" ||
    callback.protocol !== "http:" ||
    callback.hostname !== "127.0.0.1" ||
    !callback.port ||
    callback.pathname !== "/oauth/callback" ||
    callback.username ||
    callback.password ||
    callback.search ||
    callback.hash ||
    method !== "S256" ||
    !/^[A-Za-z0-9_-]{43,128}$/.test(state) ||
    !/^[A-Za-z0-9_-]{43}$/.test(challenge) ||
    !/^[A-Za-z0-9.+_-]{1,64}$/.test(appVersion) ||
    !isPublicDeviceJwk(jwk)
  ) {
    throw new Error("The Desktop authorization request is invalid.");
  }
  return {
    client_id: clientId,
    redirect_uri: redirectUri,
    state,
    code_challenge: challenge,
    code_challenge_method: method,
    device_public_jwk: jwk,
  };
}

export default function DesktopAuthorization() {
  const location = useLocation();
  const [identity, setIdentity] = useState<{
    username: string;
    is_owner: boolean;
  } | null>(null);
  const [loadingIdentity, setLoadingIdentity] = useState(true);
  const [connecting, setConnecting] = useState(false);
  const [error, setError] = useState("");
  const [invalidRequest] = useState(() => {
    try {
      readAuthorizationParameters(location.search);
      return "";
    } catch (requestError) {
      return requestError instanceof Error
        ? requestError.message
        : "The Desktop authorization request is invalid.";
    }
  });

  useEffect(() => {
    if (!getStoredAuthToken()) {
      setLoadingIdentity(false);
      return;
    }
    void authService
      .getMe()
      .then(({ data }) =>
        setIdentity({
          username: data.username,
          is_owner: data.is_owner || data.role === "Owner",
        }),
      )
      .catch((requestError: unknown) => {
        if (axios.isAxiosError(requestError) && requestError.response?.status === 401) {
          setIdentity(null);
          return;
        }
        setError("Could not verify the signed-in AeroGuard account.");
      })
      .finally(() => setLoadingIdentity(false));
  }, []);

  const handleAuthorize = async () => {
    setConnecting(true);
    setError("");
    try {
      const parameters = readAuthorizationParameters(location.search);
      const response = await api.post<{ redirect_uri: string }>(
        "/oauth/authorize",
        {
          ...parameters,
          display_name: "Windows Desktop",
          platform: "Windows",
          app_version: new URLSearchParams(location.search).get("app_version"),
        },
      );
      const callback = new URL(response.data.redirect_uri);
      const expectedCallback = new URL(parameters.redirect_uri);
      if (
        callback.origin !== expectedCallback.origin ||
        callback.pathname !== expectedCallback.pathname ||
        callback.username ||
        callback.password ||
        callback.searchParams.get("state") !== parameters.state ||
        !callback.searchParams.get("code") ||
        !callback.searchParams.get("iss")
      ) {
        throw new Error("Central returned an invalid OAuth callback.");
      }
      window.location.assign(callback.toString());
    } catch (requestError: unknown) {
      const detail = axios.isAxiosError<{ detail?: { message?: string } | string }>(
        requestError,
      )
        ? requestError.response?.data?.detail
        : undefined;
      setError(
        typeof detail === "string"
          ? detail
          : detail?.message ||
              (requestError instanceof Error
                ? requestError.message
                : "Could not connect this Desktop."),
      );
    } finally {
      setConnecting(false);
    }
  };

  const loginUrl = new URL("/login", window.location.origin);
  loginUrl.searchParams.set("desktopAuthorization", location.search);

  return (
    <main className="flex min-h-screen items-center justify-center bg-[#0c0e12] px-5 text-white">
      <section className="w-full max-w-lg rounded-2xl border border-white/10 bg-[#16191f] p-8 shadow-2xl">
        <p className="text-xs font-bold uppercase tracking-[0.25em] text-[#adc6ff]">
          AeroGuard AI
        </p>
        <h1 className="mt-4 text-2xl font-bold">Connect Desktop</h1>
        <p className="mt-3 text-sm leading-6 text-gray-400">
          Authorize this Windows Desktop to use your AeroGuard customer account.
          The Desktop receives access only for the customer account shown here.
        </p>

        {invalidRequest && (
          <p role="alert" className="mt-6 rounded-xl bg-red-500/10 p-4 text-sm text-red-300">
            {invalidRequest}
          </p>
        )}
        {error && (
          <p role="alert" className="mt-6 rounded-xl bg-red-500/10 p-4 text-sm text-red-300">
            {error}
          </p>
        )}

        {!invalidRequest && loadingIdentity && (
          <p className="mt-6 text-sm text-gray-300">Checking your account…</p>
        )}
        {!invalidRequest && !loadingIdentity && !identity && (
          <div className="mt-6 space-y-4">
            <p className="text-sm text-gray-300">
              Sign in to Central to review and approve this connection.
            </p>
            <Link
              to={`${loginUrl.pathname}${loginUrl.search}`}
              className="block rounded-xl bg-[#adc6ff] px-5 py-3 text-center text-sm font-bold text-[#0c0e12]"
            >
              Sign in to continue
            </Link>
          </div>
        )}
        {!invalidRequest && !loadingIdentity && identity && (
          <div className="mt-6 space-y-5">
            <div className="rounded-xl border border-white/10 bg-black/20 p-4">
              <p className="text-xs uppercase tracking-wider text-gray-500">
                Signed in as
              </p>
              <p className="mt-1 font-semibold text-white">{identity.username}</p>
            </div>
            {identity.is_owner ? (
              <p role="alert" className="text-sm text-rose-300">
                Platform Owner accounts cannot authorize a customer Desktop.
              </p>
            ) : (
              <button
                type="button"
                onClick={handleAuthorize}
                disabled={connecting}
                className="w-full rounded-xl bg-[#adc6ff] px-5 py-3 text-sm font-bold text-[#0c0e12] disabled:opacity-60"
              >
                {connecting ? "Connecting…" : "Authorize this Desktop"}
              </button>
            )}
          </div>
        )}
      </section>
    </main>
  );
}
