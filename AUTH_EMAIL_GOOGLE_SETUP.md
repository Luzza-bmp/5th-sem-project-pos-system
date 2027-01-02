# Email (SMTP) & Google Sign-In Setup Guide (Pasaley POS)

This guide explains how to set up **real-time email verification (OTP)** using SMTP and **"Continue with Google" (Google OAuth)** on your local machine.

> **Important:** Never commit `backend/.env` or `frontend/.env` to GitHub. Every developer should configure their own local credentials.

---

## Table of Contents

1. [Part 1: Email (SMTP) Setup for OTP & Password Reset](#part-1-email-smtp-setup-for-otp--password-reset)
2. [Part 2: Google Sign-In (Google OAuth) Setup](#part-2-google-sign-in-google-oauth-setup)
3. [Part 3: Restart & Test](#part-3-restart--test)
4. [Troubleshooting](#troubleshooting)

---

## Part 1: Email (SMTP) Setup for OTP & Password Reset

When a user signs up or clicks **Forgot password?**, the backend sends a **6-digit OTP** or **password reset token** using the SMTP settings in `backend/.env` (`backend/app/email.py`).

### Step 1: Get a Gmail App Password
Google does **not** allow your normal Gmail password in SMTP apps. You need a 16-character **App Password**:

1. Open your sender Gmail account's security settings and turn on **2-Step Verification**.
2. Go to **App Passwords**: <https://myaccount.google.com/apppasswords>.
3. Enter a name (for example, `Pasaley POS`) and click **Create**.
4. Copy the **16-character App Password** and remove any spaces.

### Step 2: Add SMTP settings to `backend/.env`

**Option A — Port `587` (STARTTLS, recommended):**
```ini
# Email Verification & Password Reset
EMAIL_VERIFY_EXPIRE_MINUTES=60
PASSWORD_RESET_EXPIRE_MINUTES=30
APP_BASE_URL=http://127.0.0.1:8000

SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your.sender.email@gmail.com
SMTP_PASSWORD=your16charapppassword
SMTP_FROM_EMAIL=your.sender.email@gmail.com
SMTP_USE_TLS=true
```

**Option B — Port `465` (SSL):**
```ini
SMTP_HOST=smtp.gmail.com
SMTP_PORT=465
SMTP_USER=your.sender.email@gmail.com
SMTP_PASSWORD=your16charapppassword
SMTP_FROM_EMAIL=your.sender.email@gmail.com
SMTP_USE_TLS=false
```

> **Using another email provider?** Pasaley works with any standard SMTP provider (such as **Brevo** `smtp-relay.brevo.com` on port `587` or **Mailtrap**). Just replace `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, and `SMTP_FROM_EMAIL` with your provider's credentials.

---

## Part 2: Google Sign-In (Google OAuth) Setup

Google Sign-In lets users click **Continue with Google** on the login page. Users who sign in with Google are automatically verified (`is_verified = true`).

> **Note:** `frontend/.env` is **optional** — you only need it if you want **Continue with Google** to work. You only need the **Google Client ID** (you do **not** need a Client Secret for this setup).

### Step 1: Create a Google OAuth Client ID
1. Go to [Google Cloud Console](https://console.cloud.google.com/) and select or create a project.
2. Open **APIs & Services -> OAuth consent screen** (configure it as **External** for testing and add test users if required).
3. Open **APIs & Services -> Credentials -> Create Credentials -> OAuth client ID**.
4. Choose **Web application** as the application type.
5. Under **Authorized JavaScript origins**, add:
   - `http://localhost:5173`
   - `http://127.0.0.1:5173`
6. Click **Create** and copy your **Client ID** (it looks like `1234567890-xxxxx.apps.googleusercontent.com`).

### Step 2: Add the Client ID to `backend/.env`
```ini
# Google OAuth 2.0
GOOGLE_CLIENT_ID=your-google-client-id.apps.googleusercontent.com
```

### Step 3: Create/Update `frontend/.env`
Create a file named `.env` inside the `frontend/` folder (`frontend/.env`) and add the **exact same Client ID**:
```ini
# Google OAuth 2.0 (same Client ID as backend)
VITE_GOOGLE_CLIENT_ID=your-google-client-id.apps.googleusercontent.com
```

> **Security Rule:** Never put any secret keys (`SMTP_PASSWORD`, `JWT_SECRET_KEY`, `KHALTI_SECRET_KEY`, etc.) inside `frontend/.env`.

---

## Part 3: Restart & Test

After saving `backend/.env` and `frontend/.env`, restart both servers so they reload the new environment variables:

```powershell
# Terminal 1 (Backend)
.\start_backend.ps1
```

```powershell
# Terminal 2 (Frontend)
.\start_frontend.ps1
```

- **Test Email OTP:** Open <http://localhost:5173>, click **Create Account**, and check the recipient's inbox for the 6-digit OTP.
- **Test Google Sign-In:** Click the **Continue with Google** button on the login screen.

---

## Troubleshooting

| Error / Symptom | Cause | Fix |
| :--- | :--- | :--- |
| **`SMTP email delivery is not configured on the server.` (HTTP 503)** | `SMTP_HOST`, `SMTP_USER`, or `SMTP_PASSWORD` is empty in `backend/.env`, or the backend was not restarted. | Fill all three fields in `backend/.env`, save the file, and restart `.\start_backend.ps1`. |
| **`Failed to send verification email. Please check SMTP configuration.` (HTTP 502)** | Wrong `SMTP_USER` / `SMTP_PASSWORD`, regular Gmail password used instead of an App Password, or network/antivirus blocking SMTP `AUTH`. | Use a 16-character Gmail **App Password** (no spaces), verify `SMTP_PORT=587` with `SMTP_USE_TLS=true`, or test on another network / free SMTP relay like Brevo. |
| **Google shows `"We couldn't verify it's you"` when creating App Password** | Google doesn't trust the current browser/device session for security changes. | Sign in from a trusted phone/browser on your home Wi-Fi, use another Gmail account, or use a free SMTP relay (e.g., Brevo). |
| **Clicking `Continue with Google` says it is not configured yet** | `VITE_GOOGLE_CLIENT_ID` is missing in `frontend/.env` or frontend was not restarted. | Add `VITE_GOOGLE_CLIENT_ID=...` to `frontend/.env` and restart `.\start_frontend.ps1`. |
| **`Google token audience mismatch.` (HTTP 401)** | `GOOGLE_CLIENT_ID` in `backend/.env` does not match `VITE_GOOGLE_CLIENT_ID` in `frontend/.env`. | Make sure both `.env` files use the exact same Client ID. |
