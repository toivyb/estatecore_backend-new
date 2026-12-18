// mobile/screens/MaintenanceScreen.js
import React, { useEffect, useState, useCallback } from 'react';
import { tc } from '../theme';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity,
  TextInput, RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { maintenanceService, tenantService, propertyService, unitService } from '../api/services';
import FormModal from '../components/FormModal';
import { ListPicker, Chips } from '../components/Pickers';

const TRADES = ['auto', 'plumbing', 'electrical', 'hvac', 'appliance', 'locksmith', 'pest', 'roofing', 'painting', 'landscaping', 'general'];

const PRIORITY_COLORS = { high: '#f87171', medium: '#f59e0b', low: '#34d399' };
const STATUS_COLORS = { open: '#4f8ef7', in_progress: '#f59e0b', resolved: '#34d399', closed: '#475569' };

export default function MaintenanceScreen({ navigation }) {
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [filter, setFilter] = useState('open');
  const [adding, setAdding] = useState(false);
  const [tenants, setTenants] = useState([]);
  const [properties, setProperties] = useState([]);
  const [unitsByProperty, setUnitsByProperty] = useState({});

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await maintenanceService.getAll({ status: filter });
      setRequests(Array.isArray(data) ? data : data.requests || []);
    } catch (err) {
      Alert.alert('Error', err.message);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [filter]);

  useEffect(() => { load(); }, [load]);

  const openAdd = async () => {
    try {
      const [t, props] = await Promise.all([tenantService.getAll(), propertyService.getAll()]);
      const propList = Array.isArray(props) ? props : props.properties || [];
      setTenants(Array.isArray(t) ? t : t.tenants || []);
      setProperties(propList);
      const unitLists = await Promise.all(propList.map(async (prop) => {
        try { const u = await unitService.list(prop.id); return [prop.id, Array.isArray(u) ? u : u.units || []]; }
        catch { return [prop.id, []]; }
      }));
      setUnitsByProperty(Object.fromEntries(unitLists));
      setAdding(true);
    } catch (err) { Alert.alert('Error', err.message); }
  };

  const filters = ['open', 'in_progress', 'resolved', 'all'];

  const renderItem = ({ item }) => (
    <TouchableOpacity
      style={styles.card}
      onPress={() => navigation.navigate('MaintenanceDetail', { request: item })}
      activeOpacity={0.8}
    >
      <View style={styles.cardTop}>
        <Text style={styles.cardTitle} numberOfLines={1}>{item.title || item.description?.slice(0, 40)}</Text>
        <View style={[styles.badge, { borderColor: PRIORITY_COLORS[item.priority] || '#475569' }]}>
          <Text style={[styles.badgeText, { color: PRIORITY_COLORS[item.priority] || '#94a3b8' }]}>
            {item.priority}
          </Text>
        </View>
      </View>
      <Text style={styles.cardSub} numberOfLines={2}>{item.description}</Text>
      <View style={styles.cardMeta}>
        <Text style={[styles.status, { color: STATUS_COLORS[item.status] || '#64748b' }]}>
          {item.status?.replace('_', ' ')}
        </Text>
        {item.unit ? <Text style={styles.unit}>Unit {item.unit}</Text> : item.location ? <Text style={styles.unit}>{item.location}</Text> : item.property_name ? <Text style={styles.unit}>{item.property_name}</Text> : null}
        {item.reporter_type === 'management' ? <Text style={styles.unit}>Management</Text> : item.tenant_name ? <Text style={styles.unit}>{item.tenant_name}</Text> : null}
        {item.category ? <Text style={styles.unit}>{item.category}</Text> : null}
        <Text style={[styles.unit, { color: item.assigned_to ? '#34d399' : '#f59e0b' }]}>{item.assigned_to ? `→ ${item.assigned_to}` : 'unassigned'}</Text>
        {item.created_at ? <Text style={styles.date}>{item.created_at.slice(0, 10)}</Text> : null}
      </View>
    </TouchableOpacity>
  );

  return (
    <View style={styles.container}>
      <View style={styles.header}>
        <Text style={styles.headerTitle}>Maintenance</Text>
        <View style={{ flexDirection: 'row', gap: 8 }}>
          <TouchableOpacity style={[styles.addBtn, { backgroundColor: tc('#1e3a5f') }]} onPress={() => navigation.navigate('Staff')}><Text style={[styles.addBtnText, { color: '#4f8ef7' }]}>Staff</Text></TouchableOpacity>
          <TouchableOpacity style={styles.addBtn} onPress={openAdd}><Text style={styles.addBtnText}>+ New request</Text></TouchableOpacity>
        </View>
      </View>
      <FormModal
        visible={adding}
        title="New maintenance request"
        submitLabel="Create"
        fields={(values) => {
          const propId = values.property_id;
          const units = propId && propId !== 'hq' ? (unitsByProperty[propId] || []) : [];
          return [
            { key: 'property_id', label: 'Where — property, or headquarters / common area', type: 'custom',
              render: (v, set) => <ListPicker value={v || 'hq'} onChange={set}
                items={[{ id: 'hq', label: 'Headquarters / common area', sub: 'No tenant or lease needed' },
                        ...properties.map(prop => ({ id: prop.id, label: prop.name, sub: prop.address || '' }))]} /> },
            ...(propId && propId !== 'hq' ? [
              { key: 'unit_id', label: 'Unit (or common area)', type: 'custom',
                render: (v, set) => <ListPicker value={v || 'common'} onChange={set}
                  empty="No units in this property yet — it will be a common-area request."
                  items={[{ id: 'common', label: 'Common area / whole building' },
                          ...units.map(u => ({ id: u.id, label: `Unit ${u.unit_number}`, sub: u.tenant_name ? `Tenant: ${u.tenant_name}` : 'Vacant' }))]} /> },
            ] : []),
            { key: 'location', label: 'Exact spot (optional)', placeholder: 'e.g. Lobby, basement, office outlet' },
            { key: 'tenant_id', label: 'Tenant (optional — leave blank for management)', type: 'custom',
              render: (v, set) => <ListPicker value={v || 'none'} onChange={set}
                items={[{ id: 'none', label: 'No tenant — reported by management' },
                        ...tenants.map(t => ({ id: t.id, label: t.name, sub: t.property_name ? `${t.property_name}${t.unit_number ? ' · Unit ' + t.unit_number : ''}` : '' }))]} /> },
            { key: 'title', label: 'What needs fixing', required: true, placeholder: 'e.g. Outlet doesn\'t work' },
            { key: 'description', label: 'Details' },
            { key: 'category', label: 'Type of problem (decides who gets it)', type: 'custom', render: (v, set) => (
              <Chips value={v || 'auto'} onChange={set} options={TRADES.map(t => ({ key: t, label: t === 'auto' ? 'Detect automatically' : t.charAt(0).toUpperCase() + t.slice(1) }))} />) },
          ];
        }}
        onClose={() => setAdding(false)}
        onSubmit={async (v) => {
          const payload = {
            title: v.title, description: v.description || '',
            location: (v.location || '').trim() || (v.property_id === 'hq' || !v.property_id ? 'Headquarters / common area' : undefined),
            category: v.category && v.category !== 'auto' ? v.category : undefined,
          };
          if (v.property_id && v.property_id !== 'hq') payload.property_id = v.property_id;
          if (v.unit_id && v.unit_id !== 'common') payload.unit_id = v.unit_id;
          if (v.tenant_id && v.tenant_id !== 'none') payload.tenant_id = v.tenant_id;
          const r = await maintenanceService.create(payload);
          setFilter('open'); load(true);
          const d = r.dispatch || {};
          Alert.alert('Request created', d.assigned_to ? `Sent to ${d.assigned_to} (${d.category})${d.emailed ? ' and emailed.' : '. Email is not set up yet, so they were not emailed.'}` : `Nobody is set up for ${d.category || 'this'} issues yet. Add them under Staff.`);
        }}
      />

      {/* Filter tabs */}
      <View style={styles.filterRow}>
        {filters.map(f => (
          <TouchableOpacity
            key={f}
            style={[styles.filterTab, filter === f && styles.filterTabActive]}
            onPress={() => setFilter(f)}
          >
            <Text style={[styles.filterText, filter === f && styles.filterTextActive]}>
              {f === 'in_progress' ? 'In Progress' : f.charAt(0).toUpperCase() + f.slice(1)}
            </Text>
          </TouchableOpacity>
        ))}
      </View>

      {loading ? (
        <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" />
      ) : (
        <FlatList
          data={requests}
          keyExtractor={(item) => String(item.id)}
          renderItem={renderItem}
          contentContainerStyle={styles.list}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); load(true); }} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={styles.empty}>No {filter} requests</Text>}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: tc('#0f1117') },
  addBtn: { backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 },
  addBtnText: { color: '#fff', fontWeight: '600', fontSize: 13 },
  header: {
    flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center',
    paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14,
    backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130',
  },
  headerTitle: { fontSize: 20, fontWeight: '700', color: '#e2e8f0' },
  filterRow: {
    flexDirection: 'row', backgroundColor: '#13161f',
    paddingHorizontal: 14, paddingBottom: 12, gap: 8,
  },
  filterTab: {
    paddingHorizontal: 12, paddingVertical: 6, borderRadius: 8,
    backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450',
  },
  filterTabActive: { backgroundColor: tc('#1e3a5f'), borderColor: '#4f8ef7' },
  filterText: { fontSize: 12, color: '#64748b', fontWeight: '500' },
  filterTextActive: { color: '#4f8ef7' },
  list: { padding: 16, paddingBottom: 40 },
  card: {
    backgroundColor: '#13161f', borderRadius: 12, padding: 16,
    marginBottom: 10, borderWidth: 1, borderColor: '#1e2130',
  },
  cardTop: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 },
  cardTitle: { fontSize: 15, fontWeight: '600', color: '#e2e8f0', flex: 1, marginRight: 8 },
  cardSub: { fontSize: 13, color: '#64748b', marginBottom: 10, lineHeight: 18 },
  cardMeta: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  status: { fontSize: 12, fontWeight: '600', textTransform: 'capitalize' },
  unit: { fontSize: 12, color: '#475569' },
  date: { fontSize: 12, color: '#475569' },
  badge: { borderRadius: 6, paddingHorizontal: 8, paddingVertical: 3, borderWidth: 1 },
  badgeText: { fontSize: 11, fontWeight: '600', textTransform: 'capitalize' },
  empty: { textAlign: 'center', color: '#475569', marginTop: 60, fontSize: 15 },
});
