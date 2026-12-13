// Production web server for the EstateCore app: serves the exported web build (mobile/dist) and
// forwards /api/* to the Flask backend. No Expo/Metro dev server is exposed. Port 19006 by default.
const http = require('http');
const fs = require('fs');
const path = require('path');

const DIST = path.resolve(process.env.WEB_DIST || path.join(__dirname, '..', '..', 'mobile', 'dist'));
const PORT = Number(process.env.PORT || 19006);
const HOST = process.env.HOST || '0.0.0.0';
const BHOST = process.env.BACKEND_PROXY_HOST || '127.0.0.1';
const BPORT = Number(process.env.BACKEND_PROXY_PORT || 5000);
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'application/javascript', '.json': 'application/json', '.css': 'text/css',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.svg': 'image/svg+xml', '.ico': 'image/x-icon', '.ttf': 'font/ttf', '.woff': 'font/woff',
  '.woff2': 'font/woff2', '.map': 'application/json', '.webmanifest': 'application/manifest+json' };

const HOP = new Set(['connection', 'keep-alive', 'transfer-encoding', 'te', 'trailer', 'upgrade', 'proxy-authorization', 'proxy-authenticate']);
process.on('uncaughtException', (e) => console.error(`${new Date().toISOString()} uncaught: ${e && e.stack || e}`));

http.createServer((req, res) => {
  const url = (req.url || '/').split('#')[0];
  if (url.startsWith('/api/')) {
    const headers = {};
    for (const [k, v] of Object.entries(req.headers)) if (!HOP.has(k)) headers[k] = v;      // hop-by-hop headers are not forwarded
    headers.host = `${BHOST}:${BPORT}`;
    headers['x-forwarded-proto'] = req.headers['x-forwarded-proto'] || 'http';
    // The caller's real address, for per-person rate limits and the activity log. Never trust what a caller sends:
    // only Cloudflare's header, and only when the request came through the tunnel on this machine.
    const sock = (req.socket.remoteAddress || '').replace(/^::ffff:/, '');
    const viaTunnel = sock === '127.0.0.1' || sock === '::1';
    const cf = req.headers['cf-connecting-ip'];
    headers['x-forwarded-for'] = viaTunnel && cf && /^[0-9a-fA-F:.]{3,45}$/.test(cf) ? cf : sock;
    delete headers['x-real-ip'];
    const started = Date.now();
    const up = http.request({ host: BHOST, port: BPORT, method: req.method, path: url.slice(4), headers, agent: false }, (r) => {
      const out = {};
      for (const [k, v] of Object.entries(r.headers)) if (!HOP.has(k)) out[k] = v;
      res.writeHead(r.statusCode || 502, out);
      r.pipe(res);
      console.log(`${new Date().toISOString()} ${req.method} ${url.split('?')[0]} -> ${r.statusCode} ${Date.now() - started}ms`);
    });
    up.on('error', (e) => {
      console.error(`${new Date().toISOString()} ${req.method} ${url.split('?')[0]} backend error: ${e.code || e.message}`);
      if (!res.headersSent) res.writeHead(502, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: 'Backend is not reachable (it may be restarting)' }));
    });
    req.on('error', () => up.destroy());
    res.on('close', () => { if (!res.writableEnded) up.destroy(); });
    return req.pipe(up);
  }
  let rel;
  try { rel = decodeURIComponent(url.split('?')[0]); } catch { res.writeHead(400); return res.end(); }
  let file = path.join(DIST, path.normalize(rel));
  if (!file.startsWith(DIST)) { res.writeHead(403); return res.end(); }          // no path escapes
  fs.stat(file, (err, st) => {
    if (err || !st.isFile()) file = path.join(DIST, 'index.html');                // single-page app: unknown paths open the app
    fs.readFile(file, (e, buf) => {
      if (e) { res.writeHead(503, { 'Content-Type': 'text/plain' }); return res.end('App is still building, try again in a minute.'); }
      const ext = path.extname(file).toLowerCase();
      res.writeHead(200, { 'Content-Type': TYPES[ext] || 'application/octet-stream',
        'Cache-Control': /(index\.html|sw\.js|manifest\.webmanifest)$/.test(file) ? 'no-cache' : 'public, max-age=3600' });
      res.end(buf);
    });
  });
}).listen(PORT, HOST, () => console.log(`EstateCore web on http://${HOST}:${PORT}  (api -> ${BHOST}:${BPORT})`));
