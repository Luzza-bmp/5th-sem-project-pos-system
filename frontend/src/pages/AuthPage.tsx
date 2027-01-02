import { zodResolver } from "@hookform/resolvers/zod";
import { KeyRound, MailCheck, Store as StoreIcon, TicketCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { apiFetch, AuthResponse } from "../api/client";
import { useAuth } from "../context/AuthContext";
import {
  THEME_PRESETS,
  applyThemeColor,
  getStoredGuestThemeColor,
  setStoredGuestThemeColor,
} from "../utils/theme";

const loginSchema = z.object({
  email: z.string().email("Enter a valid email"),
  password: z.string().min(1, "Password is required"),
});

const registerSchema = z.object({
  full_name: z.string().min(2, "Full name must be at least 2 characters"),
  email: z.string().email("Enter a valid email"),
  password: z
    .string()
    .min(8, "Password must be at least 8 characters")
    .max(72, "Password must be at most 72 characters")
    .regex(/[A-Z]/, "Password must contain at least one uppercase letter")
    .regex(/[a-z]/, "Password must contain at least one lowercase letter")
    .regex(/[0-9]/, "Password must contain at least one digit"),
});

const storeSchema = z.object({
  name: z.string().min(2, "Store name must be at least 2 characters"),
  business_category: z.string().optional(),
  currency_code: z.string().regex(/^[A-Za-z]{3}$/, "Currency code must be a 3-letter ISO code"),
  address: z.string().optional(),
  phone: z.string().optional(),
  theme_color: z.string().regex(/^#[0-9A-Fa-f]{6}$/),
});

const GOOGLE_CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID as string | undefined;

declare global {
  interface Window {
    google?: {
      accounts?: {
        id?: {
          initialize: (config: {
            client_id: string;
            callback: (response: { credential?: string }) => void;
          }) => void;
          renderButton: (
            parent: HTMLElement,
            options: Record<string, string | number>
          ) => void;
        };
      };
    };
  }
}

export function AuthPage() {
  const { user, applyAuth, refreshSession, logout } = useAuth();
  const [mode, setMode] = useState<"login" | "register" | "verify" | "forgot">("login");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [verifyEmail, setVerifyEmail] = useState("");
  const [verifyOtp, setVerifyOtp] = useState("");
  const [resetEmail, setResetEmail] = useState("");
  const [resetToken, setResetToken] = useState("");
  const [resetNewPassword, setResetNewPassword] = useState("");
  const [inviteToken, setInviteToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [guestTheme, setGuestTheme] = useState<string>(() => getStoredGuestThemeColor());
  const googleBtnRef = useRef<HTMLDivElement | null>(null);

  const loginForm = useForm<z.infer<typeof loginSchema>>({
    resolver: zodResolver(loginSchema),
  });
  const registerForm = useForm<z.infer<typeof registerSchema>>({
    resolver: zodResolver(registerSchema),
  });
  const storeForm = useForm<z.infer<typeof storeSchema>>({
    resolver: zodResolver(storeSchema),
    defaultValues: {
      theme_color: getStoredGuestThemeColor(),
      currency_code: "NPR",
      business_category: "Retail & Grocery",
    },
  });

  const watchedThemeColor = storeForm.watch("theme_color");

  useEffect(() => {
    if (user && watchedThemeColor) {
      applyThemeColor(watchedThemeColor);
    }
  }, [user, watchedThemeColor]);

  useEffect(() => {
    if (!GOOGLE_CLIENT_ID || user || mode === "verify" || !googleBtnRef.current) {
      return;
    }

    const initGoogle = () => {
      if (!window.google?.accounts?.id || !googleBtnRef.current) return;
      window.google.accounts.id.initialize({
        client_id: GOOGLE_CLIENT_ID,
        callback: async (response) => {
          if (!response.credential) {
            setError("Google sign-in did not return a credential.");
            return;
          }
          setError(null);
          setNotice(null);
          setBusy(true);
          try {
            const res = await apiFetch<AuthResponse>("/auth/google", {
              method: "POST",
              body: JSON.stringify({ credential: response.credential }),
            });
            applyAuth(res);
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        },
      });
      googleBtnRef.current.innerHTML = "";
      window.google.accounts.id.renderButton(googleBtnRef.current, {
        theme: "outline",
        size: "large",
        width: 364,
        text: "continue_with",
      });
    };

    if (window.google?.accounts?.id) {
      initGoogle();
      return;
    }

    const existing = document.querySelector<HTMLScriptElement>(
      'script[src="https://accounts.google.com/gsi/client"]'
    );
    if (existing) {
      existing.addEventListener("load", initGoogle);
      return () => existing.removeEventListener("load", initGoogle);
    }

    const script = document.createElement("script");
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.defer = true;
    script.addEventListener("load", initGoogle);
    document.head.appendChild(script);
    return () => script.removeEventListener("load", initGoogle);
  }, [user, mode, applyAuth]);

  const handleSelectTheme = (color: string) => {
    setGuestTheme(color);
    setStoredGuestThemeColor(color);
    applyThemeColor(color);
    storeForm.setValue("theme_color", color);
  };

  const switchMainMode = (next: "login" | "register") => {
    setMode(next);
    setError(null);
    setNotice(null);
  };

  const handleLogin = async (values: z.infer<typeof loginSchema>) => {
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await apiFetch<AuthResponse>("/auth/login", {
        method: "POST",
        body: JSON.stringify(values),
      });
      applyAuth(res);
    } catch (e) {
      const msg = (e as Error).message;
      setError(msg);
      if (msg.toLowerCase().includes("not verified")) {
        setVerifyEmail(values.email);
      }
    } finally {
      setBusy(false);
    }
  };

  const handleRegister = async (values: z.infer<typeof registerSchema>) => {
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await apiFetch<AuthResponse>("/auth/register", {
        method: "POST",
        body: JSON.stringify(values),
      });
      if (res.user?.is_verified) {
        applyAuth(res);
      } else {
        setVerifyEmail(res.user?.email ?? values.email);
        setVerifyOtp("");
        setNotice(res.message || "Account created. Enter the 6-digit OTP sent to your email.");
        setMode("verify");
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleVerifyEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!verifyEmail.trim() || !verifyOtp.trim()) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await apiFetch<{ message: string }>("/auth/verify-email", {
        method: "POST",
        body: JSON.stringify({ email: verifyEmail.trim(), otp: verifyOtp.trim() }),
      });
      setVerifyOtp("");
      setNotice(res.message || "Email verified successfully. You can now sign in.");
      loginForm.setValue("email", verifyEmail.trim());
      setMode("login");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleResendVerification = async () => {
    if (!verifyEmail.trim()) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await apiFetch<{ message: string }>("/auth/resend-verification", {
        method: "POST",
        body: JSON.stringify({ email: verifyEmail.trim() }),
      });
      setNotice(res.message);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleForgotPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!resetEmail.trim()) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await apiFetch<{ message: string }>("/auth/forgot-password", {
        method: "POST",
        body: JSON.stringify({ email: resetEmail.trim() }),
      });
      setNotice(res.message);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleResetPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await apiFetch<{ message: string }>("/auth/reset-password", {
        method: "POST",
        body: JSON.stringify({
          token: resetToken.trim(),
          new_password: resetNewPassword,
        }),
      });
      setResetToken("");
      setResetNewPassword("");
      setNotice(res.message);
      setMode("login");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleCreateStore = async (values: z.infer<typeof storeSchema>) => {
    setError(null);
    setBusy(true);
    try {
      await apiFetch("/stores", {
        method: "POST",
        body: JSON.stringify({ ...values, setup_completed: true }),
      });
      await refreshSession();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleAcceptInvite = async () => {
    if (!inviteToken.trim()) return;
    setError(null);
    setBusy(true);
    try {
      await apiFetch("/stores/invites/accept", {
        method: "POST",
        body: JSON.stringify({ token: inviteToken.trim() }),
      });
      await refreshSession();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  // Logged-in user with no stores yet -> Store onboarding
  if (user) {
    return (
      <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 20 }}>
        <div className="card" style={{ maxWidth: 480, width: "100%", padding: 28 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 18 }}>
            <div>
              <h2 style={{ margin: 0 }}>Welcome, {user.full_name}</h2>
              <p style={{ margin: "4px 0 0", color: "var(--text-muted)", fontSize: 14 }}>
                Open your first shop or join an existing store via invite token.
              </p>
            </div>
            <button className="btn btn-secondary" onClick={logout}>
              Sign out
            </button>
          </div>

          {error && (
            <div className="badge badge-danger" style={{ width: "100%", padding: "10px 12px", borderRadius: 10, marginBottom: 14 }}>
              {error}
            </div>
          )}

          <form onSubmit={storeForm.handleSubmit(handleCreateStore)} style={{ display: "grid", gap: 12 }}>
            <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 6 }}>
              <StoreIcon size={16} /> Store Workspace Setup
            </div>
            <div>
              <input className="input" placeholder="Store name (e.g., Pasaley Kirana)" {...storeForm.register("name")} />
              {storeForm.formState.errors.name && (
                <small style={{ color: "var(--danger)" }}>{storeForm.formState.errors.name.message}</small>
              )}
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 110px", gap: 10 }}>
              <input className="input" placeholder="Business Category (e.g., Retail)" {...storeForm.register("business_category")} />
              <select className="select" {...storeForm.register("currency_code")}>
                <option value="NPR">NPR</option>
                <option value="USD">USD</option>
                <option value="INR">INR</option>
              </select>
            </div>
            <input className="input" placeholder="Address (optional)" {...storeForm.register("address")} />
            <div style={{ display: "grid", gridTemplateColumns: "1fr 120px", gap: 10 }}>
              <input className="input" placeholder="Phone (optional)" {...storeForm.register("phone")} />
              <select className="select" aria-label="Store theme color" {...storeForm.register("theme_color")}>
                {THEME_PRESETS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy}>
              Create Store & Start POS
            </button>
          </form>

          <hr style={{ margin: "20px 0", border: "none", borderTop: "1px solid var(--border)" }} />

          <div style={{ display: "grid", gap: 10 }}>
            <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 6 }}>
              <TicketCheck size={16} /> Have a Staff Invite Token?
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <input
                className="input"
                placeholder="Paste invite token..."
                value={inviteToken}
                onChange={(e) => setInviteToken(e.target.value)}
              />
              <button className="btn btn-secondary" onClick={handleAcceptInvite} disabled={busy}>
                Join
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 20 }}>
      <div className="card" style={{ maxWidth: 420, width: "100%", padding: 28 }}>
        <div className="brand" style={{ padding: "0 0 12px" }}>
          <div className="brand-mark">P</div>
          <div>
            <div style={{ fontWeight: 800, fontSize: 18 }}>Pasaley POS</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              Multi-tenant Cloud POS & AI Restocking
            </div>
          </div>
        </div>

        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            paddingBottom: 14,
            marginBottom: 14,
            borderBottom: "1px solid var(--border)",
          }}
        >
          <span style={{ fontSize: 12, fontWeight: 600, color: "var(--text-muted)" }}>Theme</span>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            {THEME_PRESETS.map((p) => (
              <button
                key={p.value}
                type="button"
                aria-label={`Theme ${p.label}`}
                aria-pressed={guestTheme === p.value}
                onClick={() => handleSelectTheme(p.value)}
                style={{
                  width: 22,
                  height: 22,
                  borderRadius: "50%",
                  background: p.value,
                  border: guestTheme === p.value ? "2px solid #18181b" : "2px solid #fff",
                  boxShadow: "0 0 0 1px var(--border)",
                  cursor: "pointer",
                  padding: 0,
                }}
              />
            ))}
            <input
              type="color"
              aria-label="Custom theme color"
              value={guestTheme}
              onChange={(e) => handleSelectTheme(e.target.value)}
              style={{ width: 28, height: 22, border: "none", background: "transparent", cursor: "pointer", padding: 0 }}
            />
          </div>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginBottom: 18 }}>
          <button
            className={`btn ${mode === "login" ? "btn-primary" : "btn-secondary"}`}
            onClick={() => switchMainMode("login")}
          >
            Sign In
          </button>
          <button
            className={`btn ${mode === "register" ? "btn-primary" : "btn-secondary"}`}
            onClick={() => switchMainMode("register")}
          >
            Create Account
          </button>
        </div>

        {notice && (
          <div className="badge badge-success" style={{ width: "100%", padding: "10px 12px", borderRadius: 10, marginBottom: 14 }}>
            {notice}
          </div>
        )}

        {error && (
          <div className="badge badge-danger" style={{ width: "100%", padding: "10px 12px", borderRadius: 10, marginBottom: 14 }}>
            <div>{error}</div>
            {error.toLowerCase().includes("not verified") && verifyEmail && (
              <button
                type="button"
                className="btn btn-secondary"
                style={{ marginTop: 8, padding: "4px 10px", fontSize: 12 }}
                onClick={() => {
                  setError(null);
                  setMode("verify");
                }}
              >
                Verify Email Now
              </button>
            )}
          </div>
        )}

        {mode === "verify" ? (
          <form onSubmit={handleVerifyEmail} style={{ display: "grid", gap: 12 }}>
            <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 6 }}>
              <MailCheck size={16} /> Verify Your Email
            </div>
            <div>
              <label style={{ fontSize: 13, fontWeight: 600 }}>Email</label>
              <input
                className="input"
                type="email"
                value={verifyEmail}
                onChange={(e) => setVerifyEmail(e.target.value)}
                placeholder="you@gmail.com"
              />
            </div>
            <div>
              <label style={{ fontSize: 13, fontWeight: 600 }}>Verification OTP (6-digit code)</label>
              <input
                className="input"
                inputMode="numeric"
                maxLength={6}
                value={verifyOtp}
                onChange={(e) => setVerifyOtp(e.target.value.replace(/\D/g, ""))}
                placeholder="Enter 6-digit OTP"
              />
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy || verifyOtp.length !== 6}>
              {busy ? "Verifying..." : "Verify Email"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy || !verifyEmail.trim()}
              onClick={handleResendVerification}
            >
              Resend OTP
            </button>
          </form>
        ) : mode === "forgot" ? (
          <div style={{ display: "grid", gap: 14 }}>
            <form onSubmit={handleForgotPassword} style={{ display: "grid", gap: 10 }}>
              <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 6 }}>
                <KeyRound size={16} /> Reset Password
              </div>
              <input
                className="input"
                type="email"
                placeholder="Enter your account email"
                value={resetEmail}
                onChange={(e) => setResetEmail(e.target.value)}
                required
              />
              <button className="btn btn-secondary" type="submit" disabled={busy}>
                Send Reset Token
              </button>
            </form>

            <form onSubmit={handleResetPassword} style={{ display: "grid", gap: 10 }}>
              <input
                className="input"
                placeholder="Paste reset token..."
                value={resetToken}
                onChange={(e) => setResetToken(e.target.value)}
                required
              />
              <input
                className="input"
                type="password"
                placeholder="New password (8+ chars, upper/lower/digit)"
                value={resetNewPassword}
                onChange={(e) => setResetNewPassword(e.target.value)}
                required
              />
              <button className="btn btn-primary" type="submit" disabled={busy}>
                Reset Password
              </button>
            </form>
          </div>
        ) : mode === "login" ? (
          <form onSubmit={loginForm.handleSubmit(handleLogin)} style={{ display: "grid", gap: 12 }}>
            <div>
              <label style={{ fontSize: 13, fontWeight: 600 }}>Email</label>
              <input className="input" type="email" placeholder="you@gmail.com" {...loginForm.register("email")} />
              {loginForm.formState.errors.email && (
                <small style={{ color: "var(--danger)" }}>{loginForm.formState.errors.email.message}</small>
              )}
            </div>
            <div>
              <label style={{ fontSize: 13, fontWeight: 600 }}>Password</label>
              <input className="input" type="password" placeholder="••••••••" {...loginForm.register("password")} />
              {loginForm.formState.errors.password && (
                <small style={{ color: "var(--danger)" }}>{loginForm.formState.errors.password.message}</small>
              )}
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy}>
              {busy ? "Signing in..." : "Sign In"}
            </button>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }}>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ padding: "5px 10px", fontSize: 12 }}
                onClick={() => {
                  setError(null);
                  setNotice(null);
                  setMode("verify");
                }}
              >
                Verify Email
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ padding: "5px 10px", fontSize: 12 }}
                onClick={() => {
                  setError(null);
                  setNotice(null);
                  setMode("forgot");
                }}
              >
                Forgot password?
              </button>
            </div>
          </form>
        ) : (
          <form onSubmit={registerForm.handleSubmit(handleRegister)} style={{ display: "grid", gap: 12 }}>
            <div>
              <label style={{ fontSize: 13, fontWeight: 600 }}>Full Name</label>
              <input className="input" placeholder="" {...registerForm.register("full_name")} />
              {registerForm.formState.errors.full_name && (
                <small style={{ color: "var(--danger)" }}>{registerForm.formState.errors.full_name.message}</small>
              )}
            </div>
            <div>
              <label style={{ fontSize: 13, fontWeight: 600 }}>Email</label>
              <input className="input" type="email" placeholder="you@gmail.com" {...registerForm.register("email")} />
              {registerForm.formState.errors.email && (
                <small style={{ color: "var(--danger)" }}>{registerForm.formState.errors.email.message}</small>
              )}
            </div>
            <div>
              <label style={{ fontSize: 13, fontWeight: 600 }}>Password</label>
              <input className="input" type="password" placeholder="••••••••" {...registerForm.register("password")} />
              <small style={{ display: "block", color: "var(--text-muted)", marginTop: 4 }}>
                8–72 chars with uppercase, lowercase, and a number.
              </small>
              {registerForm.formState.errors.password && (
                <small style={{ color: "var(--danger)" }}>{registerForm.formState.errors.password.message}</small>
              )}
            </div>
            <button className="btn btn-primary" type="submit" disabled={busy}>
              {busy ? "Creating account..." : "Create Account"}
            </button>
          </form>
        )}

        {mode !== "verify" && (
          <div style={{ marginTop: 16, display: "grid", gap: 12 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10, color: "var(--text-muted)", fontSize: 12 }}>
              <span style={{ flex: 1, height: 1, background: "var(--border)" }} />
              <span>or</span>
              <span style={{ flex: 1, height: 1, background: "var(--border)" }} />
            </div>
            {GOOGLE_CLIENT_ID ? (
              <div ref={googleBtnRef} style={{ display: "flex", justifyContent: "center" }} />
            ) : (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy}
                onClick={() =>
                  setError(
                    "Google Sign-In is not configured yet. Add VITE_GOOGLE_CLIENT_ID in frontend/.env and GOOGLE_CLIENT_ID in backend/.env."
                  )
                }
              >
                Continue with Google
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
