// mobile/screens/TenantsScreen.js
import React, { useEffect, useState, useCallback } from 'react';
import {
  View, Text, StyleSheet, ScrollView, FlatList, TouchableOpacity,
  TextInput, RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { tenantService, propertyService, unitService } from '../api/services';
import { confirmAction } from '../utils/confirm';
import { pickAndUploadLease } from '../utils/uploadLease';
import FormModal from '../components/FormModal';
import { tenantFields, tenantBody } from '../components/tenantForm';

export default function TenantsScreen({ navigation }) {
  const [tenants, setTenants] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [search, setSearch] = useState('');
  const [adding, setAdding] = useState(false);
  const [vacant, setVacant] = useState([]);   // [{ id, label, sub }] every vacant unit across properties

  const openAdd = async () => {
    try {
      const props = await propertyService.getAll();
      const lists = await Promise.all((Array.isArray(props) ? props : []).map(async (p) => {
        const u = await unitService.list(p.id);
        return (Array.isArray(u) ? u : []).filter(x => !x.occupied).map(x => ({
          id: x.id, label: `${p.name} · Unit ${x.unit_number}`, sub: `$${Number(x.monthly_rent).toLocaleString()}/mo`,
        }));
      }));
      setVacant(lists.flat());
      setAdding(true);
    } catch (e) { Alert.alert('Error', e.message); }
  };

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
    t.unit_number?.toLowerCase().includes(search.toLowerCase()) ||
    t.property_name?.toLowerCase().includes(search.toLowerCase())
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
        {item.property_name ? <Text style={styles.sub}>{item.property_name}{item.unit_number ? ` · Unit ${item.unit_number}` : ''}{item.monthly_rent != null ? ` · $${Number(item.monthly_rent).toLocaleString()}/mo` : ''}</Text>
          : <Text style={[styles.sub, { color: '#f59e0b' }]}>Not assigned to a unit</Text>}
        {item.lease_status === 'awaiting_signature' ? <Text style={[styles.sub, { color: '#f59e0b', fontWeight: '700' }]}>Awaiting signed lease</Text> : null}
        {item.rent_status === 'late' ? <Text style={[styles.sub, { color: '#f87171', fontWeight: '700' }]}>LATE {item.days_late} day{item.days_late === 1 ? '' : 's'} · ${Number(item.overdue_balance).toLocaleString()} overdue</Text>
          : item.rent_status === 'partial' ? <Text style={[styles.sub, { color: '#f59e0b' }]}>Part paid</Text> : null}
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
        <TouchableOpacity onPress={openAdd} style={{ backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 }}>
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
        initialValues={{ move_in: 'yes' }}
        fields={tenantFields(vacant)}
        onClose={() => setAdding(false)}
        onSubmit={async (v) => {
          const t = await tenantService.create(tenantBody(v));
          await load(true);
          if (t && t.lease_id) {
            confirmAction('Signed lease needed', `${v.name} moves in once their signed lease is uploaded. Upload it now?`, async () => {
              try { await pickAndUploadLease(t.lease_id); await load(true); }
              catch (e) { Alert.alert('Could not upload', e.message); }
            }, 'Upload lease');
          }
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
