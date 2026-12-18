// mobile/screens/DashboardScreen.js — Modern App redesign (option 1, Dec 18 2026)
import React, { useEffect, useState, useCallback } from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity,
  RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { dashboardService, clientService, planService } from '../api/services';
import { authService } from '../api/AuthService';
import ThemeToggle from '../components/ThemeToggle';
import EstateCoreHeader, { estateCoreHeaderColors } from '../components/EstateCoreBrand';
import FormModal from '../components/FormModal';
import { Chips } from '../components/Pickers';
import BuildingList from '../components/BuildingList';
import { isLight } from '../theme';

// Explicit rgb() colours: the theme remapper only rewrites hex, so these keep
// their contrast in both modes (fixes the washed-out numbers bug).
const pal = () => isLight()
  ? { bg: 'rgb(242,242,240)', card: 'rgb(255,255,255)', text: 'rgb(17,17,17)',
      sub: 'rgb(100,100,100)', border: 'rgb(232,232,228)', tile: 'rgb(255,255,255)' }
  : { bg: 'rgb(13,12,10)', card: 'rgb(28,25,20)', text: 'rgb(247,242,228)',
      sub: 'rgb(190,178,150)', border: 'rgb(58,50,36)', tile: 'rgb(28,25,20)' };
const GOLD = 'rgb(217,164,32)';
const GOLD_SOFT = 'rgb(240,199,94)';
const BLACK = 'rgb(10,10,10)';

function StatCard({ label, value, sub, c }) {
  return (
    <View style={[styles.statCard, { backgroundColor: c.card }]}>
      <View style={styles.statBar} />
      <View style={{ flex: 1 }}>
        <Text style={[styles.statLabel, { color: c.sub }]}>{label}</Text>
        <Text style={[styles.statValue, { color: c.text }]}>{value ?? '—'}</Text>
        {sub ? <Text style={[styles.statSub, { color: c.sub }]}>{sub}</Text> : null}
      </View>
    </View>
  );
}

