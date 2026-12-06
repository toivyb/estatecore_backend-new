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
  update:       (id, data) => apiClient.put(`/properties/${id}`, data),
  getFinancials:(id, from, to) => {
    const q = new URLSearchParams({ from, to }).toString();
    return apiClient.get(`/properties/${id}/financials?${q}`);
  },
  getUnits:     (id) => apiClient.get(`/properties/${id}/units`),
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
  getPayments:   (id)       => apiClient.get(`/tenants/${id}/payments`),
  recordPayment: (id, data) => apiClient.post(`/tenants/${id}/payments`, data),
};

// ══════════════════════════════════════════════
// MAINTENANCE SERVICE
// ══════════════════════════════════════════════
export const maintenanceService = {
  getAll: (filters = {}) => {
    const q = new URLSearchParams(filters).toString();
    return apiClient.get(`/maintenance-requests${q ? '?' + q : ''}`);
  },
  getById:      (id)             => apiClient.get(`/maintenance-requests/${id}`),
  create:       (data)           => apiClient.post('/maintenance-requests', data),
  update:       (id, data)       => apiClient.put(`/maintenance-requests/${id}`, data),
  updateStatus: (id, status, notes = '') =>
    apiClient.patch(`/maintenance-requests/${id}/status`, { status, notes }),

  // Photo upload — multipart/form-data
  uploadPhoto: async (id, photoUri) => {
    const form = new FormData();
    form.append('photo', { uri: photoUri, type: 'image/jpeg', name: 'photo.jpg' });
    return apiClient.upload(`/maintenance-requests/${id}/photos`, form);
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
};

// ══════════════════════════════════════════════
// REPORT SERVICE
// ══════════════════════════════════════════════
export const reportService = {
  getSummary: () => apiClient.get('/reports/summary'),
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
  payInvoice:         (id, data)    => apiClient.post(`/portal/pay/${id}`, data),
  getMaintenance:     ()            => apiClient.get('/portal/maintenance'),
  submitMaintenance:  (data)        => apiClient.post('/portal/maintenance', data),
};

// ══════════════════════════════════════════════
// AI INSIGHTS SERVICE
// ══════════════════════════════════════════════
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
