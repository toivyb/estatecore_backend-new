// mobile/screens/PropertiesScreen.js
import React, { useEffect, useState, useCallback } from 'react';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity,
  TextInput, RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { propertyService } from '../api/services';
import FormModal from '../components/FormModal';

const StatusBadge = ({ status }) => {
  const colors = { occupied: '#34d399', vacant: '#f87171', maintenance: '#f59e0b' };
  return (
    <View style={[styles.badge, { backgroundColor: (colors[status] || '#64748b') + '22', borderColor: colors[status] || '#64748b' }]}>
      <Text style={[styles.badgeText, { color: colors[status] || '#94a3b8' }]}>{status}</Text>
    </View>
  );
};

export default function PropertiesScreen({ navigation }) {
  const [properties, setProperties] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [search, setSearch] = useState('');
  const [adding, setAdding] = useState(false);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await propertyService.getAll();
      setProperties(Array.isArray(data) ? data : data.properties || []);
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

  const filtered = properties.filter(p =>
    p.name?.toLowerCase().includes(search.toLowerCase()) ||
    p.address?.toLowerCase().includes(search.toLowerCase())
  );

  const renderItem = ({ item }) => (
    <TouchableOpacity
      style={styles.card}
      onPress={() => navigation.navigate('PropertyDetail', { property: item })}
      activeOpacity={0.8}
    >
      <View style={styles.cardTop}>
        <Text style={styles.cardName} numberOfLines={1}>{item.name}</Text>
        {item.status ? <StatusBadge status={item.status} /> : null}
      </View>
      <Text style={styles.cardAddress} numberOfLines={1}>{item.address}</Text>
      <View style={styles.cardMeta}>
        {item.units != null && <Text style={styles.metaText}>{item.occupied_units ?? 0}/{item.units} occupied</Text>}
        {item.min_rent != null && (
          <Text style={styles.metaText}>
            {item.min_rent === item.max_rent ? `$${Number(item.min_rent).toLocaleString()}` : `$${Number(item.min_rent).toLocaleString()}–$${Number(item.max_rent).toLocaleString()}`}/mo
          </Text>
        )}
        {item.rent_amount != null && (
          <Text style={styles.metaText}>${Number(item.rent_amount).toLocaleString()}/mo</Text>
        )}
      </View>
    </TouchableOpacity>
  );

  return (
    <View style={styles.container}>
      <View style={[styles.header, { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }]}>
        <Text style={styles.headerTitle}>Properties</Text>
        <TouchableOpacity onPress={() => setAdding(true)} style={{ backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 }}>
          <Text style={{ color: '#fff', fontWeight: '700' }}>+ Add</Text>
        </TouchableOpacity>
      </View>
      <View style={styles.searchRow}>
        <TextInput
          style={styles.search}
          placeholder="Search properties..."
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
          ListEmptyComponent={<Text style={styles.empty}>No properties found</Text>}
        />
      )}
      <FormModal
        visible={adding}
        title="Add property"
        submitLabel="Add property"
        fields={[
          { key: 'name', label: 'Name', placeholder: 'Maple Court', required: true },
          { key: 'address', label: 'Address', placeholder: '5 Oak St' },
          { key: 'units', label: 'Number of units (numbered 1, 2, 3…)', placeholder: '1', keyboard: 'numeric' },
          { key: 'monthly_rent', label: 'Starting rent per unit ($/month)', placeholder: 'e.g. 1200 — you can change each unit later', keyboard: 'numeric' },
        ]}
        onClose={() => setAdding(false)}
        onSubmit={async (v) => {
          await propertyService.create({ name: v.name, address: v.address || '', units: parseInt(v.units, 10) || 1, monthly_rent: parseFloat(v.monthly_rent) || 0 });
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
    backgroundColor: '#13161f', borderRadius: 12, padding: 16,
    marginBottom: 12, borderWidth: 1, borderColor: '#1e2130',
  },
  cardTop: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 },
  cardName: { fontSize: 16, fontWeight: '600', color: '#e2e8f0', flex: 1, marginRight: 8 },
  cardAddress: { fontSize: 13, color: '#64748b', marginBottom: 10 },
  cardMeta: { flexDirection: 'row', gap: 16 },
  metaText: { fontSize: 13, color: '#94a3b8' },
  badge: {
    borderRadius: 6, paddingHorizontal: 8, paddingVertical: 3, borderWidth: 1,
  },
  badgeText: { fontSize: 11, fontWeight: '600', textTransform: 'capitalize' },
  empty: { textAlign: 'center', color: '#475569', marginTop: 60, fontSize: 15 },
});
