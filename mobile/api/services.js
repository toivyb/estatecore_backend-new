// mobile/api/services.js
// All three services wired to your actual backend endpoints

import { apiClient } from './ApiClient';
import { authService, BASE_URL, PROJECT_ID } from './AuthService';

// ══════════════════════════════════════════════
// ACCESS / GATE SERVICE
// ══════════════════════════════════════════════
export const accessService = {
  // GET /access-logs — recent 20 entries
  getLogs: () => apiClient.get('/access-logs'),

  // POST /access/check — { plate } → { access, reason? }
  checkPlate: (plate) => apiClient.post('/access/check', { plate }),

  // POST /relay/unlock — manual gate trigger
  unlock: () => apiClient.post('/relay/unlock', {}),

  // POST /access-logs/simulate — for testing
  simulate: (data) => apiClient.post('/access-logs/simulate', data),
};

// ══════════════════════════════════════════════
// PROPERTY SERVICE
// ══════════════════════════════════════════════
export const propertyService = {
  getAll: (filters = {}) => {
    const q = new URLSearchParams(filters).toString();
    return apiClient.get(`/properties${q ? '?' + q : ''}`);
  },
  getById:      (id)       => apiClient.get(`/properties/${id}`),
  create:       (data)     => apiClient.post('/properties', data),
  update:       (id, data) => apiClient.put(`/properties/${id}`, data),
  remove:       (id)       => apiClient.delete(`/properties/${id}`),
  getFinancials:(id, from, to) => {
    const q = new URLSearchParams({ from, to }).toString();
    return apiClient.get(`/properties/${id}/financials?${q}`);
  },
  getUnits:     (id) => apiClient.get(`/properties/${id}/units`),
};

// ══════════════════════════════════════════════
// UNIT SERVICE  (rentable units inside a property, each with its own rent)
// ══════════════════════════════════════════════
export const unitService = {
  list:     (propertyId)   => apiClient.get(`/properties/${propertyId}/units`),
  add:      (propertyId, d) => apiClient.post(`/properties/${propertyId}/units`, d),
  update:   (id, d)        => apiClient.put(`/units/${id}`, d),
  remove:   (id)           => apiClient.delete(`/units/${id}`),
  assign:   (id, d)        => apiClient.post(`/units/${id}/assign`, d),
  unassign: (id)           => apiClient.post(`/units/${id}/unassign`, {}),
};

// ══════════════════════════════════════════════
// TENANT SERVICE
// ══════════════════════════════════════════════
export const tenantService = {
  getAll: (filters = {}) => {
    const q = new URLSearchParams(filters).toString();
    return apiClient.get(`/tenants${q ? '?' + q : ''}`);
  },
  getById:       (id)       => apiClient.get(`/tenants/${id}`),
  create:        (data)     => apiClient.post('/tenants', data),
  update:        (id, data) => apiClient.put(`/tenants/${id}`, data),
  remove:        (id)       => apiClient.delete(`/tenants/${id}`),
  getPayments:   (id)       => apiClient.get(`/tenants/${id}/payments`),
  getBills:      (id)       => apiClient.get(`/invoices?tenant_id=${id}&paid=false`),
  // POST /tenants/<id>/payments { amount, method, invoice_id? } -> applied to oldest unpaid invoice by default
  recordPayment: (id, data) => apiClient.post(`/tenants/${id}/payments`, data),
};

// ══════════════════════════════════════════════
// MAINTENANCE SERVICE
// ══════════════════════════════════════════════
export const maintenanceService = {
  getAll: (filters = {}) => {
    const q = new URLSearchParams(filters).toString();
    return apiClient.get(`/maintenance${q ? '?' + q : ''}`);
  },
  getById:      (id)             => apiClient.get(`/maintenance/${id}`),
  create:       (data)           => apiClient.post('/maintenance', data),
  update:       (id, data)       => apiClient.put(`/maintenance/${id}`, data),
  assign:       (id, data)       => apiClient.post(`/maintenance/${id}/assign`, data || {}),
  updateStatus: (id, status, notes = '') =>
    apiClient.patch(`/maintenance/${id}/status`, { status, note: notes }),

  // Photo upload — multipart/form-data
  uploadPhoto: async (id, photoUri) => {
    const form = new FormData();
    form.append('photo', { uri: photoUri, type: 'image/jpeg', name: 'photo.jpg' });
    return apiClient.upload(`/maintenance/${id}/photos`, form);
  },
};

