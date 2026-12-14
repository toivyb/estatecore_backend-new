// mobile/api/AuthService.js
// Auth against POST /auth/login, /auth/refresh, /auth/logout

import AsyncStorage from '@react-native-async-storage/async-storage';

// API base URL comes from the build environment (Expo inlines EXPO_PUBLIC_* at build time):
//   EXPO_PUBLIC_API_URL=https://api.yourdomain.com npx expo start
// There is deliberately no default: a missing URL is a loud error, not a request to a made-up host.
let _base = (process.env.EXPO_PUBLIC_API_URL || '').replace(/\/+$/, '');
// Browser build opened from another device: "localhost" would mean that device, so use the host the page came from.
if (typeof window !== 'undefined' && window.location && window.location.hostname) {
  const isLocalUrl = !_base || /\/\/(localhost|127\.0\.0\.1)(:|\/|$)/.test(_base);
  // Same address as the page, path /api: the app server forwards it to the backend (see metro.config.js),
  // so a phone only needs the app port to be reachable.
  if (isLocalUrl) _base = `${window.location.origin}/api`;
}
const BASE_URL   = _base;
const PROJECT_ID = 'a0657e1e-6e40-471f-a6cb-d5facefda687';

class AuthService {
  // ── Token storage ───────────────────────────────────────────
  async saveToken(token) {
    await AsyncStorage.setItem('auth_token', token);
  }

  async saveRefreshToken(token) {
    if (token) await AsyncStorage.setItem('refresh_token', token);
  }

  async getRefreshToken() {
    return AsyncStorage.getItem('refresh_token');
  }

  assertConfigured() {
    if (!BASE_URL) {
      throw new Error('App is not configured: set EXPO_PUBLIC_API_URL to your backend URL and rebuild.');
    }
  }

  // Exchange the refresh token for a new pair. Concurrent callers share one in-flight refresh
  // (refresh tokens rotate, so a second parallel refresh would be rejected as reuse).
  async refresh() {
    if (this._refreshing) return this._refreshing;
    this._refreshing = (async () => {
      const rt = await this.getRefreshToken();
      if (!rt) throw new Error('SESSION_EXPIRED');
      const res = await fetch(`${BASE_URL}/auth/refresh`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${rt}`, 'X-Project-ID': PROJECT_ID },
      });
      if (!res.ok) {
        await this.clearAll();
        throw new Error('SESSION_EXPIRED');
      }
      const data = await res.json();
      await this.saveToken(data.access_token);
      await this.saveRefreshToken(data.refresh_token);
      return data.access_token;
    })();
    try {
      return await this._refreshing;
    } finally {
      this._refreshing = null;
    }
  }

  async getToken() {
    return AsyncStorage.getItem('auth_token');
  }

  async saveUser(user) {
    await AsyncStorage.setItem('auth_user', JSON.stringify(user));
  }

  async getUser() {
    const u = await AsyncStorage.getItem('auth_user');
    return u ? JSON.parse(u) : null;
  }

  async clearAll() {
    await AsyncStorage.multiRemove(['auth_token', 'refresh_token', 'auth_user']);
  }

  // ── JWT decode / expiry ─────────────────────────────────────
  decodeToken(token) {
    try {
      return JSON.parse(atob(token.split('.')[1]));
    } catch {
      return null;
    }
  }

  isExpired(token) {
    const decoded = this.decodeToken(token);
    if (!decoded?.exp) return true;
    // 60-second buffer before actual expiry
    return decoded.exp * 1000 < Date.now() + 60_000;
  }

  // ── Login ───────────────────────────────────────────────────
  // Your backend: POST /auth/login → { token: "..." }
  async login(email, password) {
    this.assertConfigured();
    const res = await fetch(`${BASE_URL}/auth/login`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Project-ID': PROJECT_ID,
      },
      body: JSON.stringify({ email, password }),
    });

    if (!res.ok) {
      const raw = await res.text().catch(() => '');
      let err = {};
      try { err = JSON.parse(raw); } catch { /* not JSON: show what came back */ }
      const hint = raw && !err.error && !err.msg ? ` — ${raw.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 120)}` : '';
      throw new Error(err.error || err.msg || `Login failed (HTTP ${res.status})${hint}`);
    }

    const data = await res.json();
    // Backend returns { access_token, token (alias), user }
    const token = data.access_token || data.token;
    await this.saveToken(token);
    await this.saveRefreshToken(data.refresh_token);

    // Backend now returns user inline; fall back to fetchMe if absent
    const user = data.user || await this.fetchMe(token);
    await this.saveUser(user);

    return { token, user };
  }

  // ── Fetch current user ──────────────────────────────────────
  // Your backend: GET /me → { id, name, email, role }
  async fetchMe(token) {
    const res = await fetch(`${BASE_URL}/auth/me`, {
      headers: {
        'Authorization': `Bearer ${token}`,
        'X-Project-ID':  PROJECT_ID,
      },
    });
    if (!res.ok) throw new Error('Failed to fetch user profile');
    return res.json();
  }

  // Sends a password-reset email (the server always answers the same, whether or not the email exists)
  async forgotPassword(email) {
    this.assertConfigured();
    const res = await fetch(`${BASE_URL}/auth/forgot-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Project-ID': PROJECT_ID },
      body: JSON.stringify({ email }),
    });
    if (!res.ok) throw new Error('Could not send the reset email. Try again later.');
  }

