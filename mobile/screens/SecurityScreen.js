// mobile/screens/SecurityScreen.js
// Camera event feed pushed by on-site connectors: filter by severity, acknowledge or dismiss.
import React, { useCallback, useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity, Image,
  RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { fileUrl } from '../utils/fileUrl';
import { securityService } from '../api/services';

const SEV_COLOR = { high: '#f87171', medium: '#f59e0b', low: '#475569' };
const FILTERS = [
  { key: 'high', label: 'High' },
  { key: 'medium', label: 'Medium' },
  { key: 'all', label: 'All' },
];

export default function SecurityScreen({ navigation }) {
  const [filter, setFilter] = useState('high');
  const [events, setEvents] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const params = { limit: 100 };
      if (filter !== 'all') params.severity = filter;
      const [ev, sum] = await Promise.all([securityService.events(params), securityService.summary()]);
      setEvents(Array.isArray(ev) ? ev : []);
      setSummary(sum);
    } catch (err) {
      if (err.message !== 'SESSION_EXPIRED') Alert.alert('Could not load events', err.message);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [filter]);

  useEffect(() => { load(); }, [load]);

  const review = async (id, status) => {
    try {
      await securityService.review(id, status);
      setEvents((list) => list.map((e) => (e.id === id ? { ...e, status } : e)));
    } catch (err) {
      Alert.alert('Error', err.message);
    }
  };

  const renderItem = ({ item }) => (
    <View style={[styles.card, { borderLeftColor: SEV_COLOR[item.severity] || '#475569' }]}>
      <View style={styles.cardTop}>
        <Text style={styles.cardTitle} numberOfLines={2}>{item.summary || item.kind}</Text>
        <Text style={[styles.sev, { color: SEV_COLOR[item.severity] }]}>{item.severity}</Text>
      </View>
      {item.snapshot_url ? <Image source={{ uri: fileUrl(item.snapshot_url) }} style={styles.snap} resizeMode="cover" /> : null}
      <Text style={styles.meta}>
        {new Date(item.occurred_at).toLocaleString()}
        {item.confidence != null ? `  ·  ${Math.round(item.confidence * 100)}% confidence` : ''}
      </Text>
      {item.status === 'new' ? (
        <View style={styles.actions}>
          <TouchableOpacity style={styles.btnPrimary} onPress={() => review(item.id, 'acknowledged')}>
            <Text style={styles.btnPrimaryText}>Acknowledge</Text>
          </TouchableOpacity>
          <TouchableOpacity style={styles.btnGhost} onPress={() => review(item.id, 'dismissed')}>
            <Text style={styles.btnGhostText}>Dismiss</Text>
          </TouchableOpacity>
        </View>
      ) : (
        <Text style={styles.reviewed}>{item.status}</Text>
      )}
    </View>
  );

  return (
    <View style={styles.container}>
      <View style={[styles.header, { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }]}>
        <Text style={styles.headerTitle}>Security</Text>
        <TouchableOpacity onPress={() => navigation.navigate('Cameras')} style={{ backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 }}>
          <Text style={{ color: '#fff', fontWeight: '700' }}>Cameras</Text>
        </TouchableOpacity>
      </View>
      {summary ? (
        <View style={styles.summaryRow}>
          <View style={styles.sumCard}><Text style={[styles.sumVal, { color: '#f87171' }]}>{summary.last_24h.unreviewed_high}</Text><Text style={styles.sumLabel}>High, unreviewed</Text></View>
          <View style={styles.sumCard}><Text style={styles.sumVal}>{summary.last_24h.total}</Text><Text style={styles.sumLabel}>Events (24h)</Text></View>
          <View style={styles.sumCard}><Text style={[styles.sumVal, { color: summary.cameras.offline ? '#f59e0b' : '#34d399' }]}>{summary.cameras.offline}</Text><Text style={styles.sumLabel}>Cameras offline</Text></View>
        </View>
      ) : null}
      <View style={styles.filterRow}>
        {FILTERS.map((f) => (
          <TouchableOpacity key={f.key} style={[styles.tab, filter === f.key && styles.tabActive]} onPress={() => setFilter(f.key)}>
            <Text style={[styles.tabText, filter === f.key && styles.tabTextActive]}>{f.label}</Text>
          </TouchableOpacity>
        ))}
      </View>
      {loading ? (
        <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" />
      ) : (
        <FlatList
          data={events}
          keyExtractor={(e) => String(e.id)}
          renderItem={renderItem}
          contentContainerStyle={styles.list}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); load(true); }} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={styles.empty}>No events</Text>}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  headerTitle: { fontSize: 20, fontWeight: '700', color: '#e2e8f0' },
  summaryRow: { flexDirection: 'row', gap: 10, padding: 14, backgroundColor: '#13161f' },
  sumCard: { flex: 1, backgroundColor: '#1a1d27', borderRadius: 10, padding: 12 },
  sumVal: { fontSize: 22, fontWeight: '700', color: '#e2e8f0' },
  sumLabel: { fontSize: 11, color: '#64748b', marginTop: 2 },
  filterRow: { flexDirection: 'row', gap: 8, paddingHorizontal: 14, paddingBottom: 12, backgroundColor: '#13161f' },
  tab: { paddingHorizontal: 12, paddingVertical: 6, borderRadius: 8, backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450' },
  tabActive: { backgroundColor: '#1e3a5f', borderColor: '#4f8ef7' },
  tabText: { fontSize: 12, color: '#64748b', fontWeight: '500' },
  tabTextActive: { color: '#4f8ef7' },
  list: { padding: 16, paddingBottom: 40 },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 14, marginBottom: 10, borderWidth: 1, borderColor: '#1e2130', borderLeftWidth: 3 },
  cardTop: { flexDirection: 'row', justifyContent: 'space-between', marginBottom: 8 },
  cardTitle: { fontSize: 15, fontWeight: '600', color: '#e2e8f0', flex: 1, marginRight: 8 },
  sev: { fontSize: 12, fontWeight: '700', textTransform: 'uppercase' },
  snap: { width: '100%', height: 160, borderRadius: 8, marginBottom: 8, backgroundColor: '#1a1d27' },
  meta: { fontSize: 12, color: '#64748b' },
  actions: { flexDirection: 'row', gap: 10, marginTop: 12 },
  btnPrimary: { backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 },
  btnPrimaryText: { color: '#fff', fontWeight: '600', fontSize: 13 },
  btnGhost: { borderRadius: 8, borderWidth: 1, borderColor: '#2e3450', paddingHorizontal: 14, paddingVertical: 8 },
  btnGhostText: { color: '#94a3b8', fontSize: 13 },
  reviewed: { marginTop: 10, fontSize: 12, color: '#475569', textTransform: 'capitalize' },
  empty: { textAlign: 'center', color: '#475569', marginTop: 60, fontSize: 15 },
});
