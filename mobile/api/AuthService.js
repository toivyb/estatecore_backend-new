// mobile/api/AuthService.js
// Wired to your actual backend: POST /auth/login → { token }

import AsyncStorage from '@react-native-async-storage/async-storage';

const BASE_URL   = 'https://your-backend-api.com'; // ← replace with your deployed URL
const PROJECT_ID = 'a0657e1e-6e40-471f-a6cb-d5facefda687';

class AuthService {
  // ── Token storage ───────────────────────────────────────────
  async saveToken(token) {
    await AsyncStorage.setItem('auth_token', token);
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
    await AsyncStorage.multiRemove(['auth_token', 'auth_user']);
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
    const res = await fetch(`${BASE_URL}/auth/login`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Project-ID': PROJECT_ID,
      },
      body: JSON.stringify({ email, password }),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error || err.msg || 'Login failed');
    }

    const data = await res.json();
    // Backend returns { access_token, token (alias), user }
    const token = data.access_token || data.token;
    await this.saveToken(token);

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

  // ── Get valid token (checks expiry) ─────────────────────────
  async getValidToken() {
    const token = await this.getToken();
    if (!token) throw new Error('NOT_AUTHENTICATED');
    // Your backend issues 24h tokens — check if still valid
    if (this.isExpired(token)) {
      await this.clearAll();
      throw new Error('SESSION_EXPIRED');
    }
    return token;
  }

  // ── Logout ──────────────────────────────────────────────────
  async logout() {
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
