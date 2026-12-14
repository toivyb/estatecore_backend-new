import React, { useEffect, useState, useCallback } from 'react';
import { View, Text, StyleSheet, FlatList, TouchableOpacity, ActivityIndicator, Alert, RefreshControl, Modal, Linking } from 'react-native';
import { BASE_URL } from '../api/AuthService';
import { securityService, propertyService } from '../api/services';
import FormModal from '../components/FormModal';
import ChoiceModal from '../components/ChoiceModal';
import { PropertyPicker, Chips } from '../components/Pickers';
import { confirmAction } from '../utils/confirm';

const ZONES = [
  { key: 'general', label: 'General' }, { key: 'entrance', label: 'Entrance' },
  { key: 'package_area', label: 'Packages' }, { key: 'perimeter', label: 'Perimeter' },
];

export default function CamerasScreen() {
  const [cameras, setCameras] = useState([]);
  const [connectors, setConnectors] = useState([]);
  const [properties, setProperties] = useState([]);
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState(null);        // { mode: 'add'|'edit'|'connector', camera? }
  const [sheet, setSheet] = useState(null);
  const [newKey, setNewKey] = useState(null);
  const [pkgUrl, setPkgUrl] = useState(null);

  const load = useCallback(async () => {
    try {
      const [c, p, k] = await Promise.all([securityService.cameras(), propertyService.getAll(), securityService.connectors()]);
      setCameras(Array.isArray(c) ? c : []); setProperties(Array.isArray(p) ? p : []); setConnectors(Array.isArray(k) ? k : []);
    } catch (e) { Alert.alert('Error', e.message); } finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const propName = (id) => (properties.find(p => p.id === id) || {}).name || 'Unknown property';
  const edit = form && form.mode === 'edit';

  return (
    <View style={s.container}>
      <View style={s.header}>
        <Text style={s.title}>Cameras</Text>
        <TouchableOpacity style={s.add} onPress={() => setForm({ mode: 'add' })}><Text style={s.addText}>+ Add camera</Text></TouchableOpacity>
      </View>
      {loading ? <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" /> : (
        <FlatList
          data={cameras}
          keyExtractor={(c) => String(c.id)}
          contentContainerStyle={{ padding: 16, paddingBottom: 40 }}
          refreshControl={<RefreshControl refreshing={false} onRefresh={load} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={s.empty}>No cameras yet. Add one and choose its property.</Text>}
          renderItem={({ item }) => (
            <TouchableOpacity style={s.card} onPress={() => setSheet(item)}>
              <View style={{ flex: 1 }}>
                <Text style={s.name}>{item.name}</Text>
                <Text style={s.sub}>{propName(item.property_id)}{item.location ? ` · ${item.location}` : ''} · {item.zone_type}</Text>
              </View>
              <Text style={{ color: !item.is_active ? '#64748b' : item.is_offline ? '#f59e0b' : '#34d399', fontWeight: '700', fontSize: 12 }}>
                {!item.is_active ? 'Off' : item.is_offline ? 'Offline' : 'Online'}
              </Text>
            </TouchableOpacity>
          )}
          ListFooterComponent={
            <View style={{ marginTop: 22 }}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
                <Text style={s.section}>On-site connectors</Text>
                <TouchableOpacity onPress={() => setForm({ mode: 'connector' })}><Text style={{ color: '#4f8ef7', fontWeight: '700' }}>+ Add</Text></TouchableOpacity>
              </View>
              <Text style={s.sub}>A small program at the property that reads your existing camera system and reports cameras and events here.</Text>
              {connectors.filter(c => c.is_active).map(c => (
                <TouchableOpacity key={c.id} style={s.card} onPress={() => confirmAction('Revoke connector', `Stop "${c.name}" from sending data?`, async () => {
                  try { await securityService.revokeConnector(c.id); await load(); } catch (e) { Alert.alert('Error', e.message); }
                }, 'Revoke')}>
                  <View style={{ flex: 1 }}>
                    <Text style={s.name}>{c.name}</Text>
                    <Text style={s.sub}>{propName(c.property_id)} · key {c.key_prefix}… · {c.last_seen ? 'seen ' + new Date(c.last_seen).toLocaleString() : 'never connected'}</Text>
                  </View>
                  <Text style={{ color: '#f87171', fontSize: 12 }}>Revoke</Text>
                </TouchableOpacity>
              ))}
            </View>
          }
        />
      )}

      <FormModal
        visible={!!form}
        title={form && form.mode === 'connector' ? 'Add on-site connector' : edit ? 'Edit camera' : 'Add camera'}
        submitLabel={edit ? 'Save' : 'Add'}
        initialValues={edit ? { name: form.camera.name, location: form.camera.location || '', zone_type: form.camera.zone_type } : { zone_type: 'general' }}
        fields={form && form.mode === 'connector' ? [
          { key: 'property_id', label: 'Property', type: 'custom', render: (v, set) => <PropertyPicker properties={properties} value={v} onChange={set} /> },
          { key: 'name', label: 'Connector name', placeholder: 'e.g. Front office PC', required: true },
        ] : edit ? [
          { key: 'name', label: 'Name', required: true },
          { key: 'location', label: 'Where is it?', placeholder: 'Lobby, garage entrance…' },
          { key: 'zone_type', label: 'Zone', type: 'custom', render: (v, set) => <Chips options={ZONES} value={v} onChange={set} /> },
        ] : [
          { key: 'property_id', label: 'Property *', type: 'custom', render: (v, set) => <PropertyPicker properties={properties} value={v} onChange={set} /> },
          { key: 'name', label: 'Camera name', placeholder: 'e.g. Lobby camera', required: true },
          { key: 'location', label: 'Where is it?', placeholder: 'Lobby, garage entrance…' },
          { key: 'zone_type', label: 'Zone', type: 'custom', render: (v, set) => <Chips options={ZONES} value={v} onChange={set} /> },
        ]}
        onClose={() => setForm(null)}
        onSubmit={async (v) => {
          if (form.mode === 'connector') {
            if (!v.property_id) throw new Error('Choose the property this connector is at');
            const r = await securityService.addConnector({ property_id: v.property_id, name: v.name, package: true });
            setPkgUrl(r.package_url || null);
            setNewKey(r.api_key);
          } else if (edit) {
            await securityService.updateCamera(form.camera.id, { name: v.name, location: v.location || '', zone_type: v.zone_type });
          } else {
            if (!v.property_id) throw new Error('Choose the property this camera belongs to');
            await securityService.addCamera({ property_id: v.property_id, name: v.name, location: v.location || '', zone_type: v.zone_type || 'general' });
          }
          await load();
        }}
      />

      <ChoiceModal
        visible={!!sheet}
        title={sheet ? sheet.name : ''}
        subtitle={sheet ? propName(sheet.property_id) : ''}
        items={sheet ? [
          { key: 'edit', label: 'Edit name / location / zone' },
          { key: 'toggle', label: sheet.is_active ? 'Switch off' : 'Switch on' },
          { key: 'delete', label: 'Delete camera', danger: true },
        ] : []}
        onClose={() => setSheet(null)}
        onPick={(it) => {
          const c = sheet; setSheet(null);
          if (it.key === 'edit') setForm({ mode: 'edit', camera: c });
          if (it.key === 'toggle') securityService.updateCamera(c.id, { is_active: !c.is_active }).then(load).catch(e => Alert.alert('Error', e.message));
          if (it.key === 'delete') confirmAction('Delete camera', `Delete "${c.name}"?`, async () => {
            try { await securityService.removeCamera(c.id); await load(); } catch (e) { Alert.alert('Error', e.message); }
          });
        }}
      />

      <Modal visible={!!newKey} transparent animationType="fade" onRequestClose={() => setNewKey(null)}>
        <View style={s.overlay}><View style={s.keyCard}>
          <Text style={s.title}>Connector key</Text>
          <Text style={[s.sub, { marginVertical: 8 }]}>Download the ready-to-install package and open it on the PC at this location (double-click install.bat). The link works once, for 5 minutes. The key is shown only once.</Text>
          {pkgUrl ? <TouchableOpacity style={[s.add, { marginBottom: 12 }]} onPress={() => Linking.openURL(`${BASE_URL}${pkgUrl}`)}><Text style={s.addText}>Download connector package</Text></TouchableOpacity> : null}
          <Text selectable style={s.key}>{newKey}</Text>
          <TouchableOpacity style={s.add} onPress={() => { setNewKey(null); setPkgUrl(null); }}><Text style={s.addText}>Done</Text></TouchableOpacity>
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
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 14, marginTop: 10, borderWidth: 1, borderColor: '#1e2130', flexDirection: 'row', alignItems: 'center' },
  name: { color: '#e2e8f0', fontSize: 15, fontWeight: '600' },
  sub: { color: '#64748b', fontSize: 12, marginTop: 2 },
  section: { color: '#94a3b8', fontSize: 13, fontWeight: '700', letterSpacing: 1, textTransform: 'uppercase' },
  empty: { color: '#475569', textAlign: 'center', marginTop: 50 },
  overlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.65)', justifyContent: 'center', padding: 20 },
  keyCard: { backgroundColor: '#13161f', borderRadius: 14, padding: 20, borderWidth: 1, borderColor: '#2e3450', maxWidth: 480, width: '100%', alignSelf: 'center' },
  key: { color: '#34d399', backgroundColor: '#1a1d27', padding: 12, borderRadius: 8, marginBottom: 14, fontSize: 13 },
});
