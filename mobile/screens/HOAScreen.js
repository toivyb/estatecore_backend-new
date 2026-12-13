// mobile/screens/HOAScreen.js
// HOA admin: unpaid dues, violations, architectural requests, notices.
import React, { useCallback, useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity,
  RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { hoaService } from '../api/services';

const TABS = ['Dues', 'Violations', 'Requests', 'Notices'];
const money = (n) => `$${Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export default function HOAScreen() {
  const [tab, setTab] = useState('Dues');
  const [rows, setRows] = useState([]);
  const [delinq, setDelinq] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      let data = [];
      if (tab === 'Dues') {
        const [a, d] = await Promise.all([hoaService.assessments('unpaid'), hoaService.delinquency()]);
        data = a; setDelinq(d);
      } else if (tab === 'Violations') data = await hoaService.violations();
      else if (tab === 'Requests') data = await hoaService.requests('pending');
      else data = await hoaService.announcements();
      setRows(Array.isArray(data) ? data : []);
    } catch (err) {
      if (err.message !== 'SESSION_EXPIRED') Alert.alert('Could not load', err.message);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [tab]);

  useEffect(() => { load(); }, [load]);

  const act = async (fn) => {
    try { await fn(); load(true); } catch (err) { Alert.alert('Error', err.message); }
  };

  const renderItem = ({ item }) => {
    if (tab === 'Dues') {
      return (
        <View style={styles.card}>
          <View style={styles.row}><Text style={styles.title}>{item.description}</Text><Text style={styles.amount}>{money(item.balance)}</Text></View>
          <Text style={[styles.meta, item.overdue && { color: '#f87171' }]}>
            Due {item.due_date}{item.overdue ? '  ·  overdue' : ''}
          </Text>
        </View>
      );
    }
    if (tab === 'Violations') {
      return (
        <View style={styles.card}>
          <View style={styles.row}><Text style={styles.title}>{item.category}</Text><Text style={styles.status}>{item.status}</Text></View>
          {item.description ? <Text style={styles.body}>{item.description}</Text> : null}
          {['open', 'warning'].includes(item.status) ? (
            <View style={styles.actions}>
              <TouchableOpacity style={styles.btnGhost} onPress={() => act(() => hoaService.updateViolation(item.id, { status: 'resolved' }))}><Text style={styles.btnGhostText}>Resolve</Text></TouchableOpacity>
              <TouchableOpacity style={styles.btnGhost} onPress={() => act(() => hoaService.updateViolation(item.id, { status: 'dismissed' }))}><Text style={styles.btnGhostText}>Dismiss</Text></TouchableOpacity>
            </View>
          ) : null}
        </View>
      );
    }
    if (tab === 'Requests') {
      return (
        <View style={styles.card}>
          <Text style={styles.title}>{item.title}</Text>
          {item.description ? <Text style={styles.body}>{item.description}</Text> : null}
          <View style={styles.actions}>
            <TouchableOpacity style={styles.btnPrimary} onPress={() => act(() => hoaService.decideRequest(item.id, 'approved'))}><Text style={styles.btnPrimaryText}>Approve</Text></TouchableOpacity>
            <TouchableOpacity style={styles.btnGhost} onPress={() => act(() => hoaService.decideRequest(item.id, 'denied'))}><Text style={styles.btnGhostText}>Deny</Text></TouchableOpacity>
          </View>
        </View>
      );
    }
    return (
      <View style={styles.card}>
        <Text style={styles.title}>{item.kind === 'meeting' ? '📅 ' : '📢 '}{item.title}</Text>
        {item.meeting_at ? <Text style={styles.meta}>{new Date(item.meeting_at).toLocaleString()}{item.location ? `  ·  ${item.location}` : ''}</Text> : null}
        {item.body ? <Text style={styles.body}>{item.body}</Text> : null}
      </View>
    );
  };

  return (
    <View style={styles.container}>
      <View style={styles.header}><Text style={styles.headerTitle}>HOA</Text></View>
      <View style={styles.tabs}>
        {TABS.map((t) => (
          <TouchableOpacity key={t} style={[styles.tab, tab === t && styles.tabActive]} onPress={() => setTab(t)}>
            <Text style={[styles.tabText, tab === t && styles.tabTextActive]}>{t}</Text>
          </TouchableOpacity>
        ))}
      </View>
      {tab === 'Dues' && delinq ? (
        <View style={styles.banner}><Text style={styles.bannerVal}>{money(delinq.total)}</Text><Text style={styles.bannerLabel}>delinquent across {delinq.members.length} member(s)</Text></View>
      ) : null}
      {loading ? (
        <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" />
      ) : (
        <FlatList
          data={rows}
          keyExtractor={(r) => String(r.id)}
          renderItem={renderItem}
          contentContainerStyle={styles.list}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); load(true); }} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={styles.empty}>Nothing here</Text>}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  headerTitle: { fontSize: 20, fontWeight: '700', color: '#e2e8f0' },
  tabs: { flexDirection: 'row', gap: 8, padding: 14, backgroundColor: '#13161f' },
  tab: { paddingHorizontal: 12, paddingVertical: 6, borderRadius: 8, backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450' },
  tabActive: { backgroundColor: '#1e3a5f', borderColor: '#4f8ef7' },
  tabText: { fontSize: 12, color: '#64748b', fontWeight: '500' },
  tabTextActive: { color: '#4f8ef7' },
  banner: { margin: 16, marginBottom: 0, padding: 16, borderRadius: 12, backgroundColor: '#13161f', borderLeftWidth: 3, borderLeftColor: '#f87171' },
  bannerVal: { fontSize: 24, fontWeight: '700', color: '#e2e8f0' },
  bannerLabel: { fontSize: 12, color: '#64748b', marginTop: 2 },
  list: { padding: 16, paddingBottom: 40 },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 16, marginBottom: 10, borderWidth: 1, borderColor: '#1e2130' },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  title: { fontSize: 15, fontWeight: '600', color: '#e2e8f0', flex: 1, marginRight: 8 },
  amount: { fontSize: 15, fontWeight: '700', color: '#f59e0b' },
  status: { fontSize: 12, color: '#64748b', textTransform: 'capitalize' },
  meta: { fontSize: 12, color: '#64748b', marginTop: 4 },
  body: { fontSize: 13, color: '#94a3b8', marginTop: 6, lineHeight: 18 },
  actions: { flexDirection: 'row', gap: 10, marginTop: 12 },
  btnPrimary: { backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 },
  btnPrimaryText: { color: '#fff', fontWeight: '600', fontSize: 13 },
  btnGhost: { borderRadius: 8, borderWidth: 1, borderColor: '#2e3450', paddingHorizontal: 14, paddingVertical: 8 },
  btnGhostText: { color: '#94a3b8', fontSize: 13 },
  empty: { textAlign: 'center', color: '#475569', marginTop: 60, fontSize: 15 },
});