// ══════════════════════════════════════════════
// DASHBOARD / METRICS
// ══════════════════════════════════════════════
export const dashboardService = {
  getMetrics: () => apiClient.get('/dashboard/metrics'),
  getSummary: () => apiClient.get('/dashboard/summary'),
};

// ══════════════════════════════════════════════
// NOTIFICATION SERVICE
// ══════════════════════════════════════════════
export const notificationService = {
  getAll:        ()      => apiClient.get('/notifications'),
  markRead:      (id)    => apiClient.post(`/notifications/${id}/read`, {}),
  markAllRead:   ()      => apiClient.post('/notifications/read-all', {}),
  delete:        (id)    => apiClient.delete(`/notifications/${id}`),

  // Admin broadcast
  broadcast:     (data)  => apiClient.post('/messages/broadcast', data),
  getBroadcasts: ()      => apiClient.get('/messages'),
};

// ══════════════════════════════════════════════
// LEASE SERVICE
// ══════════════════════════════════════════════
export const leaseService = {
  getAll:      (activeOnly = true) =>
    apiClient.get(`/leases?active=${activeOnly}`),
  getById:     (id)       => apiClient.get(`/leases/${id}`),
  create:      (data)     => apiClient.post('/leases', data),
  update:      (id, data) => apiClient.patch(`/leases/${id}`, data),
  deactivate:  (id)       => apiClient.delete(`/leases/${id}`),
  getExpiring: (days = 30) => apiClient.get(`/leases/expiring?days=${days}`),
  getByStatus: (status)   => apiClient.get(`/leases?status=${status}`),
  uploadDocument: (id, form) => apiClient.upload(`/leases/${id}/document`, form),
  documentUrl: (id)       => apiClient.get(`/leases/${id}/document`),
};

// ══════════════════════════════════════════════
// REPORT SERVICE
// ══════════════════════════════════════════════
export const reportService = {
  getSummary: () => apiClient.get('/reports/summary'),
  // Returns { url } — a 2-minute, single-purpose download link (a browser tab cannot send our auth header)
  downloadLink: (type, month) => apiClient.post('/reports/link', { type, month }),
  // CSV/PDF downloads open in browser (see ReportsScreen.js)
};

// ══════════════════════════════════════════════
// TENANT PORTAL (self-service, tenant role)
// ══════════════════════════════════════════════
export const portalService = {
  getMe:              ()            => apiClient.get('/portal/me'),
  getLease:           ()            => apiClient.get('/portal/lease'),
  getInvoices:        (unpaidOnly)  =>
    apiClient.get(`/portal/invoices${unpaidOnly ? '?paid=false' : ''}`),
  getPayments:        ()            => apiClient.get('/portal/payments'),
  // Card payment: returns { checkout_url } on the landlord's own Stripe account
  startCardPayment:   (invoiceId, amount) => apiClient.post('/payments/create-checkout-session', amount ? { invoice_id: invoiceId, amount } : { invoice_id: invoiceId }),
  payAhead:           ()            => apiClient.post('/portal/invoices/upcoming', {}),
  getMaintenance:     ()            => apiClient.get('/portal/maintenance'),
  submitMaintenance:  (data)        => apiClient.post('/portal/maintenance', data),
};

// ══════════════════════════════════════════════
// AI INSIGHTS SERVICE
// ══════════════════════════════════════════════
export const assistantService = {
  ask: (question) => apiClient.post('/assistant/ask', { question }),
  suggestions: () => apiClient.get('/assistant/suggestions'),
};