export default function DashboardScreen({ navigation }) {
  const c = pal();
  const [metrics, setMetrics] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [role, setRole] = useState(null);
  const [userName, setUserName] = useState('');
  const [more, setMore] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [plan, setPlan] = useState(null);
  useEffect(() => {
    authService.getUser().then(u => { setRole(u && u.role); setUserName((u && u.name) || ''); }).catch(() => {});
  }, []);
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
      else if (err.message !== 'SESSION_EXPIRED') Alert.alert('Could not load dashboard', err.message);
    } finally { setLoading(false); setRefreshing(false); }
  }, []);

  useEffect(() => { load(); }, [load]);
  const onRefresh = () => { setRefreshing(true); setReloadKey(k => k + 1); load(true); };
  useEffect(() => navigation.addListener('focus', () => { setReloadKey(k => k + 1); load(true); }), [navigation, load]);

  const logout = async () => { await authService.logout(); navigation.replace('Login'); };
  const initials = userName.split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0].toUpperCase()).join('') || 'EC';
  const collected = Number(metrics?.rent_collected || 0);
  const outstanding = Number(metrics?.rent_outstanding || 0);
  const monthName = new Date().toLocaleString('en-US', { month: 'long' }).toUpperCase();
  const progress = collected + outstanding > 0 ? Math.min(collected / (collected + outstanding), 1) : 1;

  const tools = role ? [
    { label: '🏢  Properties', screen: 'Properties' },
    { label: '👥  Tenants', screen: 'Tenants' },
    { label: '🔧  Maintenance', screen: 'Maintenance' },
    { label: '🚗  Gate Access', screen: 'GateAccess' },
    { label: '📋  Leases', screen: 'Leases' },
    { label: '📢  Broadcast', screen: 'Broadcast' },
    { label: '💡  Building bills', screen: 'Bills' },
    { label: '📊  Reports', screen: 'Reports' },
    { label: '🔔  Notifications', screen: 'Notifications' },
    { label: '🏘️  HOA', screen: 'HOA' },
    { label: '🎥  Security', screen: 'Security' },
    { label: '🤖  AI Insights', screen: 'AIInsights' },
    ...(role === 'super_admin' || role === 'platform_admin' ? [
      { label: '🧑‍💼  Team logins', screen: 'Users' },
      { label: '⚙️  Settings', screen: 'Settings' },
      { label: '🧾  Activity log', screen: 'Audit' },
    ] : []),
    ...(role === 'super_admin' && plan && !plan.exempt ? [{ label: '💳  Plan & billing', screen: 'Plan' }] : []),
    ...(role === 'super_admin' ? [{ label: '📥  Bring data over', screen: 'Import' }] : []),
    ...(role === 'platform_admin' ? [{ label: '🖥️  Server settings', screen: 'ServerSettings' }] : []),
  ] : [];

  return (
    <View style={[styles.container, { backgroundColor: c.bg }]}>
      <EstateCoreHeader>
        <ThemeToggle />
        <TouchableOpacity onPress={() => navigation.navigate('ChangePassword')} style={{ marginRight: 10 }}>
          <Text style={styles.logoutBtn}>Password</Text>
        </TouchableOpacity>
        <TouchableOpacity onPress={logout} style={{ marginRight: 10 }}>
          <Text style={styles.logoutBtn}>Log out</Text>
        </TouchableOpacity>
        <View style={styles.avatar}><Text style={styles.avatarText}>{initials}</Text></View>
      </EstateCoreHeader>

      {loading && !refreshing ? (
        <ActivityIndicator color={GOLD} style={{ marginTop: 60 }} size="large" />
      ) : (
        <ScrollView contentContainerStyle={styles.scroll}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={GOLD} />}>
          {paused ? <Text style={styles.pausedText}>{paused}</Text> : null}
          {plan && plan.email_verified === false ? (
            <TouchableOpacity style={[styles.planBanner, { backgroundColor: c.card, borderColor: GOLD }]} activeOpacity={0.85}
              onPress={async () => {
                try { const r = await planService.resendVerification(); Alert.alert('Email sent', r.message); }
                catch (e) { Alert.alert('Could not send', e.message); }
              }}>
              <Text style={[styles.planBannerText, { color: c.text }]}>Confirm your email to start: check your inbox for our link · Send it again</Text>
              <Text style={styles.planBannerArrow}>›</Text>
            </TouchableOpacity>
          ) : null}
          {plan && !plan.exempt && plan.status !== 'active' ? (
            <TouchableOpacity style={[styles.planBanner, { backgroundColor: c.card, borderColor: plan.status === 'trialing' ? GOLD : 'rgb(192,57,43)' }]}
              onPress={() => navigation.navigate('Plan')} activeOpacity={0.85}>
              <Text style={[styles.planBannerText, { color: c.text }]}>
                {plan.status === 'trialing'
                  ? `Free trial: ${plan.trial_days_left} day${plan.trial_days_left === 1 ? '' : 's'} left${plan.card_on_file ? '' : ' · Add a card'}`
                  : plan.status === 'suspended' ? 'Your account is paused · Pay now' : 'A plan payment is overdue · Pay now'}
              </Text>
              <Text style={styles.planBannerArrow}>›</Text>
            </TouchableOpacity>
          ) : null}

          {/* Gold hero */}
          <View style={styles.hero}>
            <Text style={styles.heroLabel}>RENT COLLECTED · {monthName}</Text>
            <View style={styles.heroRow}>
              <Text style={styles.heroAmount}>${collected.toLocaleString(undefined, { maximumFractionDigits: 0 })}</Text>
              <Text style={styles.heroSide}>
                {outstanding > 0 ? `$${outstanding.toLocaleString(undefined, { maximumFractionDigits: 0 })}\noutstanding` : 'Nothing\noutstanding ✓'}
              </Text>
            </View>
            <View style={styles.heroTrack}>
              <View style={[styles.heroFill, { width: `${Math.round(progress * 100)}%` }]} />
            </View>
          </View>

          {/* Ask AI */}
          <TouchableOpacity style={styles.askCard} activeOpacity={0.85}
            onPress={() => navigation.navigate('Assistant')}>
            <View style={styles.askIcon}><Text style={styles.askIconText}>✦</Text></View>
            <View style={{ flex: 1 }}>
              <Text style={styles.askTitle}>Ask EstateCore</Text>
              <Text style={styles.askSub}>“Who paid?” · “Who is overdue?” · type, no forms</Text>
            </View>
            <Text style={styles.askArrow}>›</Text>
          </TouchableOpacity>

          <Text style={[styles.heading, { color: c.text }]}>Quick actions</Text>
          <View style={styles.quickRow}>
            {[
              { icon: '⌂', label: 'Property', screen: 'Properties' },
              { icon: '♟', label: 'Tenant', screen: 'Tenants' },
              { icon: '⚒', label: 'Repair', screen: 'Maintenance' },
              { icon: '▤', label: 'Reports', screen: 'Reports' },
            ].map(a => (
              <TouchableOpacity key={a.screen} style={[styles.quickCard, { backgroundColor: c.card }]}
                onPress={() => navigation.navigate(a.screen)} activeOpacity={0.85}>
                <View style={styles.quickIcon}><Text style={styles.quickIconText}>{a.icon}</Text></View>
                <Text style={[styles.quickLabel, { color: c.text }]}>{a.label}</Text>
              </TouchableOpacity>
            ))}
          </View>

          <Text style={[styles.heading, { color: c.text }]}>Today at a glance</Text>
          <View style={styles.row}>
            <StatCard c={c} label="PROPERTIES" value={metrics?.total_properties}
              sub={metrics?.total_units != null ? `${metrics.total_units} unit${metrics.total_units === 1 ? '' : 's'}` : null} />
            <StatCard c={c} label="TENANTS" value={metrics?.total_tenants}
              sub={outstanding > 0 ? 'some balance open' : 'all paid up'} />
          </View>
          <View style={styles.row}>
            <StatCard c={c} label="OCCUPANCY"
              value={metrics?.occupancy_rate != null ? `${Math.round(metrics.occupancy_rate)}%` : null}
              sub={metrics?.total_units != null ? `${metrics.occupied_units} of ${metrics.total_units} units` : null} />
            <StatCard c={c} label="OPEN ISSUES" value={metrics?.open_maintenance}
              sub={metrics?.open_maintenance ? 'needs attention' : 'All clear'} />
          </View>

          {role === 'platform_admin' ? <ClientsBlock navigation={navigation} reloadKey={reloadKey} c={c} /> : null}

          {role === 'platform_admin' ? (
            <TouchableOpacity onPress={() => setMore(m => !m)} style={styles.moreBtn}>
              <Text style={[styles.moreText, { color: c.text }]}>{more ? '▾' : '▸'}  More tools</Text>
            </TouchableOpacity>
          ) : role ? <Text style={[styles.heading, { color: c.text }]}>Manage</Text> : null}
          {role && (role !== 'platform_admin' || more) && tools.map(({ label, screen }) => (
            <TouchableOpacity key={screen} style={[styles.navTile, { backgroundColor: c.card }]}
              onPress={() => navigation.navigate(screen)} activeOpacity={0.8}>
              <Text style={[styles.navTileText, { color: c.text }]}>{label}</Text>
              <Text style={[styles.navArrow, { color: c.sub }]}>›</Text>
            </TouchableOpacity>
          ))}
        </ScrollView>
      )}

      {/* Bottom nav */}
      <View style={[styles.bottomNav, { backgroundColor: c.card, borderTopColor: c.border }]}>
        {[
          { icon: '⌂', label: 'Home', active: true, onPress: () => {} },
          { icon: '▦', label: 'Properties', onPress: () => navigation.navigate('Properties') },
          { icon: '♟', label: 'Tenants', onPress: () => navigation.navigate('Tenants') },
          { icon: '⚒', label: 'Repairs', onPress: () => navigation.navigate('Maintenance') },
          { icon: '•••', label: 'More', onPress: () => setMore(true) },
        ].map(t => (
          <TouchableOpacity key={t.label} style={styles.bottomTab} onPress={t.onPress} activeOpacity={0.8}>
            <Text style={[styles.bottomIcon, { color: t.active ? GOLD : c.sub }]}>{t.icon}</Text>
            <Text style={[styles.bottomLabel, { color: t.active ? GOLD : c.sub }]}>{t.label}</Text>
          </TouchableOpacity>
        ))}
      </View>
    </View>
  );
}

