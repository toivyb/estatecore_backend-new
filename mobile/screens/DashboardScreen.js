// mobile/screens/DashboardScreen.js
import React, { useEffect, useState, useCallback } from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity,
  RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { dashboardService, clientService, planService } from '../api/services';
import { authService } from '../api/AuthService';
import ThemeToggle from '../components/ThemeToggle';
import FormModal from '../components/FormModal';
import { Chips } from '../components/Pickers';
import BuildingList from '../components/BuildingList';
import { tc } from '../theme';

const StatCard = ({ label, value, color = '#4f8ef7', sub }) => (
  <View style={[styles.statCard, { borderLeftColor: color }]}>
    <Text style={styles.statValue}>{value ?? '—'}</Text>
    <Text style={styles.statLabel}>{label}</Text>
    {sub ? <Text style={styles.statSub}>{sub}</Text> : null}
  </View>
);

export default function DashboardScreen({ navigation }) {
  const [metrics, setMetrics] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [role, setRole] = useState(null);
  const [more, setMore] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [plan, setPlan] = useState(null);          // the owner's own EstateCore plan (trial, overdue, paused)
  useEffect(() => { authService.getUser().then(u => setRole(u && u.role)).catch(() => {}); }, []);
  useEffect(() => {
    if (role === 'super_admin') planService.get().then(setPlan).catch(() => {});
  }, [role, reloadKey]);

  const [paused, setPaused] = useState('');
  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await dashboardService.getMetrics();
      setMetrics(data);
      setPaused('');
    } catch (err) {
      if (/paused because the EstateCore plan|Confirm your email first/.test(err.message || '')) setPaused(err.message);
      else if (err.message !== 'SESSION_EXPIRED') {
        Alert.alert('Could not load dashboard', err.message);
      }
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const onRefresh = () => { setRefreshing(true); setReloadKey(k => k + 1); load(true); };
  useEffect(() => navigation.addListener('focus', () => { setReloadKey(k => k + 1); load(true); }), [navigation, load]);

  const logout = async () => {
    await authService.logout();
    navigation.replace('Login');
  };

  return (
    <View style={styles.container}>
      {/* Header */}
      <View style={styles.header}>
        <Text style={styles.headerTitle}>Estate Core</Text>
        <View style={{ flexDirection: 'row', alignItems: 'center' }}><ThemeToggle />
        <TouchableOpacity onPress={() => navigation.navigate('ChangePassword')} style={{ marginRight: 14 }}>
          <Text style={styles.logoutBtn}>Password</Text>
        </TouchableOpacity>
        <TouchableOpacity onPress={logout}>
          <Text style={styles.logoutBtn}>Log out</Text>
        </TouchableOpacity></View>
      </View>

      {loading && !refreshing ? (
        <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" />
      ) : (
        <ScrollView
          contentContainerStyle={styles.scroll}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor="#4f8ef7" />}
        >
          {paused ? <Text style={styles.pausedText}>{paused}</Text> : null}
          {plan && plan.email_verified === false ? (
            <TouchableOpacity style={[styles.planBanner, { borderColor: '#f59e0b' }]} activeOpacity={0.85}
              onPress={async () => {
                try { const r = await planService.resendVerification(); Alert.alert('Email sent', r.message); }
                catch (e) { Alert.alert('Could not send', e.message); }
              }}>
              <Text style={styles.planBannerText}>Confirm your email to start: check your inbox for our link · Send it again</Text>
              <Text style={styles.planBannerArrow}>›</Text>
            </TouchableOpacity>
          ) : null}
          {plan && !plan.exempt && (plan.status !== 'active') ? (
            <TouchableOpacity style={[styles.planBanner, { borderColor: plan.status === 'trialing' ? '#a78bfa' : '#f87171' }]}
              onPress={() => navigation.navigate('Plan')} activeOpacity={0.85}>
              <Text style={styles.planBannerText}>
                {plan.status === 'trialing'
                  ? `Free trial: ${plan.trial_days_left} day${plan.trial_days_left === 1 ? '' : 's'} left${plan.card_on_file ? '' : ' · Add a card'}`
                  : plan.status === 'suspended' ? 'Your account is paused · Pay now' : 'A plan payment is overdue · Pay now'}
              </Text>
              <Text style={styles.planBannerArrow}>›</Text>
            </TouchableOpacity>
          ) : null}
          <Text style={styles.sectionLabel}>Overview</Text>
          <View style={styles.row}>
            <StatCard label="Properties" value={metrics?.total_properties} color="#4f8ef7" />
            <StatCard label="Tenants" value={metrics?.total_tenants} color="#34d399" />
          </View>
          <View style={styles.row}>
            <StatCard
              label="Occupancy"
              value={metrics?.occupancy_rate != null ? `${Math.round(metrics.occupancy_rate)}%` : null}
              color="#f59e0b"
              sub={metrics?.total_units != null ? `${metrics.occupied_units} of ${metrics.total_units} units` : null}
            />
            <StatCard
              label="Open Issues"
              value={metrics?.open_maintenance}
              color="#f87171"
            />
          </View>

          <Text style={styles.sectionLabel}>Financials</Text>
          <View style={styles.row}>
            <StatCard
              label="Rent Collected"
              value={metrics?.rent_collected != null ? `$${Number(metrics.rent_collected).toLocaleString()}` : null}
              color="#34d399"
              sub="this month"
            />
            <StatCard
              label="Outstanding"
              value={metrics?.rent_outstanding != null ? `$${Number(metrics.rent_outstanding).toLocaleString()}` : null}
              color="#f87171"
              sub="unpaid"
            />
          </View>

          {role === 'platform_admin' ? (
            <ClientsBlock navigation={navigation} reloadKey={reloadKey} />
          ) : null}

          {/* Nav tiles (for the platform admin they sit behind "More tools") */}
          {role === 'platform_admin' ? (
            <TouchableOpacity onPress={() => setMore(m => !m)} style={styles.moreBtn}>
              <Text style={styles.moreText}>{more ? '▾' : '▸'}  More tools</Text>
            </TouchableOpacity>
          ) : role ? <Text style={styles.sectionLabel}>Manage</Text> : null}
          {role && (role !== 'platform_admin' || more) && [
            { label: '🏢  Properties',    screen: 'Properties',     color: '#1e2a45' },
            { label: '👥  Tenants',       screen: 'Tenants',        color: '#1a2e25' },
            { label: '🔧  Maintenance',   screen: 'Maintenance',    color: '#2a1f1f' },
            { label: '🚗  Gate Access',   screen: 'GateAccess',     color: '#1f1f2a' },
            { label: '📋  Leases',        screen: 'Leases',         color: '#1e2130' },
            { label: '📢  Broadcast',     screen: 'Broadcast',      color: '#1f1a2a' },
            { label: '💡  Building bills', screen: 'Bills',         color: '#2a2a1a' },
            { label: '📊  Reports',       screen: 'Reports',        color: '#1a2a20' },
            { label: '🔔  Notifications', screen: 'Notifications',  color: '#2a1f1a' },
            { label: '🏘️  HOA',            screen: 'HOA',            color: '#1f2a2a' },
            { label: '🎥  Security',       screen: 'Security',       color: '#2a1a1a' },
            { label: '🤖  AI Insights',   screen: 'AIInsights',     color: '#1a1f35' },
            ...(role === 'super_admin' || role === 'platform_admin' ? [
              { label: '🧑‍💼  Team logins',   screen: 'Users',          color: '#1e2a45' },
              { label: '⚙️  Settings',      screen: 'Settings',       color: '#1a1f35' },
              { label: '🧾  Activity log',  screen: 'Audit',          color: '#1a1f35' },
            ] : []),
            ...(role === 'super_admin' && plan && !plan.exempt ? [{ label: '💳  Plan & billing', screen: 'Plan', color: '#1a1f35' }] : []),
            ...(role === 'super_admin' ? [{ label: '📥  Bring data over', screen: 'Import', color: '#1a1f35' }] : []),
            ...(role === 'platform_admin' ? [{ label: '🖥️  Server settings', screen: 'ServerSettings', color: '#1a1f35' }] : []),
          ].map(({ label, screen, color }) => (
            <TouchableOpacity
              key={screen}
              style={[styles.navTile, { backgroundColor: tc(color) }]}
              onPress={() => navigation.navigate(screen)}
              activeOpacity={0.8}
            >
              <Text style={styles.navTileText}>{label}</Text>
              <Text style={styles.navArrow}>›</Text>
            </TouchableOpacity>
          ))}
        </ScrollView>
      )}
    </View>
  );
}

