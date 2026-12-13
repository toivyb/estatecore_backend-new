// Metro config: the web build talks to the backend through the same address/port as the page itself.
// Requests to /api/* are forwarded to the Flask backend on this PC (127.0.0.1:5000), so only the app
// port (19006) has to be reachable from a phone; the backend port never has to be opened to the internet.
const { getDefaultConfig } = require('expo/metro-config');
const http = require('http');

const BACKEND_HOST = process.env.BACKEND_PROXY_HOST || '127.0.0.1';
const BACKEND_PORT = Number(process.env.BACKEND_PROXY_PORT || 5000);

const config = getDefaultConfig(__dirname);
const previous = config.server && config.server.enhanceMiddleware;

config.server = {
  ...config.server,
  enhanceMiddleware: (middleware, server) => {
    const base = previous ? previous(middleware, server) : middleware;
    return (req, res, next) => {
      if (!req.url || !req.url.startsWith('/api/')) return base(req, res, next);
      const headers = { ...req.headers, host: `${BACKEND_HOST}:${BACKEND_PORT}` };
      const up = http.request(
        { host: BACKEND_HOST, port: BACKEND_PORT, method: req.method, path: req.url.slice(4), headers },
        (r) => { res.writeHead(r.statusCode || 502, r.headers); r.pipe(res); },
      );
      up.on('error', () => {
        if (!res.headersSent) res.writeHead(502, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: 'Backend is not reachable (it may be restarting)' }));
      });
      req.pipe(up);
    };
  },
};

module.exports = config;