// Platform admin: every client, and under each one their buildings with the tenants inside.
function ClientsBlock({ navigation, reloadKey, c }) {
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
        <Text style={[styles.sectionLabel, { marginTop: 0, marginBottom: 0, color: c.text }]}>Clients{rows ? ` (${rows.length})` : ''}</Text>
        <TouchableOpacity onPress={() => setAdding(true)}><Text style={styles.addLink}>+ Add client</Text></TouchableOpacity>
      </View>
      {rows === null ? <ActivityIndicator color={GOLD} style={{ marginVertical: 20 }} /> :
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
              <View style={{ paddingHorizontal: 10, paddingBottom: 6, backgroundColor: c.card, borderBottomLeftRadius: 24, borderBottomRightRadius: 24 }}>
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
  container: { flex: 1 },
  logoutBtn: { fontSize: 13, color: estateCoreHeaderColors.CREAM },
  avatar: { width: 40, height: 40, borderRadius: 20, backgroundColor: GOLD, alignItems: 'center', justifyContent: 'center' },
  avatarText: { color: BLACK, fontWeight: '800', fontSize: 15 },
  scroll: { padding: 18, paddingBottom: 34 },
  pausedText: { color: 'rgb(179,55,47)', fontSize: 14, marginBottom: 12, lineHeight: 20 },
  planBanner: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', borderWidth: 1, borderRadius: 16, padding: 14, marginBottom: 14 },
  planBannerText: { fontWeight: '700', fontSize: 14, flex: 1 },
  planBannerArrow: { color: GOLD, fontSize: 20 },
  hero: { backgroundColor: GOLD_SOFT, borderRadius: 28, padding: 22, marginBottom: 14 },
  heroLabel: { color: BLACK, fontSize: 13, fontWeight: '800', letterSpacing: 1.2 },
  heroRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-end', marginTop: 8 },
  heroAmount: { color: BLACK, fontSize: 52, fontWeight: '900' },
  heroSide: { color: BLACK, fontSize: 17, fontWeight: '800', textAlign: 'right', lineHeight: 22 },
  heroTrack: { height: 9, borderRadius: 5, backgroundColor: 'rgba(0,0,0,0.18)', marginTop: 16, overflow: 'hidden' },
  heroFill: { height: 9, borderRadius: 5, backgroundColor: BLACK },
  askCard: { backgroundColor: BLACK, borderRadius: 22, padding: 16, flexDirection: 'row', alignItems: 'center', gap: 13, marginBottom: 22 },
  askIcon: { width: 46, height: 46, borderRadius: 23, backgroundColor: GOLD, alignItems: 'center', justifyContent: 'center' },
  askIconText: { color: BLACK, fontSize: 22, fontWeight: '800' },
  askTitle: { color: 'rgb(255,255,255)', fontSize: 17, fontWeight: '800' },
  askSub: { color: 'rgb(210,190,140)', fontSize: 13, marginTop: 3 },
  askArrow: { color: GOLD_SOFT, fontSize: 26, fontWeight: '700' },
  heading: { fontSize: 21, fontWeight: '800', marginBottom: 12, marginTop: 4 },
  quickRow: { flexDirection: 'row', gap: 10, marginBottom: 22 },
  quickCard: { flex: 1, borderRadius: 22, paddingVertical: 16, alignItems: 'center', gap: 9 },
  quickIcon: { width: 52, height: 52, borderRadius: 16, backgroundColor: BLACK, alignItems: 'center', justifyContent: 'center' },
  quickIconText: { color: GOLD_SOFT, fontSize: 24, fontWeight: '800' },
  quickLabel: { fontSize: 13, fontWeight: '700' },
  row: { flexDirection: 'row', gap: 12, marginBottom: 12 },
  statCard: { flex: 1, borderRadius: 24, padding: 18, flexDirection: 'row', gap: 12, minHeight: 118 },
  statBar: { width: 5, borderRadius: 3, backgroundColor: GOLD },
  statLabel: { fontSize: 12, fontWeight: '700', letterSpacing: 1 },
  statValue: { fontSize: 38, fontWeight: '900', marginTop: 4 },
  statSub: { fontSize: 13, marginTop: 3 },
  sectionLabel: { fontSize: 20, fontWeight: '800', color: 'rgb(17,17,17)', marginBottom: 10, marginTop: 16 },
  clientsHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 14, marginBottom: 10 },
  addLink: { color: 'rgb(151,119,28)', fontSize: 15, fontWeight: '800' },
  emptyText: { color: 'rgb(100,100,100)', fontSize: 13, marginBottom: 10 },
  clientCard: { backgroundColor: BLACK, borderRadius: 24, marginBottom: 12, overflow: 'hidden' },
  clientRow: { flexDirection: 'row', alignItems: 'center', padding: 18 },
  clientName: { fontSize: 18, fontWeight: '800', color: 'rgb(255,255,255)' },
  clientSub: { fontSize: 13, color: 'rgb(205,205,205)', marginTop: 4 },
  openBtn: { backgroundColor: GOLD_SOFT, borderRadius: 999, paddingHorizontal: 16, paddingVertical: 9, marginLeft: 10 },
  openText: { color: BLACK, fontWeight: '800', fontSize: 14 },
  navTile: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', padding: 18, borderRadius: 18, marginBottom: 10 },
  navTileText: { fontSize: 16, fontWeight: '600' },
  navArrow: { fontSize: 22 },
  moreBtn: { paddingVertical: 12, marginTop: 8 },
  moreText: { fontSize: 16, fontWeight: '700' },
  bottomNav: { flexDirection: 'row', borderTopWidth: 1, paddingTop: 8, paddingBottom: 14 },
  bottomTab: { flex: 1, alignItems: 'center', gap: 2 },
  bottomIcon: { fontSize: 21, fontWeight: '800' },
  bottomLabel: { fontSize: 12, fontWeight: '700' },
});
