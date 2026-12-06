// mobile/screens/MaintenanceDetailScreen.js
import React, { useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity,
  ActivityIndicator, Alert, TextInput, Modal,
} from 'react-native';
import { maintenanceService } from '../api/services';

const STATUS_OPTIONS = ['open', 'in_progress', 'resolved', 'closed'];

export default function MaintenanceDetailScreen({ route, navigation }) {
  const { request: initial } = route.params;
  const [req, setReq] = useState(initial);
  const [loading, setLoading] = useState(true);
  const [modalVisible, setModalVisible] = useState(false);
  const [newStatus, setNewStatus] = useState(initial.status);
  const [notes, setNotes] = useState('');
  const [updating, setUpdating] = useState(false);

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
      <ScrollView style={styles.container} contentContainerStyle={{ paddingBottom: 40 }}>
        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Request Details</Text>
          <Row label="Unit" value={req.unit} />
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
