// Executes mobile/api/services.js against a recording stub and prints every (method, path) the app can call.
const fs = require('fs'), path = require('path'), vm = require('vm');
let src = fs.readFileSync(path.join(__dirname, '..', 'mobile', 'api', 'services.js'), 'utf8');
src = src.replace(/^import .*$/gm, '').replace(/^export const /gm, 'exports.');
const calls = [];
const rec = (m) => (url, body) => { calls.push({ method: m, path: String(url), body: body === undefined ? null : body }); return Promise.resolve({}); };
const apiClient = { get: rec('GET'), post: rec('POST'), put: rec('PUT'), patch: rec('PATCH'), delete: rec('DELETE'), del: rec('DELETE'),
  upload: (u) => { calls.push({ method: 'POST', path: String(u), body: 'multipart' }); return Promise.resolve({}); } };
const ctx = { exports: {}, apiClient, authService: {}, BASE_URL: '', PROJECT_ID: '', URLSearchParams, FormData: class { append() {} }, Promise };
vm.runInNewContext(src, ctx);
// Realistic arguments for the calls whose body shape matters (these mirror what the screens send).
const ARGS = {
  'tenantService.recordPayment': (id) => [id, { amount: 600, method: 'cash' }],
  'maintenanceService.updateStatus': (id) => [id, 'resolved', 'fixed it'],
  'portalService.submitMaintenance': () => [{ title: 'Leak', description: 'Under the sink' }],
  'maintenanceService.create': () => [{ title: 'Leak', description: 'x', property_id: 1 }],
  'billService.newAddress': (id) => ['building', id],
};
const ID = Number(process.env.MOBILE_TEST_ID || 7);
(async () => {
  const out = [];
  for (const [svc, obj] of Object.entries(ctx.exports)) {
    for (const [name, fn] of Object.entries(obj)) {
      calls.length = 0;
      try { const key = `${svc}.${name}`; await fn(...(ARGS[key] ? ARGS[key](ID) : [ID, 'open', 'x', { a: 1 }])); } catch (e) { out.push({ svc, name, error: String(e) }); continue; }
      for (const c of calls) out.push({ svc, name, method: c.method, path: c.path.split('?')[0], body: c.body });
    }
  }
  console.log(JSON.stringify(out));
})();
