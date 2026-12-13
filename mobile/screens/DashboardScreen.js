// mobile/screens/DashboardScreen.js
import React, { useEffect, useState, useCallback } from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity,
  RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { dashboardService } from '../api/services';
import { authService } from '../api/AuthService';
import ThemeToggle from '../components/ThemeToggle';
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
  useEffect(() => { authService.getUser().then(u => setRole(u && u.role)).catch(() => {}); }, []);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await dashboardService.getMetrics();
      setMetrics(data);
    } catch (err) {
      if (err.message !== 'SESSION_EXPIRED') {
        Alert.alert('Could not load dashboard', err.message);
      }
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const onRefresh = () => { setRefreshing(true); load(true); };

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

          {/* Nav tiles */}
          <Text style={styles.sectionLabel}>Manage</Text>
          {[
            { label: '🏢  Properties',    screen: 'Properties',     color: '#1e2a45' },
            { label: '👥  Tenants',       screen: 'Tenants',        color: '#1a2e25' },
            { label: '🔧  Maintenance',   screen: 'Maintenance',    color: '#2a1f1f' },
            { label: '🚗  Gate Access',   screen: 'GateAccess',     color: '#1f1f2a' },
            { label: '📋  Leases',        screen: 'Leases',         color: '#1e2130' },
            { label: '📢  Broadcast',     screen: 'Broadcast',      color: '#1f1a2a' },
            { label: '📊  Reports',       screen: 'Reports',        color: '#1a2a20' },
            { label: '🔔  Notifications', screen: 'Notifications',  color: '#2a1f1a' },
            { label: '🏘️  HOA',            screen: 'HOA',            color: '#1f2a2a' },
            { label: '🎥  Security',       screen: 'Security',       color: '#2a1a1a' },
            { label: '🤖  AI Insights',   screen: 'AIInsights',     color: '#1a1f35' },
            ...(role === 'platform_admin' ? [{ label: '🏛️  Clients', screen: 'Clients', color: '#1e2a45' }] : []),
            ...(role === 'super_admin' || role === 'platform_admin' ? [
              { label: '🧑‍💼  Team logins',   screen: 'Users',          color: '#1e2a45' },
              { label: '⚙️  Settings',      screen: 'Settings',       color: '#1a1f35' },
              { label: '🧾  Activity log',  screen: 'Audit',          color: '#1a1f35' },
            ] : []),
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

const styles = StyleSheet.create({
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
});
