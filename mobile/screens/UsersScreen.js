// Team logins: property managers, property admins and maintenance staff, each limited to chosen properties.
import React, { useCallback, useEffect, useState } from 'react';
import { View, Text, StyleSheet, FlatList, TouchableOpacity, ActivityIndicator, Alert, RefreshControl } from 'react-native';
import { usersService } from '../api/services';
import FormModal from '../components/FormModal';
import ChoiceModal from '../components/ChoiceModal';
import { Chips } from '../components/Pickers';

const ROLES = [
  { key: 'property_manager', label: 'Property manager' },
  { key: 'property_admin', label: 'Property admin' },
  { key: 'maintenance', label: 'Maintenance' },
];
const roleLabel = (r) => (ROLES.find(x => x.key === r) || { label: r }).label;
const cap = (t) => (t ? t.charAt(0).toUpperCase() + t.slice(1) : '');

export default function UsersScreen({ navigation }) {
  const [rows, setRows] = useState([]);
  const [props, setProps] = useState([]);
  const [trades, setTrades] = useState([]);
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState(null);
  const [sheet, setSheet] = useState(null);

  const load = useCallback(async () => {
    try {
      const d = await usersService.list();
      setRows(d.users || []); setProps(d.properties || []); setTrades(d.trades || []);
    } catch (e) { Alert.alert('Could not load', e.message); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const togglePicker = (v, set) => {
    const ids = v || [];
    return (
      <View>
        <TouchableOpacity style={[s.opt, ids === 'all' && s.optOn]} onPress={() => set(ids === 'all' ? [] : 'all')}>
          <Text style={s.optText}>{ids === 'all' ? '☑' : '☐'}  All properties</Text>
        </TouchableOpacity>
        {ids !== 'all' && props.map(p => {
          const on = ids.includes(p.id);
          return (
            <TouchableOpacity key={p.id} style={[s.opt, on && s.optOn]} onPress={() => set(on ? ids.filter(i => i !== p.id) : [...ids, p.id])}>
              <Text style={s.optText}>{on ? '☑' : '☐'}  {p.name}</Text>
            </TouchableOpacity>
          );
        })}
        {!props.length && <Text style={s.sub}>Add a property first.</Text>}
      </View>
    );
  };

  const editing = form && form.mode === 'edit';
  const fields = (values) => [
    { key: 'name', label: 'Name', required: true },
    { key: 'email', label: 'Email (their login)', keyboard: 'email-address', required: true },
    { key: 'phone', label: 'Phone (with country code, for WhatsApp)', keyboard: 'phone-pad' },
    { key: 'password', label: editing ? 'New password (leave blank to keep)' : 'Password (12+ characters)', secure: true, required: !editing },
    ...(!editing ? [{ key: 'role', label: 'Role', type: 'custom', render: (v, set) => <Chips value={v || 'property_manager'} onChange={set} options={ROLES} /> }] : []),
    ...((values && values.role === 'maintenance') || (editing && form.user.role === 'maintenance') ? [
      { key: 'trade', label: 'Trade', type: 'custom', render: (v, set) => <Chips value={v || 'general'} onChange={set} options={trades.map(t => ({ key: t, label: cap(t) }))} /> }] : []),
    { key: 'scope', label: 'Which properties can they see?', type: 'custom', render: togglePicker },
  ];

  const submit = async (v) => {
    const all = v.scope === 'all';
    const body = { name: v.name, email: v.email, phone: v.phone || '', all_properties: all,
      property_ids: all ? [] : (v.scope || []) };
    if (v.password) body.password = v.password;
    if (editing) { delete body.email; if (v.trade) body.trade = v.trade; await usersService.update(form.user.id, body); }
    else { body.role = v.role || 'property_manager'; body.trade = v.trade || 'general'; await usersService.add(body); }
    await load();
  };

  const initial = editing
    ? { name: form.user.name, email: form.user.email, phone: form.user.phone || '', trade: form.user.trade, scope: form.user.all_properties ? 'all' : form.user.property_ids }
    : { role: 'property_manager', scope: 'all' };

  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title}>Team logins</Text>
        <TouchableOpacity style={s.addBtn} onPress={() => setForm({ mode: 'add' })}><Text style={s.addText}>+ Add</Text></TouchableOpacity>
      </View>
      <Text style={s.hint}>Give each person their own login and choose which properties they can see. Maintenance logins only see jobs assigned to them.</Text>
      {loading ? <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" /> : (
        <FlatList
          data={rows}
          keyExtractor={(r) => String(r.id)}
          contentContainerStyle={{ padding: 16, paddingBottom: 40 }}
          refreshControl={<RefreshControl refreshing={false} onRefresh={load} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={s.empty}>No team logins yet.</Text>}
          renderItem={({ item }) => (
            <TouchableOpacity style={[s.card, !item.is_active && { opacity: 0.5 }]} onPress={() => setSheet(item)}>
              <View style={s.row}><Text style={s.name}>{item.name}</Text><Text style={s.role}>{roleLabel(item.role)}{item.trade ? ` · ${cap(item.trade)}` : ''}</Text></View>
              <Text style={s.sub}>{item.email}</Text>
              <Text style={s.sub}>{!item.is_active ? 'Deactivated' : item.all_properties ? 'All properties' : `${item.property_ids.length} propert${item.property_ids.length === 1 ? 'y' : 'ies'}: ${props.filter(p => item.property_ids.includes(p.id)).map(p => p.name).join(', ')}`}</Text>
            </TouchableOpacity>
          )}
        />
      )}
      <FormModal visible={!!form} title={editing ? 'Edit login' : 'Add team login'} submitLabel={editing ? 'Save' : 'Create'}
        initialValues={initial} fields={fields} onClose={() => setForm(null)} onSubmit={submit} />
      <ChoiceModal visible={!!sheet} title={sheet ? sheet.name : ''} subtitle={sheet ? sheet.email : ''}
        items={sheet ? [{ key: 'edit', label: 'Edit / change properties' },
          { key: 'toggle', label: sheet.is_active ? 'Deactivate login' : 'Reactivate login', danger: sheet.is_active }] : []}
        onClose={() => setSheet(null)}
        onPick={(it) => {
          const u = sheet; setSheet(null);
          if (it.key === 'edit') setForm({ mode: 'edit', user: u });
          if (it.key === 'toggle') usersService.update(u.id, { is_active: !u.is_active }).then(load).catch(e => Alert.alert('Error', e.message));
        }} />
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  back: { color: '#4f8ef7', fontSize: 15 },
  title: { fontSize: 18, fontWeight: '700', color: '#e2e8f0' },
  addBtn: { backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 },
  addText: { color: '#fff', fontWeight: '600', fontSize: 13 },
  hint: { color: '#64748b', fontSize: 12, padding: 16, paddingBottom: 0, lineHeight: 17 },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 16, marginBottom: 10, borderWidth: 1, borderColor: '#1e2130' },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  name: { fontSize: 15, fontWeight: '600', color: '#e2e8f0' },
  role: { fontSize: 12, color: '#4f8ef7', fontWeight: '700' },
  sub: { fontSize: 12, color: '#64748b', marginTop: 4 },
  empty: { textAlign: 'center', color: '#475569', marginTop: 60, fontSize: 15 },
  opt: { paddingVertical: 10, paddingHorizontal: 12, borderRadius: 8, borderWidth: 1, borderColor: '#1e2130', marginTop: 6 },
  optOn: { borderColor: '#4f8ef7' },
  optText: { color: '#e2e8f0', fontSize: 14 },
});
