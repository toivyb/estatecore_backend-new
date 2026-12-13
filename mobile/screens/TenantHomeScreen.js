// mobile/screens/TenantHomeScreen.js — for tenants (non-admin users)
import React, { useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity,
  ActivityIndicator, Alert, TextInput, Modal, Linking,
} from 'react-native';
import { portalService } from '../api/services';
import { authService } from '../api/AuthService';

export default function TenantHomeScreen({ navigation }) {
  const [profile, setProfile] = useState(null);
  const [payments, setPayments] = useState([]);
  const [unpaid, setUnpaid] = useState([]);
  const [myRequests, setMyRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [modalVisible, setModalVisible] = useState(false);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const asList = (x) => (Array.isArray(x) ? x : x?.items || []);

  const loadRequests = async () => setMyRequests(asList(await portalService.getMaintenance()));

  useEffect(() => {
    const init = async () => {
      try {
        // Tenants use ONLY the /portal/* endpoints (admin endpoints return 403 for the tenant role)
        const [me, unpaidRaw, pay, req] = await Promise.all([
          portalService.getMe(),
          portalService.getInvoices(true).catch(() => []),
          portalService.getPayments().catch(() => []),
          portalService.getMaintenance().catch(() => []),
        ]);
        const balance = asList(unpaidRaw).reduce((sum, i) => sum + Number(i.total_due ?? i.amount_due ?? 0), 0);
        setUnpaid(asList(unpaidRaw));
        setProfile({ ...me, unit: me.lease?.unit, balance });
        setPayments(asList(pay));
        setMyRequests(asList(req));
      } catch (err) {
        Alert.alert('Error', err.message);
      } finally {
        setLoading(false);
      }
    };
    init();
  }, []);

  const submitRequest = async () => {
    if (!description.trim()) return Alert.alert('Enter a description');
    setSubmitting(true);
    try {
      await portalService.submitMaintenance({ title: title.trim() || 'Maintenance Request', description: description.trim() });
      Alert.alert('✓ Request submitted');
      setModalVisible(false);
      setTitle('');
      setDescription('');
      await loadRequests();
    } catch (err) {
      Alert.alert('Error', err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const payNow = async () => {
    const invoice = unpaid[0];
    if (!invoice) return;
    try {
      const { checkout_url } = await portalService.startCardPayment(invoice.id);
      await Linking.openURL(checkout_url);
    } catch (err) {
      Alert.alert('Card payment unavailable', err.message);
    }
  };

  const logout = async () => { await authService.logout(); navigation.replace('Login'); };

  if (loading) return <ActivityIndicator color="#4f8ef7" style={{ flex: 1, backgroundColor: '#0f1117' }} size="large" />;

  return (
    <>
      <View style={styles.container}>
        <View style={styles.header}>
          <Text style={styles.headerTitle}>My Home</Text>
          <TouchableOpacity onPress={logout}><Text style={styles.logout}>Log out</Text></TouchableOpacity>
        </View>

        <ScrollView contentContainerStyle={styles.scroll}>
          {/* Greeting */}
          <View style={styles.greetCard}>
            <Text style={styles.greetName}>Hi, {profile?.name?.split(' ')[0] || 'Resident'} 👋</Text>
            <Text style={styles.greetUnit}>Unit {profile?.unit || '—'}</Text>
          </View>

          {/* Balance */}
          <View style={[styles.balanceCard, { borderLeftColor: profile?.balance > 0 ? '#f87171' : '#34d399' }]}>
            <Text style={styles.balanceLabel}>Current Balance</Text>
            <Text style={[styles.balanceValue, { color: profile?.balance > 0 ? '#f87171' : '#34d399' }]}>
              {profile?.balance != null ? `$${Number(profile.balance).toLocaleString()}` : '—'}
            </Text>
            {profile?.balance > 0 && (
              <TouchableOpacity style={styles.newBtn} onPress={payNow}>
                <Text style={styles.newBtnText}>Pay ${Number(unpaid[0]?.total_due ?? profile.balance).toLocaleString()} by card</Text>
              </TouchableOpacity>
            )}
          </View>

          {/* Recent Payments */}
          <Text style={styles.sectionLabel}>Recent Payments</Text>
          {payments.length === 0 ? (
            <Text style={styles.empty}>No payment history</Text>
          ) : (
            payments.slice(0, 5).map((p, i) => (
              <View key={i} style={styles.payRow}>
                <Text style={styles.payDate}>{(p.payment_date || p.date || p.created_at || '').slice(0, 10)}</Text>
                <Text style={styles.payAmount}>${Number(p.amount_paid ?? p.amount ?? 0).toLocaleString()}</Text>
              </View>
            ))
          )}

          {/* Maintenance */}
          <View style={styles.sectionHeader}>
            <Text style={styles.sectionLabel}>My Requests</Text>
            <TouchableOpacity style={styles.newBtn} onPress={() => setModalVisible(true)}>
              <Text style={styles.newBtnText}>+ New</Text>
            </TouchableOpacity>
          </View>
          {myRequests.length === 0 ? (
            <Text style={styles.empty}>No maintenance requests</Text>
          ) : (
            myRequests.slice(0, 5).map((r, i) => (
              <View key={i} style={styles.reqRow}>
                <View style={{ flex: 1 }}>
                  <Text style={styles.reqTitle} numberOfLines={1}>{r.title || r.description?.slice(0, 40)}</Text>
                  <Text style={styles.reqDate}>{r.created_at?.slice(0, 10)}</Text>
                </View>
                <Text style={[styles.reqStatus, {
                  color: { open: '#4f8ef7', in_progress: '#f59e0b', resolved: '#34d399' }[r.status] || '#64748b'
                }]}>{r.status?.replace('_', ' ')}</Text>
              </View>
            ))
          )}
        </ScrollView>
      </View>

      <Modal visible={modalVisible} transparent animationType="slide">
        <View style={styles.overlay}>
          <View style={styles.modal}>
            <Text style={styles.modalTitle}>New Maintenance Request</Text>
            <TextInput
              style={styles.input}
              placeholder="Title (optional)"
              placeholderTextColor="#475569"
              value={title}
              onChangeText={setTitle}
            />
            <TextInput
              style={[styles.input, { height: 100, textAlignVertical: 'top' }]}
              placeholder="Describe the issue..."
              placeholderTextColor="#475569"
              value={description}
              onChangeText={setDescription}
              multiline
            />
            <View style={styles.modalBtns}>
              <TouchableOpacity style={styles.cancelBtn} onPress={() => setModalVisible(false)}>
                <Text style={styles.cancelText}>Cancel</Text>
              </TouchableOpacity>
              <TouchableOpacity style={styles.confirmBtn} onPress={submitRequest} disabled={submitting}>
                {submitting ? <ActivityIndicator color="#fff" size="small" /> : <Text style={styles.confirmText}>Submit</Text>}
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
  header: {
    flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center',
    paddingHorizontal: 20, paddingTop: 56, paddingBottom: 16,
    backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130',
  },
  headerTitle: { fontSize: 20, fontWeight: '700', color: '#e2e8f0' },
  logout: { fontSize: 14, color: '#64748b' },
  scroll: { padding: 20, paddingBottom: 40 },
  greetCard: { backgroundColor: '#13161f', borderRadius: 12, padding: 20, marginBottom: 14, borderWidth: 1, borderColor: '#1e2130' },
  greetName: { fontSize: 22, fontWeight: '700', color: '#e2e8f0' },
  greetUnit: { fontSize: 14, color: '#64748b', marginTop: 4 },
  balanceCard: {
    backgroundColor: '#13161f', borderRadius: 12, padding: 16, marginBottom: 20,
    borderWidth: 1, borderColor: '#1e2130', borderLeftWidth: 4,
  },
  balanceLabel: { fontSize: 12, color: '#64748b', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 6 },
  balanceValue: { fontSize: 28, fontWeight: '700' },
  balanceSub: { fontSize: 12, color: '#64748b', marginTop: 6 },
  sectionLabel: { fontSize: 12, fontWeight: '700', color: '#475569', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 10 },
  sectionHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10, marginTop: 8 },
  newBtn: { backgroundColor: '#1e3a5f', borderRadius: 8, paddingHorizontal: 10, paddingVertical: 5 },
  newBtnText: { color: '#4f8ef7', fontSize: 13, fontWeight: '600' },
  payRow: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: '#1a1d27' },
  payDate: { color: '#94a3b8', fontSize: 14 },
  payAmount: { fontSize: 14, fontWeight: '600', color: '#34d399' },
  reqRow: { flexDirection: 'row', alignItems: 'center', paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: '#1a1d27' },
  reqTitle: { fontSize: 14, color: '#e2e8f0' },
  reqDate: { fontSize: 12, color: '#475569', marginTop: 2 },
  reqStatus: { fontSize: 12, fontWeight: '600', textTransform: 'capitalize' },
  empty: { color: '#475569', fontSize: 13, paddingVertical: 12 },
  overlay: { flex: 1, backgroundColor: '#000000aa', justifyContent: 'flex-end' },
  modal: { backgroundColor: '#13161f', borderTopLeftRadius: 20, borderTopRightRadius: 20, padding: 24, paddingBottom: 40 },
  modalTitle: { fontSize: 18, fontWeight: '700', color: '#e2e8f0', marginBottom: 20 },
  input: { backgroundColor: '#1a1d27', borderRadius: 10, padding: 14, color: '#e2e8f0', fontSize: 14, borderWidth: 1, borderColor: '#2e3450', marginBottom: 14 },
  modalBtns: { flexDirection: 'row', gap: 12, marginTop: 6 },
  cancelBtn: { flex: 1, padding: 14, borderRadius: 10, borderWidth: 1, borderColor: '#2e3450', alignItems: 'center' },
  cancelText: { color: '#64748b', fontSize: 15, fontWeight: '600' },
  confirmBtn: { flex: 1, backgroundColor: '#4f8ef7', padding: 14, borderRadius: 10, alignItems: 'center' },
  confirmText: { color: '#fff', fontSize: 15, fontWeight: '700' },
});