  // Which sign-in options the server offers (e.g. the Google OAuth client ID)
  async authConfig() {
    this.assertConfigured();
    const res = await fetch(`${BASE_URL}/auth/config`, { headers: { 'X-Project-ID': PROJECT_ID } });
    if (!res.ok) return {};
    return res.json().catch(() => ({}));
  }

  // New client signs up (public; only when sign-up is switched on). Logs the new owner in.
  async signupPlans() {
    this.assertConfigured();
    const res = await fetch(`${BASE_URL}/signup/plans`, { headers: { 'X-Project-ID': PROJECT_ID } });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Couldn't load the plans (HTTP ${res.status})`);
    return data;
  }

  // The link in the sign-up email (public)
  async verifyEmail(token) {
    this.assertConfigured();
    const res = await fetch(`${BASE_URL}/signup/verify`, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-ID': PROJECT_ID }, body: JSON.stringify({ token }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Couldn't confirm (HTTP ${res.status})`);
    return data;
  }

  async signup(body) {
    this.assertConfigured();
    const res = await fetch(`${BASE_URL}/signup`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Project-ID': PROJECT_ID },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (res.status === 429) throw new Error('Too many sign-ups from this connection. Try again later.');
    if (!res.ok) throw new Error(data.error || data.msg || `Sign-up failed (HTTP ${res.status})`);
    const token = data.access_token || data.token;
    await this.saveToken(token);
    await this.saveRefreshToken(data.refresh_token);
    await this.saveUser(data.user);
    return { token, user: data.user };
  }

  // Sign in with the ID token Google's button gave the browser
  async loginWithGoogle(credential) {
    this.assertConfigured();
    const res = await fetch(`${BASE_URL}/auth/google`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Project-ID': PROJECT_ID },
      body: JSON.stringify({ credential }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || data.msg || `Google sign-in failed (HTTP ${res.status})`);
    const token = data.access_token || data.token;
    await this.saveToken(token);
    await this.saveRefreshToken(data.refresh_token);
    const user = data.user || await this.fetchMe(token);
    await this.saveUser(user);
    return { token, user };
  }

  // Sets a new password from the link in the reset email (token is in the link)
  async resetPassword(token, newPassword) {
    this.assertConfigured();
    const res = await fetch(`${BASE_URL}/auth/reset-password`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Project-ID': PROJECT_ID },
      body: JSON.stringify({ token, new_password: newPassword }),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.error || 'Could not set the new password');
    return body;
  }

  // ── Get valid token (checks expiry) ─────────────────────────
  async getValidToken() {
    const token = await this.getToken();
    if (!token) throw new Error('NOT_AUTHENTICATED');
    // Access tokens are short-lived; renew silently with the refresh token when (nearly) expired.
    if (this.isExpired(token)) return this.refresh();
    return token;
  }

  // ── Logout ──────────────────────────────────────────────────
  async logout() {
    try {  // best effort: revoke server-side so a stolen token stops working
      const token = await this.getToken();
      const refresh_token = await this.getRefreshToken();
      if (token && BASE_URL) {
        await fetch(`${BASE_URL}/auth/logout`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', 'X-Project-ID': PROJECT_ID },
          body: JSON.stringify({ refresh_token }),
        });
      }
    } catch { /* offline logout still clears the device */ }
    await this.clearAll();
  }

  // ── Check if logged in (for app startup) ───────────────────
  async isAuthenticated() {
    try {
      await this.getValidToken();
      return true;
    } catch {
      return false;
    }
  }
}

export const authService = new AuthService();
export { BASE_URL, PROJECT_ID };
