import React, { useState } from "react";
import {
  Shield,
  Lock,
  User,
  Loader2,
  Eye,
  EyeOff,
  ShieldCheck,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router-dom";
import axios from "axios";
import api, {
  authService,
  clearAuthState,
  persistAuthState,
  type AuthState,
} from "../../services/api";
import { getRegistrationPortalUrl } from "../../config/portal";
import { getApplicationMode } from "../../config/portal-navigation.js";
import surveillanceImg from "../../assets/images/auth/surveillance-control-room.png";

interface LoginProps {
  onLoginSuccess: (token: string, user: AuthState) => void;
}

const getPendingDesktopAuthorizationQuery = (search: string): string | null => {
  const params = new URLSearchParams(search);
  const raw = params.get("desktopAuthorization");

  if (!raw || raw === "null" || raw === "undefined") {
    return null;
  }

  const candidate = raw.trim();
  if (!candidate) {
    return null;
  }

  const normalized = candidate.startsWith("?")
    ? candidate
    : candidate.startsWith("client_id=")
      ? `?${candidate}`
      : candidate;

  const query = new URLSearchParams(
    normalized.startsWith("?") ? normalized.slice(1) : normalized,
  );

  const hasAuthorizationContext =
    query.has("client_id") &&
    query.has("redirect_uri") &&
    query.has("state") &&
    query.has("code_challenge") &&
    query.has("code_challenge_method");

  return hasAuthorizationContext ? normalized : null;
};

const Login = ({ onLoginSuccess }: LoginProps) => {
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const configuredApplicationMode = import.meta.env.VITE_AEROGUARD_APP_MODE;
  const isDesktopMode =
    configuredApplicationMode === "desktop"
      ? true
      : getApplicationMode(
          window.aeroguardDesktop,
          configuredApplicationMode,
        ) === "desktop";
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice] = useState(() =>
    new URLSearchParams(location.search).get("registered") === "1"
      ? "Registration complete. Sign in to check your account activation status."
      : "",
  );
  const [showPassword, setShowPassword] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");

    try {
      const response = await api.post("/auth/login", {
        username,
        password,
      });

      const token = response.data?.access_token;
      if (
        typeof token === "string" &&
        token.trim() &&
        token !== "null" &&
        token !== "undefined"
      ) {
        localStorage.setItem("ag_token", token);
        const identity = await authService.getMe();
        persistAuthState(identity.data);
        onLoginSuccess(token, identity.data);
        window.dispatchEvent(new Event("auth:login"));
        const authorizationQuery = getPendingDesktopAuthorizationQuery(
          location.search,
        );
        if (authorizationQuery) {
          navigate(`/desktop/authorize${authorizationQuery}`, { replace: true });
        }
      } else {
        setError(t("auth.invalidCredentials"));
      }
    } catch (requestError: unknown) {
      clearAuthState();
      const detail = axios.isAxiosError<{ detail?: string }>(requestError)
        ? requestError.response?.data?.detail
        : null;
      setError(
        typeof detail === "string" ? detail : t("auth.invalidCredentials"),
      );
    } finally {
      setLoading(false);
    }
  };

  const handleDesktopConnect = async () => {
    const bridge = window.aeroguardDesktop;
    if (!bridge) {
      setError(t("auth.desktopRuntimeUnavailable"));
      return;
    }
    setLoading(true);
    setError("");
    try {
      const { user } = await bridge.connectAccount();
      onLoginSuccess("", user);
      window.dispatchEvent(new Event("auth:login"));
    } catch (requestError: unknown) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : t("auth.invalidCredentials"),
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#0c0e12] text-white font-sans flex flex-col">
      {isDesktopMode && (
        <header className="flex justify-between items-center px-8 py-6 w-full max-w-screen-2xl mx-auto">
          <div className="flex items-center gap-2">
            <div className="bg-[#adc6ff] p-1.5 rounded-lg">
              <Shield className="text-[#0c0e12]" size={20} fill="currentColor" />
            </div>
            <span className="text-xl font-bold tracking-tight">AeroGuard AI</span>
          </div>
          <a
            href={getRegistrationPortalUrl()}
            className="text-sm font-medium hover:text-gray-300 transition-colors"
          >
            Create Account
          </a>
        </header>
      )}

      {/* Main Section */}
      <main className="flex-grow flex flex-col lg:flex-row items-center justify-center px-6 lg:px-20 py-8 gap-12 lg:gap-24 max-w-screen-2xl mx-auto w-full">
        {/* Left Side: Marketing/Image */}
        <div className="flex-1 max-w-xl space-y-8">
          <div className="inline-block px-4 py-1.5 rounded-full bg-[#2a2d35] border border-white/5 text-[11px] font-bold tracking-widest text-gray-300 uppercase">
            {isDesktopMode ? "AI-POWERED SMART SURVEILLANCE" : t("auth.heroBadge")}
          </div>

          <div className="space-y-6">
            <h1 className="text-5xl lg:text-6xl font-bold leading-[1.1] tracking-tight">
              {isDesktopMode ? "Secure Access to" : t("auth.heroTitle")}
              <br />
              <span className="text-white">AeroGuard AI</span>
            </h1>
            <p className="text-gray-400 text-lg leading-relaxed max-w-md">
              {isDesktopMode
                ? "Access the AeroGuard AI platform to monitor airports, railway stations, metro systems, and transportation hubs using AI-powered surveillance, real-time alerts, and centralized security management."
                : t("auth.heroDescription")}
            </p>
          </div>

          <div className="relative">
            <div className="absolute inset-0 bg-blue-500/5 blur-3xl rounded-full"></div>
            <img
              src={surveillanceImg}
              alt={
                isDesktopMode
                  ? "Surveillance Control Room"
                  : t("auth.heroImageAlt")
              }
              className="relative rounded-2xl border border-white/10 shadow-2xl w-full object-cover aspect-video"
            />
          </div>
        </div>

        {/* Right Side: Form */}
        <div className="flex-1 w-full max-w-md">
          <div className="mb-10">
            <h2 className="text-4xl font-bold mb-3">
              {isDesktopMode ? "Welcome Back" : t("auth.welcomeBack")}
            </h2>
            <p className="text-gray-400">
              {isDesktopMode
                ? "Connect your AeroGuard account to this Desktop."
                : t("auth.welcomeBackSubtitle")}
            </p>
          </div>

          {isDesktopMode ? (
            <div className="space-y-6">
              <p className="text-sm leading-6 text-gray-400">
                Connect this Desktop to your AeroGuard account in your browser.
                Your Central credentials are never entered into the Desktop.
              </p>
              {error && (
                <div className="bg-red-500/10 border border-red-500/20 text-red-400 p-4 rounded-xl text-sm font-medium">
                  {error}
                </div>
              )}
              <button
                type="button"
                onClick={handleDesktopConnect}
                disabled={loading}
                className="w-full bg-[#adc6ff] hover:bg-[#97b8ff] text-[#0c0e12] font-bold py-4 rounded-xl transition-all shadow-lg shadow-[#adc6ff]/10 active:scale-[0.99] flex items-center justify-center gap-2 uppercase tracking-widest text-sm disabled:opacity-60"
              >
                {loading ? (
                  <Loader2 className="animate-spin" size={20} />
                ) : (
                  "CONNECT ACCOUNT"
                )}
              </button>
            </div>
          ) : (
          <form onSubmit={handleSubmit} className="space-y-6">
            {notice && (
              <div className="rounded-xl border border-blue-400/20 bg-blue-400/10 p-4 text-sm text-blue-200">
                {notice}
              </div>
            )}
            {error && (
              <div className="bg-red-500/10 border border-red-500/20 text-red-400 p-4 rounded-xl text-sm font-medium">
                {error}
              </div>
            )}

            <div className="space-y-2">
              <label className="block text-sm font-medium text-gray-400">
                {t("auth.username")}
              </label>
              <div className="relative group">
                <User
                  className="absolute left-4 top-1/2 -translate-y-1/2 text-gray-600 group-focus-within:text-[#adc6ff] transition-colors"
                  size={20}
                />
                <input
                  type="text"
                  className="w-full bg-[#16191f] border border-[#2d3139] rounded-xl py-4 pl-12 pr-4 text-white focus:border-[#adc6ff]/50 outline-none transition-all placeholder:text-gray-700"
                  placeholder="admin_node_01"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  required
                />
              </div>
            </div>

            <div className="space-y-2">
              <div className="flex justify-between items-center">
                <label className="block text-sm font-medium text-gray-400">
                  {t("auth.password")}
                </label>
                <button
                  type="button"
                  className="text-xs font-bold text-gray-300 hover:text-white uppercase tracking-wider"
                >
                  {t("common.forgotPassword")}
                </button>
              </div>
              <div className="relative group">
                <Lock
                  className="absolute left-4 top-1/2 -translate-y-1/2 text-gray-600 group-focus-within:text-[#adc6ff] transition-colors"
                  size={20}
                />
                <input
                  type={showPassword ? "text" : "password"}
                  className="w-full bg-[#16191f] border border-[#2d3139] rounded-xl py-4 pl-12 pr-12 text-white focus:border-[#adc6ff]/50 outline-none transition-all placeholder:text-gray-700 font-mono"
                  placeholder="••••••••••••"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  className="absolute right-4 top-1/2 -translate-y-1/2 text-gray-600 hover:text-gray-400"
                >
                  {showPassword ? <EyeOff size={20} /> : <Eye size={20} />}
                </button>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <input
                type="checkbox"
                id="remember"
                className="w-4 h-4 rounded bg-[#16191f] border-[#2d3139] text-[#adc6ff] focus:ring-0 focus:ring-offset-0"
              />
              <label htmlFor="remember" className="text-sm text-gray-400">
                {t("common.rememberDevice")}
              </label>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full bg-[#adc6ff] hover:bg-[#97b8ff] text-[#0c0e12] font-bold py-4 rounded-xl transition-all shadow-lg shadow-[#adc6ff]/10 active:scale-[0.99] flex items-center justify-center gap-2 uppercase tracking-widest text-sm"
            >
              {loading ? (
                <Loader2 className="animate-spin" size={20} />
              ) : (
                t("common.login")
              )}
            </button>
          </form>
          )}

          <div className="mt-12 pt-8 border-t border-white/5 flex flex-col items-center">
            <p className="text-gray-400 text-sm mb-10">
              {isDesktopMode
                ? "Don't have an AeroGuard account?"
                : t("auth.noAccount")}{" "}
              <a
                href={getRegistrationPortalUrl()}
                className="font-bold text-white hover:underline ml-1"
              >
                {isDesktopMode
                  ? "Create Account"
                  : t("auth.noAccountCta")}
              </a>
            </p>

            <div className="flex items-center gap-12">
              <div className="flex flex-col items-center gap-1.5 opacity-40 hover:opacity-100 transition-opacity">
                <ShieldCheck size={20} className="text-gray-300" />
                <span className="text-[10px] font-bold uppercase tracking-tighter text-gray-400">
                  {isDesktopMode ? "SECURE NODE" : t("auth.secureInfrastructureNode")}
                </span>
              </div>
              <div className="w-[1px] h-8 bg-white/5"></div>
              <div className="flex flex-col items-center gap-1.5 opacity-40 hover:opacity-100 transition-opacity">
                <Lock size={18} className="text-gray-300" />
                <span className="text-[10px] font-bold uppercase tracking-tighter text-gray-400">
                  {isDesktopMode
                    ? "OS-ENCRYPTED"
                    : "AES-256"}
                </span>
              </div>
            </div>
          </div>
        </div>
      </main>

      {/* Footer */}
      <footer className="border-t border-white/5 px-8 py-6 w-full">
        <div className="max-w-screen-2xl mx-auto flex flex-col md:flex-row justify-between items-center gap-4 text-xs text-gray-500 font-medium">
          <div>
            {isDesktopMode
              ? "© 2027 AeroGuard AI. All rights reserved."
              : t("profile.copyright")}
          </div>
          <div className="flex flex-wrap justify-center gap-6">
            <a
              href="/privacy-policy"
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-white transition-colors"
            >
              {isDesktopMode ? "Privacy Policy" : t("profile.privacyPolicy")}
            </a>
            <a
              href="/terms-of-service"
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-white transition-colors"
            >
              {isDesktopMode
                ? "Terms of Service"
                : t("profile.termsOfService")}
            </a>
            <a
              href="/docs"
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-white transition-colors"
            >
              {isDesktopMode
                ? "Documentation"
                : t("profile.documentation")}
            </a>
            <a
              href="/support"
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-white transition-colors"
            >
              {isDesktopMode ? "Support" : t("profile.support")}
            </a>
            <a
              href="/contact"
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-white transition-colors"
            >
              {isDesktopMode ? "Contact" : t("profile.contact")}
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
};

export default Login;