export const aiService = {
  // Tenant insights
  tenantScore:   (tid)  => apiClient.get(`/ai/tenant/${tid}/lease-score`),
  tenantRisk:    (tid)  => apiClient.get(`/ai/tenant/${tid}/delay-risk`),
  tenantRenewal: (tid)  => apiClient.get(`/ai/tenant/${tid}/renewal`),

  // Property insights
  propertyHealth:      (pid) => apiClient.get(`/ai/property/${pid}/health`),
  propertyMaintenance: (pid) => apiClient.get(`/ai/property/${pid}/maintenance`),
  propertyUtility:     (pid) => apiClient.get(`/ai/property/${pid}/utility`),
  propertyLeakage:     (pid) => apiClient.get(`/ai/property/${pid}/leakage`),

  // Portfolio
  portfolioLeakage: () => apiClient.get('/ai/portfolio/leakage'),
  dashboard:        () => apiClient.get('/ai/dashboard'),
};

// ══════════════════════════════════════════════
// HOA SERVICE  (admin endpoints + member self-service)
// ══════════════════════════════════════════════
export const hoaService = {
  members:        (propertyId) => apiClient.get(`/hoa/members${propertyId ? `?property_id=${propertyId}` : ''}`),
  assessments:    (status)     => apiClient.get(`/hoa/assessments${status ? `?status=${status}` : ''}`),
  recordPayment:  (id, amount) => apiClient.post(`/hoa/assessments/${id}/pay`, { amount_paid: amount }),
  delinquency:    ()           => apiClient.get('/hoa/delinquency'),
  violations:     (status)     => apiClient.get(`/hoa/violations${status ? `?status=${status}` : ''}`),
  updateViolation:(id, data)   => apiClient.patch(`/hoa/violations/${id}`, data),
  announcements:  ()           => apiClient.get('/hoa/announcements'),
  requests:       (status)     => apiClient.get(`/hoa/requests${status ? `?status=${status}` : ''}`),
  decideRequest:  (id, status, note) => apiClient.patch(`/hoa/requests/${id}`, { status, note }),
  addMember:      (data)       => apiClient.post('/hoa/members', data),
  removeMember:   (id)         => apiClient.delete(`/hoa/members/${id}`),
  duesPlans:      ()           => apiClient.get('/hoa/dues'),
  createDues:     (data)       => apiClient.post('/hoa/dues', data),
  chargeDues:     (id, dueDate)=> apiClient.post(`/hoa/dues/${id}/generate`, { due_date: dueDate }),
  createViolation:(data)       => apiClient.post('/hoa/violations', data),
  createAnnouncement:(data)    => apiClient.post('/hoa/announcements', data),
  deleteAnnouncement:(id)      => apiClient.delete(`/hoa/announcements/${id}`),
  mySummary:      ()           => apiClient.get('/hoa/my/summary'),
  submitRequest:  (data)       => apiClient.post('/hoa/my/requests', data),
};

// ══════════════════════════════════════════════
// SECURITY / CAMERA EVENTS
// ══════════════════════════════════════════════
export const securityService = {
  summary: ()               => apiClient.get('/camera/summary'),
  events:  (filters = {})   => {
    const q = new URLSearchParams(filters).toString();
    return apiClient.get(`/camera/events${q ? '?' + q : ''}`);
  },
  review:  (id, status)     => apiClient.patch(`/camera/events/${id}`, { status }),
  cameras: ()               => apiClient.get('/camera/cameras'),
  addCamera:    (d)         => apiClient.post('/camera/cameras', d),
  updateCamera: (id, d)     => apiClient.patch(`/camera/cameras/${id}`, d),
  removeCamera: (id)        => apiClient.delete(`/camera/cameras/${id}`),
  connectors:   ()          => apiClient.get('/camera/connectors'),
  addConnector: (d)         => apiClient.post('/camera/connectors', d),
  revokeConnector: (id)     => apiClient.delete(`/camera/connectors/${id}`),
};

// Gates / door panels, each tied to a property
export const gateService = {
  list:   (propertyId) => apiClient.get(`/gates${propertyId ? `?property_id=${propertyId}` : ''}`),
  create: (d)          => apiClient.post('/gates', d),
  update: (id, d)      => apiClient.patch(`/gates/${id}`, d),
  remove: (id)         => apiClient.delete(`/gates/${id}`),
  unlock: (id)         => apiClient.post(`/gates/${id}/unlock`, {}),
};

