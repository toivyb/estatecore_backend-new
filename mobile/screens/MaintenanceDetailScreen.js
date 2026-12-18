// mobile/screens/MaintenanceDetailScreen.js
import React, { useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity,
  ActivityIndicator, Alert, TextInput, Modal,
} from 'react-native';
import { maintenanceService, staffService } from '../api/services';
import ChoiceModal from '../components/ChoiceModal';

const STATUS_OPTIONS = ['open', 'in_progress', 'resolved', 'closed'];

export default function MaintenanceDetailScreen({ route, navigation }) {
  const { request: initial } = route.params;
  const [req, setReq] = useState(initial);
  const [loading, setLoading] = useState(true);
  const [modalVisible, setModalVisible] = useState(false);
  const [newStatus, setNewStatus] = useState(initial.status);
  const [notes, setNotes] = useState('');
  const [updating, setUpdating] = useState(false);
  const [pickStaff, setPickStaff] = useState(null);   // list of staff while choosing

  useEffect(() => {
    navigation.setOptions({ title: 'Request #' + initial.id });
    maintenanceService.getById(initial.id)
      .then(setReq)
      .catch(err => Alert.alert('Error', err.message))
      .finally(() => setLoading(false));
  }, [initial.id]);

  const updateStatus = async () => {
    setUpdating(true);
    try {
      const updated = await maintenanceService.updateStatus(req.id, newStatus, notes);
      setReq(updated);
      setModalVisible(false);
      setNotes('');
      Alert.alert('✓ Status updated');
    } catch (err) {
      Alert.alert('Error', err.message);
    } finally {
      setUpdating(false);
    }
  };

  const openReassign = async () => {
    try { const d = await staffService.list(); setPickStaff((d.staff || []).filter(x => x.is_active)); }
    catch (e) { Alert.alert('Error', e.message); }
  };
  const assignTo = async (staffId) => {
    setPickStaff(null);
    try {
      const out = await maintenanceService.assign(req.id, staffId ? { staff_id: staffId } : {});
      setReq(await maintenanceService.getById(req.id));
      Alert.alert(out.assigned_to ? `Sent to ${out.assigned_to}` : 'Nobody to send it to', out.assigned_to ? (out.emailed ? 'They were emailed.' : 'Email is not set up yet, so they were not emailed.') : 'Add a person for this trade under Staff.');
    } catch (e) { Alert.alert('Could not assign', e.message); }
  };

  const Row = ({ label, value }) => (
    <View style={styles.row}>
      <Text style={styles.rowLabel}>{label}</Text>
      <Text style={styles.rowValue}>{value ?? '—'}</Text>
    </View>
  );

  const STATUS_COLOR = { open: '#4f8ef7', in_progress: '#f59e0b', resolved: '#34d399', closed: '#475569' };
  const PRIORITY_COLOR = { high: '#f87171', medium: '#f59e0b', low: '#34d399' };

  if (loading) return <ActivityIndicator color="#4f8ef7" style={{ flex: 1, backgroundColor: '#0f1117' }} size="large" />;

  return (
    <>
      <ChoiceModal
        visible={!!pickStaff}
        title="Assign to"
        subtitle="They are emailed right away"
        emptyText="No staff yet. Add them under Maintenance > Staff."
        items={[{ key: 'auto', label: 'Pick automatically by trade' }, ...(pickStaff || []).map(x => ({ key: String(x.id), label: x.name, sub: `${x.trade} · ${x.open_jobs} open` }))]}
        onClose={() => setPickStaff(null)}
        onPick={(it) => assignTo(it.key === 'auto' ? null : parseInt(it.key, 10))}
      />
      <ScrollView style={styles.container} contentContainerStyle={{ paddingBottom: 40 }}>
        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Request Details</Text>
          <Row label="Property" value={req.property_name || 'Headquarters / common area'} />
          <Row label="Unit" value={req.unit} />
          <Row label="Location" value={req.location} />
          <Row label="Reported by" value={req.reporter_type === 'management' ? `Management${req.reporter_name ? ' (' + req.reporter_name + ')' : ''}` : (req.tenant_name || req.reporter_name)} />
          <Row label="Type" value={req.category} />
          <Row label="Assigned to" value={req.assigned_to ? `${req.assigned_to} (${req.assigned_trade})` : 'Nobody yet'} />
          <TouchableOpacity onPress={openReassign} style={{ marginTop: 8 }}><Text style={{ color: '#4f8ef7', fontWeight: '600' }}>{req.assigned_to ? 'Reassign' : 'Assign someone'}</Text></TouchableOpacity>
          <Row label="Submitted" value={req.created_at?.slice(0, 10)} />
          <View style={styles.row}>
            <Text style={styles.rowLabel}>Priority</Text>
            <Text style={[styles.rowValue, { color: PRIORITY_COLOR[req.priority] || '#94a3b8' }]}>
              {req.priority}
            </Text>
          </View>
          <View style={styles.row}>
            <Text style={styles.rowLabel}>Status</Text>
            <Text style={[styles.rowValue, { color: STATUS_COLOR[req.status] || '#94a3b8' }]}>
              {req.status?.replace('_', ' ')}
            </Text>
          </View>
        </View>

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Description</Text>
          <Text style={styles.description}>{req.description}</Text>
        </View>

        {req.notes ? (
          <View style={styles.section}>
            <Text style={styles.sectionTitle}>Notes</Text>
            <Text style={styles.description}>{req.notes}</Text>
          </View>
        ) : null}

        <TouchableOpacity style={styles.updateBtn} onPress={() => setModalVisible(true)}>
          <Text style={styles.updateBtnText}>Update Status</Text>
        </TouchableOpacity>
      </ScrollView>

      <Modal visible={modalVisible} transparent animationType="slide">
        <View style={styles.overlay}>
          <View style={styles.modal}>
            <Text style={styles.modalTitle}>Update Status</Text>
            <View style={styles.statusGrid}>
              {STATUS_OPTIONS.map(s => (
                <TouchableOpacity
                  key={s}
                  style={[styles.statusChip, newStatus === s && { borderColor: STATUS_COLOR[s], backgroundColor: STATUS_COLOR[s] + '22' }]}
                  onPress={() => setNewStatus(s)}
                >
                  <Text style={[styles.statusChipText, newStatus === s && { color: STATUS_COLOR[s] }]}>
                    {s.replace('_', ' ')}
                  </Text>
                </TouchableOpacity>
              ))}
            </View>
            <TextInput
              style={styles.input}
              placeholder="Notes (optional)"
              placeholderTextColor="#475569"
              value={notes}
              onChangeText={setNotes}
              multiline
              numberOfLines={3}
            />
            <View style={styles.modalBtns}>
              <TouchableOpacity style={styles.cancelBtn} onPress={() => setModalVisible(false)}>
                <Text style={styles.cancelText}>Cancel</Text>
              </TouchableOpacity>
              <TouchableOpacity style={styles.confirmBtn} onPress={updateStatus} disabled={updating}>
                {updating ? <ActivityIndicator color="#fff" size="small" /> : <Text style={styles.confirmText}>Save</Text>}
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  section: {
    backgroundColor: '#13161f', borderRadius: 12, margin: 16,
    padding: 16, borderWidth: 1, borderColor: '#1e2130',
  },
  sectionTitle: { fontSize: 13, fontWeight: '700', color: '#4f8ef7', marginBottom: 12, textTransform: 'uppercase', letterSpacing: 0.8 },
  row: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: '#1a1d27' },
  rowLabel: { fontSize: 14, color: '#64748b' },
  rowValue: { fontSize: 14, color: '#e2e8f0', fontWeight: '500', textAlign: 'right', flex: 1, marginLeft: 16, textTransform: 'capitalize' },
  description: { fontSize: 14, color: '#94a3b8', lineHeight: 22 },
  updateBtn: {
    marginHorizontal: 16, marginTop: 8, backgroundColor: '#4f8ef7',
    padding: 15, borderRadius: 12, alignItems: 'center',
  },
  updateBtnText: { color: '#fff', fontSize: 16, fontWeight: '700' },
  overlay: { flex: 1, backgroundColor: '#000000aa', justifyContent: 'flex-end' },
  modal: { backgroundColor: '#13161f', borderTopLeftRadius: 20, borderTopRightRadius: 20, padding: 24, paddingBottom: 40 },
  modalTitle: { fontSize: 18, fontWeight: '700', color: '#e2e8f0', marginBottom: 16 },
  statusGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginBottom: 16 },
  statusChip: {
    paddingHorizontal: 14, paddingVertical: 8, borderRadius: 8,
    borderWidth: 1, borderColor: '#2e3450',
  },
  statusChipText: { color: '#64748b', fontSize: 14, fontWeight: '500', textTransform: 'capitalize' },
  input: {
    backgroundColor: '#1a1d27', borderRadius: 10, padding: 14, color: '#e2e8f0',
    fontSize: 14, borderWidth: 1, borderColor: '#2e3450', marginBottom: 20, textAlignVertical: 'top',
  },
  modalBtns: { flexDirection: 'row', gap: 12 },
  cancelBtn: { flex: 1, padding: 14, borderRadius: 10, borderWidth: 1, borderColor: '#2e3450', alignItems: 'center' },
  cancelText: { color: '#64748b', fontSize: 15, fontWeight: '600' },
  confirmBtn: { flex: 1, backgroundColor: '#4f8ef7', padding: 14, borderRadius: 10, alignItems: 'center' },
  confirmText: { color: '#fff', fontSize: 15, fontWeight: '700' },
});
