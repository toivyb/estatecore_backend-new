// Maintenance staff by trade: who gets emailed when an issue of their kind comes in.
import React, { useCallback, useEffect, useState } from 'react';
import { View, Text, StyleSheet, FlatList, TouchableOpacity, ActivityIndicator, Alert, RefreshControl } from 'react-native';
import { staffService } from '../api/services';
import FormModal from '../components/FormModal';
import ChoiceModal from '../components/ChoiceModal';
import { Chips } from '../components/Pickers';
import { confirmAction } from '../utils/confirm';

const LABEL = (t) => t.charAt(0).toUpperCase() + t.slice(1);

export default function StaffScreen({ navigation }) {
  const [rows, setRows] = useState([]);
  const [trades, setTrades] = useState([]);
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState(null);   // { mode: 'add' } | { mode: 'edit', staff }
  const [sheet, setSheet] = useState(null);

  const load = useCallback(async () => {
    try {
      const d = await staffService.list();
      setRows(d.staff || []); setTrades(d.trades || []);
    } catch (e) { Alert.alert('Could not load', e.message); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const fields = [
    { key: 'name', label: 'Name', required: true },
    { key: 'email', label: 'Email (job alerts go here)', keyboard: 'email-address', required: true },
    { key: 'phone', label: 'Phone', keyboard: 'phone-pad' },
    { key: 'trade', label: 'Trade', type: 'custom', render: (v, set) => (
      <Chips value={v || 'general'} onChange={set} options={trades.map(t => ({ key: t, label: LABEL(t) }))} />) },
  ];

  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title}>Maintenance staff</Text>
        <TouchableOpacity style={s.addBtn} onPress={() => setForm({ mode: 'add' })}><Text style={s.addText}>+ Add</Text></TouchableOpacity>
      </View>
      <Text style={s.hint}>Issues are sent to the person with the matching trade (a leak goes to a plumber). Add at least one "General" person as the fallback.</Text>
      {loading ? <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" /> : (
        <FlatList
          data={rows}
          keyExtractor={(r) => String(r.id)}
          contentContainerStyle={{ padding: 16, paddingBottom: 40 }}
          refreshControl={<RefreshControl refreshing={false} onRefresh={load} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={s.empty}>No staff yet. Add your plumber, electrician and others.</Text>}
          renderItem={({ item }) => (
            <TouchableOpacity style={[s.card, !item.is_active && { opacity: 0.5 }]} onPress={() => setSheet(item)}>
              <View style={s.row}><Text style={s.name}>{item.name}</Text><Text style={s.trade}>{LABEL(item.trade)}</Text></View>
              <Text style={s.sub}>{item.email}{item.phone ? `  ·  ${item.phone}` : ''}</Text>
              <Text style={s.sub}>{item.is_active ? `${item.open_jobs} open job${item.open_jobs === 1 ? '' : 's'}` : 'Inactive (no new jobs)'}</Text>
            </TouchableOpacity>
          )}
        />
      )}
      <FormModal
        visible={!!form}
        title={form && form.mode === 'edit' ? 'Edit staff' : 'Add staff'}
        submitLabel={form && form.mode === 'edit' ? 'Save' : 'Add'}
        initialValues={form && form.mode === 'edit' ? { name: form.staff.name, email: form.staff.email, phone: form.staff.phone || '', trade: form.staff.trade } : { trade: 'plumbing' }}
        fields={fields}
        onClose={() => setForm(null)}
        onSubmit={async (v) => {
          const body = { name: v.name, email: v.email, phone: v.phone || '', trade: v.trade || 'general' };
          if (form.mode === 'edit') await staffService.update(form.staff.id, body); else await staffService.add(body);
          await load();
        }}
      />
      <ChoiceModal
        visible={!!sheet}
        title={sheet ? sheet.name : ''}
        subtitle={sheet ? `${LABEL(sheet.trade)} · ${sheet.email}` : ''}
        items={sheet ? [
          { key: 'edit', label: 'Edit' },
          { key: 'toggle', label: sheet.is_active ? 'Stop sending jobs (deactivate)' : 'Send jobs again (reactivate)' },
          { key: 'remove', label: 'Remove', danger: true },
        ] : []}
        onClose={() => setSheet(null)}
        onPick={(it) => {
          const st = sheet; setSheet(null);
          if (it.key === 'edit') setForm({ mode: 'edit', staff: st });
          if (it.key === 'toggle') staffService.update(st.id, { is_active: !st.is_active }).then(load).catch(e => Alert.alert('Error', e.message));
          if (it.key === 'remove') confirmAction('Remove', `Remove ${st.name}?`, () => staffService.remove(st.id).then(load).catch(e => Alert.alert('Error', e.message)), 'Remove');
        }}
      />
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
  trade: { fontSize: 12, color: '#4f8ef7', fontWeight: '700' },
  sub: { fontSize: 12, color: '#64748b', marginTop: 4 },
  empty: { textAlign: 'center', color: '#475569', marginTop: 60, fontSize: 15, paddingHorizontal: 30 },
});