// Plate lists + reads (LPR integration)
export const plateService = {
  forProperty: (pid)   => apiClient.get(`/properties/${pid}/plates`),
  add:         (pid, d) => apiClient.post(`/properties/${pid}/plates`, d),
  remove:      (id)    => apiClient.delete(`/plates/${id}`),
  reads:       (pid)   => apiClient.get(`/lpr/reads?property_id=${pid}&limit=30`),
};

// Billing
export const billingService = {
  generate: (month)    => apiClient.post('/invoices/generate', month ? { month } : {}),
};

// Repair staff by trade
export const staffService = {
  list:   ()         => apiClient.get('/maintenance-staff'),
  add:    (d)        => apiClient.post('/maintenance-staff', d),
  update: (id, d)    => apiClient.put(`/maintenance-staff/${id}`, d),
  remove: (id)       => apiClient.delete(`/maintenance-staff/${id}`),
};

export const usersService = {
  list:   ()      => apiClient.get('/users'),
  add:    (d)     => apiClient.post('/users', d),
  update: (id, d) => apiClient.put(`/users/${id}`, d),
  remove: (id)    => apiClient.delete(`/users/${id}`),
};

export const settingsService = {
  get:          ()  => apiClient.get('/settings'),
  saveEmail:    (d) => apiClient.put('/settings/email', d),
  testEmail:    (to) => apiClient.post('/settings/email/test', { to }),
  saveWhatsapp: (d) => apiClient.put('/settings/whatsapp', d),
  testWhatsapp: (to) => apiClient.post('/settings/whatsapp/test', { to }),
  connectStatus: () => apiClient.get('/payments/connect/status'),
  connectOnboard: () => apiClient.post('/payments/connect/onboard', {}),
};

// Server settings (platform admin): what used to live only in the server's .env file
export const platformService = {
  get:        ()  => apiClient.get('/platform/settings'),
  save:       (d) => apiClient.put('/platform/settings', d),     // { values: {KEY: value}, clear: [KEY], password }
  testStripe: ()  => apiClient.post('/platform/settings/test-stripe', {}),
  testBillsInbox: () => apiClient.post('/platform/settings/test-bills-inbox', {}),
  backups:    ()  => apiClient.get('/platform/backups'),
  runBackup:  ()  => apiClient.post('/platform/backups/run', {}),
};

// ══════════════════════════════════════════════
// THE CLIENT'S OWN ESTATECORE PLAN (owner login)
// ══════════════════════════════════════════════
export const planService = {
  get:      ()  => apiClient.get('/billing'),
  checkout: ()  => apiClient.post('/billing/checkout', {}),     // { url } of Stripe's page to add a card
  portal:   ()  => apiClient.post('/billing/portal', {}),       // { url } to update the card / see invoices
  payNow:   ()  => apiClient.post('/billing/pay-now', {}),      // { url } to pay what's overdue
  change:   (d) => apiClient.post('/billing/plan', d),          // { plan, cycle }
  resendVerification: () => apiClient.post('/signup/resend-verification', {}),
};

// ══════════════════════════════════════════════
// BRINGING DATA OVER FROM ANOTHER SYSTEM (owner login)
// ══════════════════════════════════════════════
export const importService = {
  // `cid` = the client (only the platform operator passes one; an owner always works in their own organization)
  providers:   (cid)       => apiClient.get(`/integrations/providers${cq(cid)}`),
  connections: (cid)       => apiClient.get(`/integrations${cq(cid)}`),
  connect:     (d, cid)    => apiClient.post(`/integrations/connect${cq(cid)}`, d),   // { provider, label, config }
  test:        (id, cid)   => apiClient.post(`/integrations/${id}/test${cq(cid)}`, {}),   // writes nothing; shows what an import would do
  sync:        (id, cid)   => apiClient.post(`/integrations/${id}/sync${cq(cid)}`, {}),
  remove:      (id, cid)   => apiClient.delete(`/integrations/${id}${cq(cid)}`),
  rentRoll:    (form, cid) => apiClient.upload(`/integrations/import/rent-roll${cq(cid)}`, form),   // file, dry_run
  setMode:     (mode, cid) => apiClient.put(`/integrations/mode${cq(cid)}`, { mode }),               // 'shadow' | 'primary'
};
const cq = (cid) => (cid ? `?client_id=${encodeURIComponent(cid)}` : '');

