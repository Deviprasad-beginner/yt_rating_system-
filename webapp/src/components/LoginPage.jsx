import React, { useState } from "react";
import {
  CheckCircle2,
  Download,
  Lock,
  Mail,
  Puzzle,
  RefreshCw,
  User,
} from "lucide-react";
import {
  createUserWithEmailAndPassword,
  signInWithEmailAndPassword,
  signInWithPopup,
  updateProfile,
} from "firebase/auth";
import { auth, googleProvider } from "../firebase";
import {
  EXTENSION_ZIP_URL,
  EXTENSION_API_DOWNLOAD_URL,
} from "../utils/extensionBridge";

function formatFirebaseError(err) {
  const code = err?.code || "";
  if (code === "auth/invalid-credential" || code === "auth/wrong-password") {
    return "Invalid email or password.";
  }
  if (code === "auth/user-not-found") {
    return "No account found with this email.";
  }
  if (code === "auth/email-already-in-use") {
    return "An account with this email already exists.";
  }
  if (code === "auth/weak-password") {
    return "Password should be at least 6 characters.";
  }
  if (code === "auth/popup-closed-by-user") {
    return "Sign-in popup was closed.";
  }
  return err?.message || "Authentication failed.";
}

export default function LoginPage({ extensionStatus, onRecheckExtension }) {
  const [mode, setMode] = useState("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setIsSubmitting(true);

    try {
      if (mode === "login") {
        await signInWithEmailAndPassword(auth, email.trim(), password);
      } else {
        const cred = await createUserWithEmailAndPassword(
          auth,
          email.trim(),
          password
        );
        if (name.trim()) {
          await updateProfile(cred.user, { displayName: name.trim() });
        }
      }
    } catch (err) {
      setError(formatFirebaseError(err));
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleGoogleSignIn = async () => {
    setError("");
    setIsSubmitting(true);
    try {
      await signInWithPopup(auth, googleProvider);
    } catch (err) {
      setError(formatFirebaseError(err));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <div className="auth-header">
          <div className="brand-pill">YT Rating System</div>
          <h1>{mode === "login" ? "Welcome back" : "Create your account"}</h1>
          <p>
            Sign in to search and rank YouTube videos by spoken transcript depth,
            density, and actionability.
          </p>
        </div>

        <button
          type="button"
          className="btn-primary"
          style={{ width: "100%", marginBottom: "1rem" }}
          onClick={handleGoogleSignIn}
          disabled={isSubmitting}
        >
          {isSubmitting ? "Signing in..." : "Continue with Google"}
        </button>

        <div
          style={{
            textAlign: "center",
            fontSize: "0.78rem",
            color: "var(--text-muted)",
            marginBottom: "1rem",
          }}
        >
          or use email &amp; password
        </div>

        <div className="auth-tabs" role="tablist">
          <button
            type="button"
            className={`auth-tab ${mode === "login" ? "active" : ""}`}
            onClick={() => {
              setMode("login");
              setError("");
            }}
          >
            Sign In
          </button>
          <button
            type="button"
            className={`auth-tab ${mode === "register" ? "active" : ""}`}
            onClick={() => {
              setMode("register");
              setError("");
            }}
          >
            Create Account
          </button>
        </div>

        <form className="auth-form" onSubmit={handleSubmit}>
          {mode === "register" && (
            <label className="input-group">
              <span>Full Name</span>
              <div className="input-wrap">
                <User className="input-icon" />
                <input
                  type="text"
                  placeholder="Alex Rivera"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  required
                  minLength={2}
                />
              </div>
            </label>
          )}

          <label className="input-group">
            <span>Email Address</span>
            <div className="input-wrap">
              <Mail className="input-icon" />
              <input
                type="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
          </label>

          <label className="input-group">
            <span>Password</span>
            <div className="input-wrap">
              <Lock className="input-icon" />
              <input
                type="password"
                placeholder="At least 6 characters"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                minLength={6}
              />
            </div>
          </label>

          {error && <div className="auth-error">{error}</div>}

          <button type="submit" className="btn-primary" disabled={isSubmitting}>
            {isSubmitting
              ? "Please wait..."
              : mode === "login"
              ? "Sign In"
              : "Create Account"}
          </button>
        </form>

        <div className="extension-box">
          <div className="extension-box-header">
            <div className="extension-title">
              <Puzzle size={18} />
              <span>Nocturne Chrome Extension</span>
            </div>
            <span
              className={`ext-badge ${
                extensionStatus.connected ? "connected" : "disconnected"
              }`}
            >
              {extensionStatus.connected ? (
                <>
                  <CheckCircle2 size={13} /> Connected v{extensionStatus.version}
                </>
              ) : (
                "Not detected"
              )}
            </span>
          </div>

          <p className="extension-desc">
            Required to extract live YouTube transcripts directly from your
            browser without triggering rate limits.
          </p>

          <div className="extension-actions">
            <a
              href={EXTENSION_ZIP_URL}
              download="nocturne-extension.zip"
              className="btn-extension"
            >
              <Download size={16} />
              Download Extension (.zip)
            </a>
            <button
              type="button"
              className="btn-recheck"
              onClick={onRecheckExtension}
              title="Re-check if extension is installed"
            >
              <RefreshCw size={15} />
              Check
            </button>
          </div>

          <div className="extension-steps">
            1. Unzip the file &rarr; open <code>chrome://extensions</code>{" "}
            &rarr; enable <strong>Developer mode</strong> &rarr; click{" "}
            <strong>Load unpacked</strong>.{" "}
            <a
              href={EXTENSION_API_DOWNLOAD_URL}
              download="nocturne-extension.zip"
              className="alt-ext-link"
            >
              Mirror via API
            </a>
          </div>
        </div>
      </div>
    </div>
  );
}
