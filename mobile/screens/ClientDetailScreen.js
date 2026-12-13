// One client: their properties and tenants underneath. Add here, tap a row to edit it.
import React, { useCallback, useEffect, useState } from 'react';
import { View, Text, StyleSheet, ScrollView, TouchableOpacity, ActivityIndicator, Alert, RefreshControl } from 'react-native';
import { clientService, propertyService, tenantService, unitService } from '../api/services';
import FormModal from '../components/FormModal';

export default function ClientDetailScreen({ navigation, route }) {
  const { id } = route.params;
  const [c, setC] = useState(null);
  const [loading, setLoading] = useState(true);
  const [addProp, setAddProp] = useState(false);
  const [addTenant, setAddTenant] = useState(false);
  const [edit, setEdit] = useState(false);
  const [vacant, setVacant] = useState([]);

  const load = useCallback(async (silent) => {
    if (!silent) setLoading(true);
    try { setC(await clientService.get(id)); }
    catch (e) { Alert.alert('Could not load', e.message); }
    finally { setLoading(false); }
  }, [id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => navigation.addListener('focus', () => load(true)), [navigation, load]);

  const openAddTenant = async () => {
    try {
      const lists = await Promise.all((c.property_list || []).map(async (p) => {
        const u = await unitService.list(p.id);
        return (Array.isArray(u) ? u : []).filter(x => !x.occupied).map(x => ({ id: x.id, label: `${p.name} · Unit ${x.unit_number}`, sub: `$${Number(x.monthly_rent).toLocaleString()}/mo` }));
      }));
      setVacant(lists.flat());
      setAddTenant(true);
    } catch (e) { Alert.alert('Error', e.message); }
  };

  if (loading || !c) return <View style={s.container}><ActivityIndicator color="#4f8ef7" style={{ marginTop: 100 }} size="large" /></View>;

  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title} numberOfLines={1}>{c.name}</Text>
        <TouchableOpacity onPress={() => setEdit(true)}><Text style={s.back}>Edit</Text></TouchableOpacity>
      </View>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 60 }} refreshControl={<RefreshControl refreshing={false} onRefresh={() => load(true)} tintColor="#4f8ef7" />}>
        <View style={s.card}>
          <Text style={s.sub}>Owner login</Text>
          <Text style={s.name}>{c.owners.length ? c.owners.map(o => `${o.name} · ${o.email}`).join('\n') : 'None yet'}</Text>
        </View>

        <View style={s.sectionHead}>
          <Text style={s.section}>Properties ({c.property_list.length})</Text>
          <TouchableOpacity onPress={() => setAddProp(true)}><Text style={s.add}>+ Add property</Text></TouchableOpacity>
        </View>
        {c.property_list.length === 0 && <Text style={s.empty}>No properties yet</Text>}
        {c.property_list.map(p => (
          <TouchableOpacity key={p.id} style={s.card} onPress={() => navigation.navigate('PropertyDetail', { property: p })}>
            <Text style={s.name}>{p.name}</Text>
            <Text style={s.sub}>{p.address || 'No address'} · {p.occupied}/{p.units} units occupied</Text>
          </TouchableOpacity>
        ))}

        <View style={s.sectionHead}>
          <Text style={s.section}>Tenants ({c.tenant_list.length})</Text>
          <TouchableOpacity onPress={openAddTenant}><Text style={s.add}>+ Add tenant</Text></TouchableOpacity>
        </View>
        {c.tenant_list.length === 0 && <Text style={s.empty}>No tenants yet</Text>}
        {c.tenant_list.map(t => (
          <TouchableOpacity key={t.id} style={s.card} onPress={() => navigation.navigate('TenantDetail', { tenant: t })}>
            <Text style={s.name}>{t.name}</Text>
            <Text style={s.sub}>{t.property_name ? `${t.property_name} · Unit ${t.unit_number}${t.monthly_rent != null ? ` · $${Number(t.monthly_rent).toLocaleString()}/mo` : ''}` : 'Not assigned to a unit'}</Text>
            {t.lease_status === 'pending_signature' && <Text style={[s.sub, { color: '#f59e0b' }]}>Waiting for signed lease</Text>}
          </TouchableOpacity>
        ))}
      </ScrollView>

      <FormModal visible={addProp} title={`Add property to ${c.name}`} submitLabel="Add property"
        fields={[
          { key: 'name', label: 'Name', required: true, placeholder: 'Maple Court' },
          { key: 'address', label: 'Address' },
          { key: 'units', label: 'Number of units', keyboard: 'numeric', placeholder: '1' },
          { key: 'monthly_rent', label: 'Default rent per unit ($)', keyboard: 'numeric', placeholder: '0' },
        ]}
        onClose={() => setAddProp(false)}
        onSubmit={async (v) => {
          await propertyService.create({ client_id: id, name: v.name, address: v.address || '', units: Number(v.units || 1), monthly_rent: Number(v.monthly_rent || 0) });
          await load(true);
        }} />

      <FormModal visible={addTenant} title={`Add tenant to ${c.name}`} submitLabel="Add tenant"
        fields={[
          { key: 'name', label: 'Full name', required: true },
          { key: 'email', label: 'Email', keyboard: 'email-address', required: true },
          { key: 'password', label: 'Temporary password (12+ characters)', secure: true, required: true },
          { key: 'unit_id', label: 'Property & unit', type: 'custom', render: (val, set) => (
            vacant.length === 0
              ? <Text style={{ color: '#f59e0b', fontSize: 13 }}>No vacant units. Add a property with units first.</Text>
              : <View style={{ maxHeight: 170, borderWidth: 1, borderColor: '#2e3450', borderRadius: 10, overflow: 'hidden' }}>
                  <ScrollView nestedScrollEnabled>
                    {vacant.map(u => (
                      <TouchableOpacity key={u.id} onPress={() => set(u.id)} style={{ padding: 11, backgroundColor: val === u.id ? '#1f3a6b' : '#1a1d27', borderBottomWidth: 1, borderBottomColor: '#13161f' }}>
                        <Text style={{ color: '#e2e8f0', fontWeight: '600' }}>{val === u.id ? '✓ ' : ''}{u.label}</Text>
                        <Text style={{ color: '#64748b', fontSize: 12 }}>{u.sub}</Text>
                      </TouchableOpacity>
                    ))}
                  </ScrollView>
                </View>
          ) },
        ]}
        onClose={() => setAddTenant(false)}
        onSubmit={async (v) => {
          if ((v.password || '').length < 12) throw new Error('Password must be at least 12 characters');
          if (!v.unit_id) throw new Error('Choose the property and unit this tenant lives in');
          await tenantService.create({ client_id: id, name: v.name, email: v.email, password: v.password, unit_id: v.unit_id });
          await load(true);
        }} />

      <FormModal visible={edit} title="Edit client" submitLabel="Save" initialValues={{ name: c.name }}
        fields={[
          { key: 'name', label: 'Client / company name', required: true },
          { key: 'owner_password', label: 'Reset owner password (12+ characters)', secure: true, placeholder: 'leave empty to keep' },
        ]}
        onClose={() => setEdit(false)}
        onSubmit={async (v) => {
          await clientService.update(id, { name: v.name, ...(v.owner_password ? { owner_password: v.owner_password } : {}) });
          await load(true);
        }} />
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  back: { color: '#4f8ef7', fontSize: 15 }, title: { fontSize: 18, fontWeight: '700', color: '#e2e8f0', flex: 1, textAlign: 'center', marginHorizontal: 8 },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 14, marginBottom: 10, borderWidth: 1, borderColor: '#1e2130' },
  name: { fontSize: 15, fontWeight: '600', color: '#e2e8f0' }, sub: { fontSize: 12, color: '#64748b', marginTop: 3 },
  sectionHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 18, marginBottom: 10 },
  section: { fontSize: 15, fontWeight: '700', color: '#94a3b8' }, add: { color: '#4f8ef7', fontSize: 14, fontWeight: '600' },
  empty: { color: '#475569', fontSize: 13, marginBottom: 10 },
});