// Platform admin: every client, and under each one their buildings with the tenants inside.
function ClientsBlock({ navigation, reloadKey }) {
  const [rows, setRows] = useState(null);
  const [open, setOpen] = useState({});          // client id -> detail (buildings + tenants) once loaded
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => {
    try {
      const list = await clientService.list();
      setRows(list);
      // keep open clients up to date
      const ids = Object.keys(open);
      if (ids.length) {
        const fresh = {};
        await Promise.all(ids.map(async (id) => { try { fresh[id] = await clientService.get(id); } catch { /* gone */ } }));
        setOpen(fresh);
      }
    } catch (e) {
      if (e.message !== 'SESSION_EXPIRED') Alert.alert('Could not load clients', e.message);
    }
  }, [open]);
  useEffect(() => { load(); }, [reloadKey]); // eslint-disable-line

  const toggle = async (c) => {
    if (open[c.id]) { const n = { ...open }; delete n[c.id]; setOpen(n); return; }
    try { const d = await clientService.get(c.id); setOpen(o => ({ ...o, [c.id]: d })); }
    catch (e) { Alert.alert('Could not open', e.message); }
  };

  return (
    <View>
      <View style={styles.clientsHead}>
        <Text style={[styles.sectionLabel, { marginTop: 0, marginBottom: 0 }]}>Clients{rows ? ` (${rows.length})` : ''}</Text>
        <TouchableOpacity onPress={() => setAdding(true)}><Text style={styles.addLink}>+ Add client</Text></TouchableOpacity>
      </View>
      {rows === null ? <ActivityIndicator color="#4f8ef7" style={{ marginVertical: 20 }} /> :
        rows.length === 0 ? <Text style={styles.emptyText}>No clients yet. Tap + Add client.</Text> :
        rows.map(c => (
          <View key={c.id} style={styles.clientCard}>
            <View style={styles.clientRow}>
              <TouchableOpacity style={{ flex: 1 }} onPress={() => toggle(c)} activeOpacity={0.7}>
                <Text style={styles.clientName}>{open[c.id] ? '▾' : '▸'}  {c.name}</Text>
                <Text style={styles.clientSub}>{c.properties} building{c.properties === 1 ? '' : 's'} · {c.tenants} tenant{c.tenants === 1 ? '' : 's'}{c.owners.length ? ` · ${c.owners[0].email}` : ''}</Text>
              </TouchableOpacity>
              <TouchableOpacity onPress={() => navigation.navigate('ClientDetail', { id: c.id, name: c.name })} style={styles.openBtn}>
                <Text style={styles.openText}>Open ›</Text>
              </TouchableOpacity>
            </View>
            {open[c.id] ? (
              <View style={{ paddingHorizontal: 10, paddingBottom: 6 }}>
                <BuildingList compact
                  buildings={open[c.id].property_list}
                  unassigned={open[c.id].unassigned_tenants || []}
                  onOpenBuilding={(p) => navigation.navigate('PropertyDetail', { property: p })}
                  onOpenTenant={(t) => navigation.navigate('TenantDetail', { tenant: t })} />
              </View>
            ) : null}
          </View>
        ))}
      <FormModal visible={adding} title="Add client" submitLabel="Add client"
        fields={[
          { key: 'name', label: 'Client / company name', required: true },
          { key: 'owner_name', label: 'Owner name', placeholder: 'optional' },
          { key: 'owner_email', label: 'Owner login email', keyboard: 'email-address', placeholder: 'optional, lets them log in' },
          { key: 'owner_password', label: 'Owner temporary password (12+ characters)', secure: true, placeholder: 'needed if you add an email' },
          { key: 'plan', label: 'Plan (starts with the free trial)', type: 'custom', render: (val, set) => (
            <Chips options={[['essentials', 'Essentials'], ['access', 'Access'], ['complete', 'Complete'], ['free', 'Free (no plan)']].map(([key, label]) => ({ key, label }))}
              value={val || 'essentials'} onChange={set} />) },
          { key: 'operating_mode', label: 'Their current system', type: 'custom', render: (val, set) => (
            <>
              <Chips options={[{ key: 'primary', label: 'EstateCore runs it' }, { key: 'shadow', label: 'Shadow: they keep their system' }]}
                value={val || 'primary'} onChange={set} />
              <Text style={styles.emptyText}>{(val || 'primary') === 'shadow'
                ? 'Shadow: their current system stays in charge. EstateCore copies from it and keeps in line; it will not bill, charge or add late fees. You connect it right after.'
                : 'EstateCore bills and collects for this client.'}</Text>
            </>) },
        ]}
        onClose={() => setAdding(false)}
        onSubmit={async (v) => {
          const c = await clientService.create({ operating_mode: v.operating_mode || 'primary', name: v.name, owner_name: v.owner_name || '', owner_email: v.owner_email || '', owner_password: v.owner_password || '', plan: v.plan || 'essentials' });
          await load();
          if (c.operating_mode === 'shadow') navigation.navigate('Import', { clientId: c.id, name: c.name });   // connect their system next
          else navigation.navigate('ClientDetail', { id: c.id, name: c.name });
        }} />
    </View>
  );
}

