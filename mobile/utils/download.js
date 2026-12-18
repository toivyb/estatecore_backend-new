import { Linking, Platform } from 'react-native';

// Download a file the server sends as an attachment (CSV/PDF export).
// Web: click a temporary <a download> instead of Linking.openURL/window.open —
// the export URL is only known after an async request for a one-time link, and
// browsers block popups opened outside the original tap. An anchor download
// is not a popup, and the attachment response leaves the app page in place.
export function openDownload(url) {
  if (Platform.OS === 'web' && typeof document !== 'undefined') {
    const a = document.createElement('a');
    a.href = url;
    a.download = '';
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
    return Promise.resolve();
  }
  return Linking.openURL(url);
}
