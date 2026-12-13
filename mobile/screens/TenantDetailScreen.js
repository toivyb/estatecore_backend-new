// mobile/screens/TenantDetailScreen.js
import React, { useEffect, useState } from 'react';
import { tc } from '../theme';
import {
  View, Text, StyleSheet, ScrollView, Alert,
  ActivityIndicator, TouchableOpacity, TextInput, Modal,
} from 'react-native';
import { tenantService } from '../api/services';
import { confirmAction } from '../utils/confirm';
import FormModal from '../components/FormModal';

export default function TenantDetailScreen({ route, navigation }) {
  const { tenant: initial } = route.params;
  const [tenant, setTenant] = useState(initial);
  const [payments, setPayments] = useState([]);
  const [method, setMethod] = useState('cash');
  const [loading, setLoading] = useState(true);
  const [modalVisible, setModalVisible] = useState(false);
  const [amount, setAmount] = useState('');
  const [recording, setRecording] = useState(false);
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    navigation.setOptions({ title: initial.name });
    Promise.all([
      tenantService.getById(initial.id),
      tenantService.getPayments(initial.id),
    ])
      .then(([t, p]) => {
        setTenant(t);
        setPayments(Array.isArray(p) ? p : p.payments || []);
      })
      .catch(err => Alert.alert('Error', err.message))
      .finally(() => setLoading(false));
  }, [initial.id]);

  const recordPayment = async () => {
    const amt = parseFloat(amount);
    if (!amt || amt <= 0) return Alert.alert('Invalid amount');
    setRecording(true);
    try {
      await tenantService.recordPayment(tenant.id, { amount: amt, method });
      Alert.alert('✓ Payment recorded');
      setModalVisible(false);
      setAmount('');
      const p = await tenantService.getPayments(tenant.id);
      setPayments(Array.isArray(p) ? p : p.payments || []);
    } catch (err) {
      Alert.alert('Error', err.message);
    } finally {
      setRecording(false);
    }
  };

  const Row = ({ label, value }) => (
    <View style={styles.row}>
      <Text style={styles.rowLabel}>{label}</Text>
      <Text style={styles.rowValue}>{value ?? '—'}</Text>
    </View>
  );

  if (loading) return <ActivityIndicator color="#4f8ef7" style={{ flex: 1, backgroundColor: tc('#0f1117') }} size="large" />;

  return (
    <>
      <ScrollView style={styles.container} contentContainerStyle={{ paddingBottom: 40 }}>
        <View style={styles.section}>
          <View style={styles.sectionHeader}>
            <Text style={styles.sectionTitle}>Tenant Info</Text>
            <TouchableOpacity style={styles.addBtn} onPress={() => setEditing(true)}><Text style={styles.addBtnText}>Edit</Text></TouchableOpacity>
          </View>
          <Row label="Name" value={tenant.name} />
          <Row label="Email" value={tenant.email} />
          <Row label="Phone" value={tenant.phone} />
          <Row label="Property" value={tenant.property_name} />
          <Row label="Unit" value={tenant.unit_number || tenant.active_lease?.unit} />
          <Row label="Lease Start" value={tenant.active_lease?.start_date} />
          <Row label="Lease End" value={tenant.active_lease?.end_date || (tenant.active_lease ? 'Month-to-month' : null)} />
          <Row label="Rent/mo" value={tenant.monthly_rent != null ? `$${Number(tenant.monthly_rent).toLocaleString()}` : null} />
          <Row label="Rent status" value={tenant.rent_status === 'late' ? `LATE ${tenant.days_late} day(s), $${Number(tenant.overdue_balance).toLocaleString()} overdue` : tenant.rent_status === 'partial' ? 'Part paid' : tenant.rent_status === 'due_soon' ? 'Due soon' : 'Up to date'} />
          <Row label="Balance" value={tenant.balance != null ? `$${Number(tenant.balance).toLocaleString()}` : null} />
        </View>

        {/* Payment history */}
        <View style={styles.section}>
          <View style={styles.sectionHeader}>
            <Text style={styles.sectionTitle}>Payment History</Text>
            <TouchableOpacity style={styles.addBtn} onPress={() => setModalVisible(true)}>
              <Text style={styles.addBtnText}>+ Record</Text>
            </TouchableOpacity>
          </View>
          {payments.length === 0 ? (
            <Text style={styles.empty}>No payments yet</Text>
          ) : (
            payments.slice(0, 10).map((p, i) => (
              <View key={i} style={styles.payRow}>
                <Text style={styles.payDate}>{p.date || p.created_at?.slice(0, 10)}</Text>
                <Text style={[styles.payAmount, { color: '#34d399' }]}>
                  ${Number(p.amount).toLocaleString()}
                </Text>
              </View>
            ))
          )}
        </View>
        <TouchableOpacity
          style={{ margin: 20, padding: 14, borderRadius: 10, borderWidth: 1, borderColor: '#f87171', alignItems: 'center' }}
          onPress={() => confirmAction('Delete tenant', `Delete ${tenant.name}? This can't be undone.`, async () => {
            try { await tenantService.remove(tenant.id); navigation.goBack(); }
            catch (e) { Alert.alert('Could not delete', e.message); }
          })}
        >
          <Text style={{ color: '#f87171', fontWeight: '700' }}>Delete tenant</Text>
        </TouchableOpacity>
      </ScrollView>

      <FormModal
        visible={editing}
        title="Edit tenant"
        initialValues={{ name: tenant.name || '', email: tenant.email || '', plate: tenant.plate || '' }}
        fields={[
          { key: 'name', label: 'Name', required: true },
          { key: 'email', label: 'Email', keyboard: 'email-address', required: true },
          { key: 'plate', label: 'License plate (opens the gate automatically)', placeholder: 'e.g. ABC1234' },
          { key: 'password', label: 'New password (leave blank to keep)', secure: true },
        ]}
        onClose={() => setEditing(false)}
        onSubmit={async (v) => {
          const body = { name: v.name, email: v.email, plate: v.plate || '' };
          if (v.password) body.password = v.password;
          await tenantService.update(tenant.id, body);
          setTenant(await tenantService.getById(tenant.id));
          navigation.setOptions({ title: v.name });
        }}
      />

      {/* Record payment modal */}
      <Modal visible={modalVisible} transparent animationType="slide">
        <View style={styles.overlay}>
          <View style={styles.modal}>
            <Text style={styles.modalTitle}>Record Payment</Text>
            <View style={{ flexDirection: 'row', marginBottom: 10 }}>
              {[['cash', 'Cash'], ['bank_transfer', 'Bank transfer'], ['cheque', 'Cheque']].map(([k, l]) => (
                <TouchableOpacity key={k} onPress={() => setMethod(k)} style={{ paddingVertical: 8, paddingHorizontal: 12, marginRight: 8, borderRadius: 16, backgroundColor: method === k ? '#4f8ef7' : '#1a1d27', borderWidth: 1, borderColor: '#2e3450' }}>
                  <Text style={{ color: method === k ? '#fff' : '#94a3b8', fontSize: 13 }}>{l}</Text>
                </TouchableOpacity>
              ))}
            </View>
            <TextInput
              style={styles.input}
              placeholder="Amount ($)"
              placeholderTextColor="#475569"
              keyboardType="decimal-pad"
              value={amount}
              onChangeText={setAmount}
            />
            <View style={styles.modalBtns}>
              <TouchableOpacity style={styles.cancelBtn} onPress={() => setModalVisible(false)}>
                <Text style={styles.cancelText}>Cancel</Text>
              </TouchableOpacity>
              <TouchableOpacity style={styles.confirmBtn} onPress={recordPayment} disabled={recording}>
                {recording ? <ActivityIndicator color="#fff" size="small" /> : <Text style={styles.confirmText}>Record</Text>}
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </Modal>
    </>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: tc('#0f1117') },
  section: {
    backgroundColor: '#13161f', borderRadius: 12, margin: 16,
    padding: 16, borderWidth: 1, borderColor: '#1e2130',
  },
  sectionHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 },
  sectionTitle: { fontSize: 13, fontWeight: '700', color: '#4f8ef7', textTransform: 'uppercase', letterSpacing: 0.8 },
  addBtn: { backgroundColor: tc('#1e3a5f'), borderRadius: 8, paddingHorizontal: 10, paddingVertical: 5 },
  addBtnText: { color: '#4f8ef7', fontSize: 13, fontWeight: '600' },
  row: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: '#1a1d27' },
  rowLabel: { fontSize: 14, color: '#64748b' },
  rowValue: { fontSize: 14, color: '#e2e8f0', fontWeight: '500', textAlign: 'right', flex: 1, marginLeft: 16 },
  payRow: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 8 },
  payDate: { color: '#94a3b8', fontSize: 13 },
  payAmount: { fontSize: 14, fontWeight: '600' },
  empty: { color: '#475569', fontSize: 13, textAlign: 'center', paddingVertical: 12 },
  overlay: { flex: 1, backgroundColor: '#000000aa', justifyContent: 'flex-end' },
  modal: { backgroundColor: '#13161f', borderTopLeftRadius: 20, borderTopRightRadius: 20, padding: 24, paddingBottom: 40 },
  modalTitle: { fontSize: 18, fontWeight: '700', color: '#e2e8f0', marginBottom: 20 },
  input: {
    backgroundColor: '#1a1d27', borderRadius: 10, padding: 14, color: '#e2e8f0',
    fontSize: 16, borderWidth: 1, borderColor: '#2e3450', marginBottom: 20,
  },
  modalBtns: { flexDirection: 'row', gap: 12 },
  cancelBtn: { flex: 1, padding: 14, borderRadius: 10, borderWidth: 1, borderColor: '#2e3450', alignItems: 'center' },
  cancelText: { color: '#64748b', fontSize: 15, fontWeight: '600' },
  confirmBtn: { flex: 1, backgroundColor: '#4f8ef7', padding: 14, borderRadius: 10, alignItems: 'center' },
  confirmText: { color: '#fff', fontSize: 15, fontWeight: '700' },
});
