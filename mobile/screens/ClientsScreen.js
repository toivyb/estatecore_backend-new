// Clients (platform admin): every customer organisation, with its properties and tenants one tap away.
import React, { useCallback, useEffect, useState } from 'react';
import { View, Text, StyleSheet, FlatList, TouchableOpacity, TextInput, ActivityIndicator, Alert, RefreshControl } from 'react-native';
import { clientService } from '../api/services';
import FormModal from '../components/FormModal';
import { Chips } from '../components/Pickers';

export default function ClientsScreen({ navigation }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [adding, setAdding] = useState(false);

  const load = useCallback(async (silent) => {
    if (!silent) setLoading(true);
    try { setRows(await clientService.list()); }
    catch (e) { Alert.alert('Could not load', e.message); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => navigation.addListener('focus', () => load(true)), [navigation, load]);

  const shown = rows.filter(c => (c.name + ' ' + c.owners.map(o => o.email).join(' ')).toLowerCase().includes(search.toLowerCase()));

  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title}>Clients</Text>
        <TouchableOpacity onPress={() => setAdding(true)}><Text style={s.back}>+ Add</Text></TouchableOpacity>
      </View>
      <View style={{ padding: 14, backgroundColor: '#13161f' }}>
        <TextInput style={s.search} placeholder="Search clients…" placeholderTextColor="#475569" value={search} onChangeText={setSearch} />
      </View>
      {loading ? <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" /> : (
        <FlatList data={shown} keyExtractor={(r) => String(r.id)} contentContainerStyle={{ padding: 16 }}
          refreshControl={<RefreshControl refreshing={false} onRefresh={() => load(true)} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={s.empty}>No clients yet. Tap + Add.</Text>}
          renderItem={({ item }) => (
            <TouchableOpacity style={s.card} onPress={() => navigation.navigate('ClientDetail', { id: item.id, name: item.name })}>
              <View style={{ flex: 1 }}>
                <Text style={s.name}>{item.name}</Text>
                <Text style={s.sub}>{item.properties} properties · {item.tenants} tenants</Text>
                <Text style={s.sub}>{item.owners.length ? `Owner: ${item.owners[0].email}` : 'No owner login yet'}</Text>
              </View>
              <Text style={s.arrow}>›</Text>
            </TouchableOpacity>
          )} />
      )}
      <FormModal visible={adding} title="Add client" submitLabel="Add client"
        fields={[
          { key: 'name', label: 'Client / company name', required: true },
          { key: 'owner_name', label: 'Owner name', placeholder: 'optional' },
          { key: 'owner_email', label: 'Owner login email', keyboard: 'email-address', placeholder: 'optional, lets them log in' },
          { key: 'owner_password', label: 'Owner temporary password (12+ characters)', secure: true, placeholder: 'needed if you add an email' },
          { key: 'plan', label: 'Plan (starts with the free trial)', type: 'custom', render: (val, set) => (
            <Chips options={[['essentials', 'Essentials'], ['access', 'Access'], ['complete', 'Complete'], ['free', 'Free (no plan)']].map(([key, label]) => ({ key, label }))}
              value={val || 'essentials'} onChange={set} />) },
        ]}
        onClose={() => setAdding(false)}
        onSubmit={async (v) => {
          const c = await clientService.create({ name: v.name, owner_name: v.owner_name || '', owner_email: v.owner_email || '', owner_password: v.owner_password || '', plan: v.plan || 'essentials' });
          await load(true);
          navigation.navigate('ClientDetail', { id: c.id, name: c.name });
        }} />
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  back: { color: '#4f8ef7', fontSize: 15 }, title: { fontSize: 18, fontWeight: '700', color: '#e2e8f0' },
  search: { backgroundColor: '#1a1d27', borderRadius: 10, paddingHorizontal: 14, paddingVertical: 10, color: '#e2e8f0', fontSize: 14, borderWidth: 1, borderColor: '#2e3450' },
  card: { flexDirection: 'row', alignItems: 'center', backgroundColor: '#13161f', borderRadius: 12, padding: 14, marginBottom: 10, borderWidth: 1, borderColor: '#1e2130' },
  name: { fontSize: 16, fontWeight: '700', color: '#e2e8f0' }, sub: { fontSize: 12, color: '#64748b', marginTop: 3 },
  arrow: { fontSize: 24, color: '#475569' },
  empty: { textAlign: 'center', color: '#475569', marginTop: 60, fontSize: 15 },
});
