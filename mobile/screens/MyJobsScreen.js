// A maintenance person's home screen: only the jobs assigned to them.
import React, { useCallback, useEffect, useState } from 'react';
import { View, Text, StyleSheet, FlatList, TouchableOpacity, ActivityIndicator, Alert, RefreshControl, Linking } from 'react-native';
import { myJobsService } from '../api/services';
import { authService } from '../api/AuthService';
import ThemeToggle from '../components/ThemeToggle';

export default function MyJobsScreen({ navigation }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [all, setAll] = useState(false);

  const load = useCallback(async () => {
    try { setRows(await myJobsService.list(all)); } catch (e) { Alert.alert('Could not load', e.message); }
    finally { setLoading(false); }
  }, [all]);
  useEffect(() => { load(); }, [load]);

  const set = (id, st) => myJobsService.setStatus(id, st).then(load).catch(e => Alert.alert('Error', e.message));
  const logout = async () => { await authService.logout(); navigation.replace('Login'); };

  return (
    <View style={s.container}>
      <View style={s.header}>
        <Text style={s.title}>My jobs</Text>
        <View style={{ flexDirection: 'row', alignItems: 'center' }}><ThemeToggle /><TouchableOpacity onPress={() => navigation.navigate('ChangePassword')} style={{ marginRight: 14 }}><Text style={s.out}>Password</Text></TouchableOpacity><TouchableOpacity onPress={logout}><Text style={s.out}>Log out</Text></TouchableOpacity></View>
      </View>
      <TouchableOpacity onPress={() => navigation.navigate('Assistant')} activeOpacity={0.85}
        style={{ backgroundColor: 'rgb(10,10,10)', borderRadius: 16, marginHorizontal: 16, marginTop: 14, padding: 14, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
        <View style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: 'rgb(217,164,32)', alignItems: 'center', justifyContent: 'center' }}>
          <Text style={{ color: 'rgb(10,10,10)', fontSize: 19, fontWeight: '800' }}>✦</Text>
        </View>
        <View style={{ flex: 1 }}>
          <Text style={{ color: 'rgb(255,255,255)', fontWeight: '800', fontSize: 15 }}>Ask EstateCore</Text>
          <Text style={{ color: 'rgb(210,190,140)', fontSize: 12, marginTop: 2 }}>Type “my jobs”, “start 12”, “done 12” — no forms</Text>
        </View>
        <Text style={{ color: 'rgb(240,199,94)', fontSize: 22, fontWeight: '700' }}>›</Text>
      </TouchableOpacity>
      <View style={s.tabs}>
        <TouchableOpacity onPress={() => setAll(false)}><Text style={[s.tab, !all && s.tabOn]}>Open</Text></TouchableOpacity>
        <TouchableOpacity onPress={() => setAll(true)}><Text style={[s.tab, all && s.tabOn]}>All</Text></TouchableOpacity>
      </View>
      {loading ? <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" /> : (
        <FlatList data={rows} keyExtractor={(r) => String(r.id)} contentContainerStyle={{ padding: 16 }}
          refreshControl={<RefreshControl refreshing={false} onRefresh={load} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={s.empty}>No jobs assigned to you right now.</Text>}
          renderItem={({ item }) => (
            <View style={s.card}>
              <View style={s.row}><Text style={s.name}>{item.title}</Text><Text style={s.st}>{item.status}</Text></View>
              <Text style={s.sub}>{item.property}{item.unit ? ` · Unit ${item.unit}` : ''}</Text>
              {!!item.address && <Text style={s.sub}>{item.address}</Text>}
              {!!item.description && <Text style={s.desc}>{item.description}</Text>}
              <Text style={s.sub}>Resident: {item.tenant_name || '—'}{item.tenant_phone ? `  ·  ${item.tenant_phone}` : ''}</Text>
              <View style={s.btns}>
                {!!item.tenant_phone && <TouchableOpacity style={s.b2} onPress={() => Linking.openURL(`tel:${item.tenant_phone}`)}><Text style={s.b2t}>Call</Text></TouchableOpacity>}
                {item.status === 'Pending' && <TouchableOpacity style={s.b} onPress={() => set(item.id, 'in_progress')}><Text style={s.bt}>Start</Text></TouchableOpacity>}
                {item.status !== 'Resolved' && <TouchableOpacity style={s.b} onPress={() => set(item.id, 'resolved')}><Text style={s.bt}>Mark done</Text></TouchableOpacity>}
              </View>
            </View>
          )} />
      )}
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  title: { fontSize: 20, fontWeight: '700', color: '#e2e8f0' },
  out: { color: '#64748b', fontSize: 14 },
  tabs: { flexDirection: 'row', gap: 20, paddingHorizontal: 20, paddingTop: 14 },
  tab: { color: '#64748b', fontSize: 14, paddingBottom: 4 }, tabOn: { color: '#4f8ef7', fontWeight: '700' },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 16, marginBottom: 10, borderWidth: 1, borderColor: '#1e2130' },
  row: { flexDirection: 'row', justifyContent: 'space-between' },
  name: { fontSize: 15, fontWeight: '600', color: '#e2e8f0', flex: 1 }, st: { color: '#f59e0b', fontSize: 12, fontWeight: '700' },
  sub: { fontSize: 12, color: '#64748b', marginTop: 4 }, desc: { color: '#cbd5e1', fontSize: 13, marginTop: 8 },
  btns: { flexDirection: 'row', gap: 10, marginTop: 12 },
  b: { backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 }, bt: { color: '#fff', fontWeight: '600', fontSize: 13 },
  b2: { borderWidth: 1, borderColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 }, b2t: { color: '#4f8ef7', fontWeight: '600', fontSize: 13 },
  empty: { textAlign: 'center', color: '#475569', marginTop: 60, fontSize: 15 },
});