const styles = StyleSheet.create({
  pausedText: { color: '#f87171', fontSize: 14, marginBottom: 12, lineHeight: 20 },
  planBanner: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', borderWidth: 1, borderRadius: 12, padding: 14, marginBottom: 14, backgroundColor: '#13161f' },
  planBannerText: { color: '#e2e8f0', fontWeight: '700', fontSize: 14, flex: 1 },
  planBannerArrow: { color: '#64748b', fontSize: 20 },
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: {
    flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center',
    paddingHorizontal: 20, paddingTop: 56, paddingBottom: 16,
    backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130',
  },
  headerTitle: { fontSize: 20, fontWeight: '700', color: '#e2e8f0' },
  logoutBtn: { fontSize: 14, color: '#64748b' },
  scroll: { padding: 20, paddingBottom: 40 },
  sectionLabel: { fontSize: 12, fontWeight: '600', color: '#475569', letterSpacing: 1, marginBottom: 10, marginTop: 16, textTransform: 'uppercase' },
  row: { flexDirection: 'row', gap: 12, marginBottom: 12 },
  statCard: {
    flex: 1, backgroundColor: '#13161f', borderRadius: 12,
    padding: 16, borderLeftWidth: 3,
  },
  statValue: { fontSize: 24, fontWeight: '700', color: '#e2e8f0' },
  statLabel: { fontSize: 12, color: '#64748b', marginTop: 4 },
  statSub: { fontSize: 11, color: '#475569', marginTop: 2 },
  navTile: {
    flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center',
    padding: 18, borderRadius: 12, marginBottom: 10,
    borderWidth: 1, borderColor: '#1e2130',
  },
  navTileText: { fontSize: 16, color: '#e2e8f0', fontWeight: '500' },
  navArrow: { fontSize: 22, color: '#475569' },
  clientsHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 16, marginBottom: 10 },
  addLink: { color: '#4f8ef7', fontSize: 14, fontWeight: '600' },
  emptyText: { color: '#475569', fontSize: 13, marginBottom: 10 },
  clientCard: { backgroundColor: '#13161f', borderRadius: 12, marginBottom: 10, borderWidth: 1, borderColor: '#1e2130' },
  clientRow: { flexDirection: 'row', alignItems: 'center', padding: 14 },
  clientName: { fontSize: 16, fontWeight: '700', color: '#e2e8f0' },
  clientSub: { fontSize: 12, color: '#64748b', marginTop: 3 },
  openBtn: { backgroundColor: '#1e3a5f', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 7, marginLeft: 10 },
  openText: { color: '#93c5fd', fontWeight: '700', fontSize: 13 },
  moreBtn: { paddingVertical: 12, marginTop: 8 },
  moreText: { color: '#94a3b8', fontSize: 14, fontWeight: '600' },
});
