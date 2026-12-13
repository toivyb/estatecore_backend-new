// mobile/screens/TenantsScreen.js
import React, { useEffect, useState, useCallback } from 'react';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity,
  TextInput, RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { tenantService } from '../api/services';
import FormModal from '../components/FormModal';

export default function TenantsScreen({ navigation }) {
  const [tenants, setTenants] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [search, setSearch] = useState('');
  const [adding, setAdding] = useState(false);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await tenantService.getAll();
      setTenants(Array.isArray(data) ? data : data.tenants || []);
    } catch (err) {
      Alert.alert('Error', err.message);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  // refresh when coming back from a detail screen (e.g. after a delete)
  useEffect(() => navigation.addListener('focus', () => load(true)), [navigation, load]);

  const filtered = tenants.filter(t =>
    t.name?.toLowerCase().includes(search.toLowerCase()) ||
    t.email?.toLowerCase().includes(search.toLowerCase()) ||
    t.unit?.toLowerCase().includes(search.toLowerCase())
  );

  const renderItem = ({ item }) => (
    <TouchableOpacity
      style={styles.card}
      onPress={() => navigation.navigate('TenantDetail', { tenant: item })}
      activeOpacity={0.8}
    >
      <View style={styles.avatar}>
        <Text style={styles.avatarText}>{(item.name || '?')[0].toUpperCase()}</Text>
      </View>
      <View style={styles.info}>
        <Text style={styles.name}>{item.name}</Text>
        <Text style={styles.sub}>{item.email}</Text>
        {item.unit ? <Text style={styles.sub}>Unit {item.unit}</Text> : null}
      </View>
      <View style={styles.right}>
        {item.balance != null && (
          <Text style={[styles.balance, { color: item.balance > 0 ? '#f87171' : '#34d399' }]}>
            {item.balance > 0 ? `$${item.balance} owed` : 'Paid'}
          </Text>
        )}
        <Text style={styles.arrow}>›</Text>
      </View>
    </TouchableOpacity>
  );

  return (
    <View style={styles.container}>
      <View style={[styles.header, { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }]}>
        <Text style={styles.headerTitle}>Tenants</Text>
        <TouchableOpacity onPress={() => setAdding(true)} style={{ backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 }}>
          <Text style={{ color: '#fff', fontWeight: '700' }}>+ Add</Text>
        </TouchableOpacity>
      </View>
      <View style={styles.searchRow}>
        <TextInput
          style={styles.search}
          placeholder="Search by name, email, unit..."
          placeholderTextColor="#475569"
          value={search}
          onChangeText={setSearch}
        />
      </View>

      {loading ? (
        <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" />
      ) : (
        <FlatList
          data={filtered}
          keyExtractor={(item) => String(item.id)}
          renderItem={renderItem}
          contentContainerStyle={styles.list}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); load(true); }} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={styles.empty}>No tenants found</Text>}
        />
      )}
      <FormModal
        visible={adding}
        title="Add tenant"
        submitLabel="Add tenant"
        fields={[
          { key: 'name', label: 'Full name', required: true },
          { key: 'email', label: 'Email', keyboard: 'email-address', required: true },
          { key: 'password', label: 'Temporary password (12+ characters)', secure: true, required: true },
          { key: 'plate', label: 'License plate (for the gate)', placeholder: 'optional' },
        ]}
        onClose={() => setAdding(false)}
        onSubmit={async (v) => {
          if ((v.password || '').length < 12) throw new Error('Password must be at least 12 characters');
          await tenantService.create({ name: v.name, email: v.email, password: v.password, plate: v.plate || '' });
          await load(true);
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: {
    paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14,
    backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130',
  },
  headerTitle: { fontSize: 20, fontWeight: '700', color: '#e2e8f0' },
  searchRow: { padding: 14, backgroundColor: '#13161f' },
  search: {
    backgroundColor: '#1a1d27', borderRadius: 10, paddingHorizontal: 14,
    paddingVertical: 10, color: '#e2e8f0', fontSize: 14,
    borderWidth: 1, borderColor: '#2e3450',
  },
  list: { padding: 16, paddingBottom: 40 },
  card: {
    flexDirection: 'row', alignItems: 'center',
    backgroundColor: '#13161f', borderRadius: 12, padding: 14,
    marginBottom: 10, borderWidth: 1, borderColor: '#1e2130',
  },
  avatar: {
    width: 44, height: 44, borderRadius: 22,
    backgroundColor: '#1e3a5f', justifyContent: 'center', alignItems: 'center', marginRight: 12,
  },
  avatarText: { color: '#4f8ef7', fontSize: 18, fontWeight: '700' },
  info: { flex: 1 },
  name: { fontSize: 15, fontWeight: '600', color: '#e2e8f0' },
  sub: { fontSize: 12, color: '#64748b', marginTop: 2 },
  right: { alignItems: 'flex-end', gap: 4 },
  balance: { fontSize: 12, fontWeight: '600' },
  arrow: { fontSize: 20, color: '#475569' },
  empty: { textAlign: 'center', color: '#475569', marginTop: 60, fontSize: 15 },
});
