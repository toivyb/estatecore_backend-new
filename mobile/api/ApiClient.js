// mobile/api/ApiClient.js
// Base HTTP client — auto-injects JWT + Project ID on every request

import { authService, BASE_URL, PROJECT_ID } from './AuthService';

class ApiClient {
  async _send(method, endpoint, body, token) {
    return fetch(`${BASE_URL}${endpoint}`, {
      method,
      headers: {
        'Content-Type':  'application/json',
        'Authorization': `Bearer ${token}`,
        'X-Project-ID':  PROJECT_ID,
      },
      ...(body && { body: JSON.stringify(body) }),
    });
  }

  async request(method, endpoint, body = null) {
    authService.assertConfigured();
    let token = await authService.getValidToken();
    let res = await this._send(method, endpoint, body, token);

    // Token rejected (revoked / clock skew): refresh once and retry, then give up.
    if (res.status === 401) {
      try {
        token = await authService.refresh();
      } catch {
        await authService.clearAll();
        throw new Error('SESSION_EXPIRED');
      }
      res = await this._send(method, endpoint, body, token);
      if (res.status === 401) {
        await authService.clearAll();
        throw new Error('SESSION_EXPIRED');
      }
    }

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.message || err.msg || err.error || `HTTP ${res.status}`);
    }

    return res.json();
  }

  get(url)          { return this.request('GET',    url); }
  post(url, data)   { return this.request('POST',   url, data); }
  put(url, data)    { return this.request('PUT',    url, data); }
  patch(url, data)  { return this.request('PATCH',  url, data); }
  del(url)          { return this.request('DELETE', url); }
  delete(url)       { return this.request('DELETE', url); }  // alias

  // Multipart upload (for maintenance photos)
  async upload(endpoint, formData) {
    authService.assertConfigured();
    const token = await authService.getValidToken();
    const res = await fetch(`${BASE_URL}${endpoint}`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'X-Project-ID':  PROJECT_ID,
        // Do NOT set Content-Type — fetch sets it with the boundary
      },
      body: formData,
    });
    if (!res.ok) {
      let msg = 'Upload failed';
      try { const j = await res.json(); if (j && j.error) msg = j.error; } catch (e) {}
      throw new Error(msg);
    }
    return res.json();
  }
}

export const apiClient = new ApiClient();