// ══════════════════════════════════════════════
// BUILDING BILLS (electric, gas, water... the building owes)
// ══════════════════════════════════════════════
export const billService = {
  list:       (params = {}) => { const q = new URLSearchParams(params).toString(); return apiClient.get(`/bills${q ? '?' + q : ''}`); },
  get:        (id)          => apiClient.get(`/bills/${id}`),
  upload:     (form)        => apiClient.upload('/bills/upload', form),
  update:     (id, data)    => apiClient.patch(`/bills/${id}`, data),           // { ...fields, confirm: true }
  paid:       (id, data)    => apiClient.post(`/bills/${id}/paid`, data),       // { paid_on, method, note }
  unpaid:     (id)          => apiClient.post(`/bills/${id}/unpaid`, {}),
  remove:     (id)          => apiClient.delete(`/bills/${id}`),
  addresses:  ()            => apiClient.get('/bills/addresses'),
  newAddress: (kind, id)    => apiClient.post(`/bills/addresses/${kind}/${id}/new`, {}),
  checkInbox: ()            => apiClient.post('/bills/check-inbox', {}),
  // a 2-minute download link (a browser tab can't send our login header)
  exportLink: (params = {}) => apiClient.post('/reports/link', { type: 'bills', ...params }),
};

export const clientService = {
  setPlan: (id, d)   => apiClient.put(`/clients/${id}/plan`, d),   // operator: { exempt } | { plan, cycle, trial_ends, waive_setup_fee, unpause }
  list:   ()         => apiClient.get('/clients'),
  get:    (id)       => apiClient.get(`/clients/${id}`),
  create: (d)        => apiClient.post('/clients', d),
  update: (id, d)    => apiClient.patch(`/clients/${id}`, d),
  deletePreview: (id) => apiClient.get(`/clients/${id}/delete-preview`),
  remove: (id, d)    => apiClient.delete(`/clients/${id}`, d),    // permanent: { password, confirm_name }
  // The client's own Stripe account (rent goes to them; the platform's cut comes off each payment)
  stripeLink:    (id) => apiClient.post(`/clients/${id}/stripe/link`, {}),
  stripeRefresh: (id) => apiClient.post(`/clients/${id}/stripe/refresh`, {}),
  stripeInvite:  (id) => apiClient.post(`/clients/${id}/stripe/invite`, {}),
};

export const authApi = {
  changePassword: (current_password, new_password) => apiClient.post('/auth/change-password', { current_password, new_password }),
  me:           ()                      => apiClient.get('/auth/me'),
  googleLink:   (credential, password)  => apiClient.post('/auth/google/link', { credential, password }),
  googleUnlink: ()                      => apiClient.post('/auth/google/unlink', {}),
};

export const auditService = { list: (action) => apiClient.get(`/audit${action ? `?action=${action}` : ''}`) };

export const myJobsService = {
  list:   (all) => apiClient.get(`/staff/me/jobs${all ? '?status=all' : ''}`),
  setStatus: (id, status) => apiClient.patch(`/staff/me/jobs/${id}`, { status }),
};

export const payMethodService = {
  get:     ()  => apiClient.get('/payments/methods'),
  setup:   ()  => apiClient.post('/payments/methods/setup', {}),
  sync:    ()  => apiClient.post('/payments/methods/sync', {}),
  remove:  ()  => apiClient.delete('/payments/methods'),
  autopay: (enabled, consent_version) => apiClient.put('/payments/autopay', { enabled, consent_version }),
  consent: () => apiClient.get('/payments/autopay/consent'),
};

// Tenant door codes (tenant chooses own 4-digit code; admin set/reset/revoke per lease).
// The server never returns the code itself, only its status.
export const doorCodeService = {
  list:   (filters = {}) => { const q = new URLSearchParams(filters).toString(); return apiClient.get(`/door-codes${q ? '?' + q : ''}`); },
  set:    (d)  => apiClient.post('/door-codes', d),          // { code, lease_id? (admin), password? (tenant changing) }
  revoke: (id) => apiClient.delete(`/door-codes/${id}`),
};
