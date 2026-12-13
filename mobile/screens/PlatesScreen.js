import React, { useEffect, useState, useCallback } from 'react';
import { View, Text, StyleSheet, ScrollView, TouchableOpacity, ActivityIndicator, Alert, RefreshControl } from 'react-native';
import { plateService, propertyService } from '../api/services';
import FormModal from '../components/FormModal';
import { Chips } from '../components/Pickers';
import { confirmAction } from '../utils/confirm';

export default function PlatesScreen() {
  const [properties, setProperties] = useState([]);
  const [pid, setPid] = useState(null);
  const [data, setData] = useState({ tenants: [], entries: [] });
  const [reads, setReads] = useState([]);
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);

  const loadProps = useCallback(async () => {
    try {
      const p = await propertyService.getAll();
      const list = Array.isArray(p) ? p : [];
      setProperties(list);
      setPid(cur => cur || (list[0] && list[0].id) || null);
    } catch (e) { Alert.alert('Error', e.message); } finally { setLoading(false); }
  }, []);
  useEffect(() => { loadProps(); }, [loadProps]);

  const loadPlates = useCallback(async () => {
    if (!pid) return;
    try {
      const [d, r] = await Promise.all([plateService.forProperty(pid), plateService.reads(pid)]);
      setData(d); setReads(Array.isArray(r) ? r : []);
    } catch (e) { Alert.alert('Error', e.message); }
  }, [pid]);
  useEffect(() => { loadPlates(); }, [loadPlates]);

  const guests = data.entries.filter(e => e.kind === 'allow');
  const blocked = data.entries.filter(e => e.kind === 'block');

  const Row = ({ e }) => (
    <TouchableOpacity style={s.row} onPress={() => confirmAction('Remove plate', `Remove ${e.plate}?`, async () => {
      try { await plateService.remove(e.id); await loadPlates(); } catch (er) { Alert.alert('Error', er.message); }
    }, 'Remove')}>
      <View style={{ flex: 1 }}>
        <Text style={s.plate}>{e.plate}</Text>
        <Text style={s.sub}>{e.label || (e.kind === 'block' ? 'Blocked' : 'Guest')}{e.valid_until ? ` · until ${e.valid_until.slice(0, 10)}` : ''}</Text>
      </View>
      <Text style={{ color: '#f87171', fontSize: 12 }}>Remove</Text>
    </TouchableOpacity>
  );

  return (
    <View style={s.container}>
      <View style={s.header}>
        <Text style={s.title}>Plates</Text>
        <TouchableOpacity style={s.add} onPress={() => setAdding(true)} disabled={!pid}><Text style={s.addText}>+ Add plate</Text></TouchableOpacity>
      </View>
      {loading ? <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" /> : (
        <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 50 }} refreshControl={<RefreshControl refreshing={false} onRefresh={loadPlates} tintColor="#4f8ef7" />}>
          {properties.length === 0 ? <Text style={s.empty}>Add a property first.</Text> : (
            <Chips options={properties.map(p => ({ key: p.id, label: p.name }))} value={pid} onChange={setPid} />
          )}

          <Text style={s.section}>Tenants (from their profile)</Text>
          {data.tenants.length === 0 ? <Text style={s.sub}>No tenant here has a plate on file. Add it on the tenant's profile.</Text> :
            data.tenants.map(t => (
              <View key={t.tenant_id} style={s.row}><View style={{ flex: 1 }}><Text style={s.plate}>{t.plate}</Text><Text style={s.sub}>{t.name}{t.unit_number ? ` · Unit ${t.unit_number}` : ''}</Text></View></View>
            ))}

          <Text style={s.section}>Guests & vendors (allowed)</Text>
          {guests.length === 0 ? <Text style={s.sub}>None. Add a visitor, contractor or delivery plate.</Text> : guests.map(e => <Row key={e.id} e={e} />)}

          <Text style={s.section}>Blocked</Text>
          {blocked.length === 0 ? <Text style={s.sub}>None. Blocked plates are refused and alert you.</Text> : blocked.map(e => <Row key={e.id} e={e} />)}

          <Text style={s.section}>Recent plate reads</Text>
          {reads.length === 0 ? <Text style={s.sub}>No reads yet. Connect your LPR software to a gate to see them here.</Text> : reads.map(r => (
            <View key={r.id} style={s.row}>
              <View style={{ flex: 1 }}>
                <Text style={s.plate}>{r.plate}</Text>
                <Text style={s.sub}>{new Date(r.read_at).toLocaleString()} · {r.reason}{r.confidence != null ? ` · ${Math.round(r.confidence)}%` : ''}</Text>
              </View>
              <Text style={{ color: r.decision === 'granted' ? '#34d399' : '#f87171', fontWeight: '700', fontSize: 12 }}>{r.decision === 'granted' ? (r.opened ? 'Opened' : 'Allowed') : 'Denied'}</Text>
            </View>
          ))}
        </ScrollView>
      )}

      <FormModal
        visible={adding}
        title="Add plate"
        initialValues={{ kind: 'allow' }}
        fields={[
          { key: 'plate', label: 'Plate number', placeholder: 'ABC1234', required: true },
          { key: 'kind', label: 'What should happen?', type: 'custom', render: (v, set) => <Chips options={[{ key: 'allow', label: 'Let in (guest / vendor)' }, { key: 'block', label: 'Block' }]} value={v || 'allow'} onChange={set} /> },
          { key: 'label', label: 'Note', placeholder: 'Plumber Joe / banned for vandalism' },
          { key: 'valid_until', label: 'Until (optional)', placeholder: 'YYYY-MM-DD, blank = no end' },
        ]}
        onClose={() => setAdding(false)}
        onSubmit={async (v) => {
          await plateService.add(pid, { plate: v.plate, kind: v.kind || 'allow', label: v.label || '', valid_until: v.valid_until || null });
          await loadPlates();
        }}
      />
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130', flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  title: { fontSize: 20, fontWeight: '700', color: '#e2e8f0' },
  add: { backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 },
  addText: { color: '#fff', fontWeight: '700' },
  section: { color: '#94a3b8', fontSize: 12, fontWeight: '700', letterSpacing: 1, textTransform: 'uppercase', marginTop: 22, marginBottom: 6 },
  row: { backgroundColor: '#13161f', borderRadius: 10, padding: 12, marginTop: 8, borderWidth: 1, borderColor: '#1e2130', flexDirection: 'row', alignItems: 'center' },
  plate: { color: '#e2e8f0', fontWeight: '700', fontSize: 15, letterSpacing: 1 },
  sub: { color: '#64748b', fontSize: 12, marginTop: 2 },
  empty: { color: '#475569', textAlign: 'center', marginTop: 50 },
});
