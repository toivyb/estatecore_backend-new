import { BASE_URL } from '../api/AuthService';

// Files (bills, leases, photos) come back as signed links like "/uploads/…?t=…". On the server those are
// reached through the same address as the API, so a relative link gets the API address in front.
export function fileUrl(u) {
  if (!u) return u;
  return /^https?:\/\//.test(u) ? u : `${BASE_URL}${u.startsWith('/') ? '' : '/'}${u}`;
}
