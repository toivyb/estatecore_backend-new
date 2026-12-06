/**
 * LeasesScreen (Admin)
 * Shows all active leases with expiry alerts. Tap to view/edit.
 */
import React, { useState, useCallback } from 'react';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity,
  RefreshControl, Alert,
} from 'react-native';
import { leaseService } from '../api/services';

const daysUntil = (dateStr) => {
  if (!dateStr) return null;
  const diff = new Date(dateStr) - new Date();
  return Math.ceil(diff / 86400000);
};

const LeaseCard = ({ item, onPress }) => {
  const days   = daysUntil(item.end_date);
  const expiry = item.end_date
    ? new Date(item.end_date).toLocaleDateString()
    : 'Month-to-month';

  let badge = null;
  if (days !== null && days <= 30 && days >= 0) {
    badge = { label: `Expires in ${days}d`, color: '#f59e0b' };
  } else if (days !== null && days < 0) {
    badge = { label: 'Expired', color: '#f87171' };
  }

  return (
    <TouchableOpacity style={styles.card} onPress={() => onPress(item)}>
      <View style={styles.cardTop}>
        <Text style={styles.tenantName}>{item.tenant_name}</Text>
        {badge && (
          <View style={[styles.badge, { backgroundColor: badge.color + '22',
            borderColor: badge.color }]}>
            <Text style={[styles.badgeText, { color: badge.color }]}>{badge.label}</Text>
          </View>
        )}
      </View>
      <Text style={styles.sub}>{item.property} {item.unit ? `· Unit ${item.unit}` : ''}</Text>
      <View style={styles.row}>
        <Text style={styles.meta}>💰 ${item.monthly_rent?.toLocaleString()}/mo</Text>
        <Text style={styles.meta}>📅 Ends: {expiry}</Text>
      </View>
    </TouchableOpacity>
  );
};

export default function LeasesScreen({ navigation }) {
  const [leases,    setLeases]    = useState([]);
  const [expiring,  setExpiring]  = useState([]);
  const [refreshing, setRefreshing] = useState(false);
  const [tab,       setTab]       = useState('active');

  const load = useCallback(async (pull = false) => {
    if (pull) setRefreshing(true);
    try {
      const [all, exp] = await Promise.all([
        leaseService.getAll(),
        leaseService.getExpiring(30),
      ]);
      setLeases(all);
      setExpiring(exp);
    } catch (e) {
      console.error(e);
    } finally {
      setRefreshing(false);
    }
  }, []);

  React.useEffect(() => { load(); }, [load]);

  const data = tab === 'expiring' ? expiring : leases;

  return (
    <View style={styles.container}>
      {/* Alert banner */}
      {expiring.length > 0 && (
        <TouchableOpacity
          style={styles.alertBanner}
          onPress={() => setTab('expiring')}
        >
          <Text style={styles.alertText}>
            ⚠️ {expiring.length} lease{expiring.length > 1 ? 's' : ''} expiring within 30 days
          </Text>
        </TouchableOpacity>
      )}

      {/* Tabs */}
      <View style={styles.tabs}>
        {['active', 'expiring'].map(t => (
          <TouchableOpacity
            key={t}
            style={[styles.tab, tab === t && styles.tabActive]}
            onPress={() => setTab(t)}
          >
            <Text style={[styles.tabText, tab === t && styles.tabTextActive]}>
              {t === 'active'
                ? `All Leases (${leases.length})`
                : `⚠️ Expiring (${expiring.length})`}
            </Text>
          </TouchableOpacity>
        ))}
      </View>

      <FlatList
        data={data}
        keyExtractor={i => String(i.id)}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={() => load(true)}
            tintColor="#4f8ef7" />
        }
        ListEmptyComponent={
          <Text style={styles.empty}>No leases found</Text>
        }
        contentContainerStyle={styles.list}
        renderItem={({ item }) => (
          <LeaseCard
            item={item}
            onPress={(l) => navigation.navigate('LeaseDetail', { lease: l })}
          />
        )}
      />

      <TouchableOpacity
        style={styles.fab}
        onPress={() => navigation.navigate('LeaseDetail', { lease: null })}
      >
        <Text style={styles.fabText}>+ New Lease</Text>
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  container:     { flex: 1, backgroundColor: '#0f1117' },
  alertBanner:   { backgroundColor: '#f59e0b22', borderBottomWidth: 1,
                   borderBottomColor: '#f59e0b', paddingVertical: 10, paddingHorizontal: 16 },
  alertText:     { color: '#f59e0b', fontSize: 13, fontWeight: '600' },
  tabs:          { flexDirection: 'row', backgroundColor: '#13161f',
                   borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  tab:           { flex: 1, paddingVertical: 12, alignItems: 'center' },
  tabActive:     { borderBottomWidth: 2, borderBottomColor: '#4f8ef7' },
  tabText:       { color: '#475569', fontSize: 13 },
  tabTextActive: { color: '#4f8ef7', fontWeight: '600' },
  list:          { padding: 16 },
  card:          { backgroundColor: '#13161f', borderRadius: 12, padding: 16,
                   marginBottom: 10, borderWidth: 1, borderColor: '#1e2130' },
  cardTop:       { flexDirection: 'row', justifyContent: 'space-between',
                   alignItems: 'center', marginBottom: 4 },
  tenantName:    { color: '#e2e8f0', fontSize: 16, fontWeight: '600' },
  sub:           { color: '#94a3b8', fontSize: 13, marginBottom: 10 },
  row:           { flexDirection: 'row', justifyContent: 'space-between' },
  meta:          { color: '#64748b', fontSize: 13 },
  badge:         { borderRadius: 6, borderWidth: 1, paddingHorizontal: 8, paddingVertical: 3 },
  badgeText:     { fontSize: 11, fontWeight: '600' },
  empty:         { color: '#475569', textAlign: 'center', paddingTop: 60 },
  fab:           { position: 'absolute', bottom: 24, right: 20, backgroundColor: '#4f8ef7',
                   borderRadius: 24, paddingHorizontal: 20, paddingVertical: 14,
                   elevation: 6, shadowColor: '#4f8ef7', shadowOpacity: 0.5, shadowRadius: 8 },
  fabText:       { color: '#fff', fontWeight: '700', fontSize: 15 },
});
