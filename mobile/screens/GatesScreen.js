import React, { useEffect, useState, useCallback } from 'react';
import { View, Text, StyleSheet, FlatList, TouchableOpacity, ActivityIndicator, Alert, RefreshControl, Modal } from 'react-native';
import { gateService, propertyService } from '../api/services';
import FormModal from '../components/FormModal';
import ChoiceModal from '../components/ChoiceModal';
import { PropertyPicker, Chips } from '../components/Pickers';
import { confirmAction } from '../utils/confirm';

const TYPES = [
  { key: 'hartmann', label: 'Hartmann panel' },
  { key: 'http', label: 'Controller URL' },
  { key: 'manual', label: 'Log only' },
];
const TYPE_NOTE = {
  hartmann: 'Door panel on the property\'s network. The on-site connector buzzes the door.',
  http: 'A relay or controller that opens when EstateCore calls its web address.',
  manual: 'EstateCore records the decision; something else opens the door.',
};

export default function GatesScreen() {
  const [gates, setGates] = useState([]);
  const [properties, setProperties] = useState([]);
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState(null);   // { mode: 'add' | 'edit', gate? }
  const [sheet, setSheet] = useState(null);
  const [newKey, setNewKey] = useState(null);

  const load = useCallback(async () => {
    try {
      const [g, p] = await Promise.all([gateService.list(), propertyService.getAll()]);
      setGates(Array.isArray(g) ? g : []); setProperties(Array.isArray(p) ? p : []);
    } catch (e) { Alert.alert('Error', e.message); } finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const edit = form && form.mode === 'edit';
  const g0 = edit ? form.gate : null;

  const fields = (v) => {
    const type = v.controller_type || 'hartmann';
    const list = [];
    if (!edit) list.push({ key: 'property_id', label: 'Property *', type: 'custom', render: (val, set) => <PropertyPicker properties={properties} value={val} onChange={set} /> });
    list.push({ key: 'name', label: 'Name', placeholder: 'Main gate, Lobby door…', required: true });
    list.push({ key: 'controller_type', label: 'How does it open?', type: 'custom', render: (val, set) => (
      <View><Chips options={TYPES} value={val || 'hartmann'} onChange={set} /><Text style={{ color: '#64748b', fontSize: 12, marginTop: 6 }}>{TYPE_NOTE[type]}</Text></View>
    ) });
    if (type === 'hartmann') {
      list.push({ key: 'panel', label: 'Panel name', placeholder: 'as named in your Hartmann software' });
      list.push({ key: 'door', label: 'Door number', placeholder: 'e.g. 3', keyboard: 'numeric' });
      list.push({ key: 'pulse_seconds', label: 'Open for (seconds)', placeholder: '3', keyboard: 'numeric' });
    }
    if (type === 'http') list.push({ key: 'unlock_url', label: 'Controller web address', placeholder: 'http://192.168.1.50/relay/1/on', keyboard: 'url' });
    if (type !== 'manual') list.push({ key: 'auto_open', label: 'Open automatically when a plate is approved', type: 'custom', render: (val, set) => (
      <Chips options={[{ key: 'no', label: 'No' }, { key: 'yes', label: 'Yes' }]} value={val || 'no'} onChange={set} />
    ) });
    return list;
  };

  return (
    <View style={s.container}>
      <View style={s.header}>
        <Text style={s.title}>Gates & doors</Text>
        <TouchableOpacity style={s.add} onPress={() => setForm({ mode: 'add' })}><Text style={s.addText}>+ Add</Text></TouchableOpacity>
      </View>
      {loading ? <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" /> : (
        <FlatList
          data={gates}
          keyExtractor={(g) => String(g.id)}
          contentContainerStyle={{ padding: 16, paddingBottom: 40 }}
          refreshControl={<RefreshControl refreshing={false} onRefresh={load} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={s.empty}>No gates or doors yet. Add one and choose its property.</Text>}
          renderItem={({ item }) => (
            <TouchableOpacity style={s.card} onPress={() => setSheet(item)}>
              <View style={{ flex: 1 }}>
                <Text style={s.name}>{item.name}</Text>
                <Text style={s.sub}>{item.property_name} · {(TYPES.find(t => t.key === item.controller_type) || {}).label}{item.controller_type === 'hartmann' && item.door ? ` · door ${item.door}` : ''}</Text>
                <Text style={s.sub}>key {item.key_prefix}… · {item.last_seen ? 'seen ' + new Date(item.last_seen).toLocaleString() : 'device never connected'}</Text>
              </View>
              <Text style={{ color: item.is_active ? '#34d399' : '#64748b', fontWeight: '700', fontSize: 12 }}>{item.is_active ? 'Active' : 'Off'}</Text>
            </TouchableOpacity>
          )}
        />
      )}

      <FormModal
        visible={!!form}
        title={edit ? `Edit ${g0.name}` : 'Add gate or door'}
        submitLabel={edit ? 'Save' : 'Add'}
        initialValues={edit
          ? { name: g0.name, controller_type: g0.controller_type, panel: g0.panel || '', door: g0.door || '', pulse_seconds: g0.pulse_seconds ? String(g0.pulse_seconds) : '', unlock_url: g0.unlock_url || '', auto_open: g0.auto_open ? 'yes' : 'no' }
          : { controller_type: 'hartmann', auto_open: 'no' }}
        fields={fields}
        onClose={() => setForm(null)}
        onSubmit={async (v) => {
          const body = {
            name: v.name, controller_type: v.controller_type || 'hartmann', auto_open: v.auto_open === 'yes',
            panel: v.panel || '', door: v.door || '', unlock_url: v.unlock_url || '',
            ...(v.pulse_seconds ? { pulse_seconds: parseInt(v.pulse_seconds, 10) } : {}),
          };
          if (edit) { await gateService.update(g0.id, body); }
          else {
            if (!v.property_id) throw new Error('Choose the property this gate belongs to');
            const r = await gateService.create({ ...body, property_id: v.property_id });
            setNewKey(r.api_key);
          }
          await load();
        }}
      />

      <ChoiceModal
        visible={!!sheet}
        title={sheet ? sheet.name : ''}
        subtitle={sheet ? sheet.property_name : ''}
        items={sheet ? [
          { key: 'unlock', label: 'Open now' },
          { key: 'edit', label: 'Edit' },
          { key: 'rotate', label: 'New device key', sub: 'The old key stops working' },
          { key: 'toggle', label: sheet.is_active ? 'Switch off' : 'Switch on' },
          { key: 'delete', label: 'Delete', danger: true },
        ] : []}
        onClose={() => setSheet(null)}
        onPick={async (it) => {
          const g = sheet; setSheet(null);
          try {
            if (it.key === 'edit') setForm({ mode: 'edit', gate: g });
            if (it.key === 'unlock') { const r = await gateService.unlock(g.id); Alert.alert(r.ok ? 'Done' : 'Problem', r.msg); }
            if (it.key === 'rotate') { const r = await gateService.update(g.id, { rotate_key: true }); setNewKey(r.api_key); await load(); }
            if (it.key === 'toggle') { await gateService.update(g.id, { is_active: !g.is_active }); await load(); }
            if (it.key === 'delete') confirmAction('Delete', `Delete "${g.name}"? If it has history it is switched off instead.`, async () => {
              try { const r = await gateService.remove(g.id); Alert.alert('Done', r.msg); await load(); } catch (e) { Alert.alert('Error', e.message); }
            });
          } catch (e) { Alert.alert('Error', e.message); }
        }}
      />

      <Modal visible={!!newKey} transparent animationType="fade" onRequestClose={() => setNewKey(null)}>
        <View style={s.overlay}><View style={s.keyCard}>
          <Text style={s.title}>Device key</Text>
          <Text style={[s.sub, { marginVertical: 8 }]}>Put this in the camera, reader or on-site connector as the X-Gate-Key header. It is shown only once.</Text>
          <Text selectable style={s.key}>{newKey}</Text>
          <TouchableOpacity style={[s.add, { alignSelf: 'stretch' }]} onPress={() => setNewKey(null)}><Text style={s.addText}>Done</Text></TouchableOpacity>
        </View></View>
      </Modal>
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130', flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  title: { fontSize: 20, fontWeight: '700', color: '#e2e8f0' },
  add: { backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8, alignItems: 'center' },
  addText: { color: '#fff', fontWeight: '700' },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 14, marginBottom: 10, borderWidth: 1, borderColor: '#1e2130', flexDirection: 'row', alignItems: 'center' },
  name: { color: '#e2e8f0', fontSize: 15, fontWeight: '600' },
  sub: { color: '#64748b', fontSize: 12, marginTop: 2 },
  empty: { color: '#475569', textAlign: 'center', marginTop: 50 },
  overlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.65)', justifyContent: 'center', padding: 20 },
  keyCard: { backgroundColor: '#13161f', borderRadius: 14, padding: 20, borderWidth: 1, borderColor: '#2e3450', maxWidth: 480, width: '100%', alignSelf: 'center' },
  key: { color: '#34d399', backgroundColor: '#1a1d27', padding: 12, borderRadius: 8, marginBottom: 14, fontSize: 13 },
});
