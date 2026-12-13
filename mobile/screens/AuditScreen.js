// Activity log (account owner): who did what, and when.
import React, { useCallback, useEffect, useState } from 'react';
import { View, Text, StyleSheet, FlatList, TouchableOpacity, ActivityIndicator, Alert, RefreshControl } from 'react-native';
import { auditService } from '../api/services';

const when = (iso) => { try { return new Date(iso + (iso.endsWith('Z') ? '' : 'Z')).toLocaleString(); } catch { return iso || ''; } };
const detailText = (d) => Object.entries(d || {}).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${String(v).slice(0, 40)}`).join(' · ');

export default function AuditScreen({ navigation }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    try { setRows(await auditService.list()); } catch (e) { Alert.alert('Could not load', e.message); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);
  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title}>Activity log</Text>
        <View style={{ width: 50 }} />
      </View>
      {loading ? <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" /> : (
        <FlatList data={rows} keyExtractor={(r) => String(r.id)} contentContainerStyle={{ padding: 16 }}
          refreshControl={<RefreshControl refreshing={false} onRefresh={load} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={s.empty}>Nothing recorded yet.</Text>}
          renderItem={({ item }) => (
            <View style={s.card}>
              <Text style={s.name}>{item.label}</Text>
              <Text style={s.sub}>{item.by} · {when(item.at)}</Text>
              {!!detailText(item.detail) && <Text style={s.sub}>{detailText(item.detail)}</Text>}
            </View>
          )} />
      )}
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  back: { color: '#4f8ef7', fontSize: 15 }, title: { fontSize: 18, fontWeight: '700', color: '#e2e8f0' },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 14, marginBottom: 10, borderWidth: 1, borderColor: '#1e2130' },
  name: { fontSize: 15, fontWeight: '600', color: '#e2e8f0' }, sub: { fontSize: 12, color: '#64748b', marginTop: 4 },
  empty: { textAlign: 'center', color: '#475569', marginTop: 60, fontSize: 15 },
});
