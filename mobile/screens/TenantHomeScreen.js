// mobile/screens/TenantHomeScreen.js — for tenants (non-admin users)
import React, { useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity,
  ActivityIndicator, Alert, TextInput, Modal, Linking,
} from 'react-native';
import { portalService, payMethodService, notificationService } from '../api/services';
import ThemeToggle from '../components/ThemeToggle';
import { tc } from '../theme';
import { authService } from '../api/AuthService';
import FormModal from '../components/FormModal';
import { Chips } from '../components/Pickers';

const STATUS = {
  late:     { label: 'LATE',       color: '#f87171' },
  partial:  { label: 'PART PAID',  color: '#f59e0b' },
  due_soon: { label: 'DUE SOON',   color: '#f59e0b' },
  due_at_signing: { label: 'DUE AT SIGNING', color: '#f59e0b' },
  upcoming: { label: 'UPCOMING',   color: '#4f8ef7' },
  paid:     { label: 'PAID',       color: '#34d399' },
};
const money = (n) => `$${Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export default function TenantHomeScreen({ navigation }) {
  const [pm, setPm] = useState(null);
  useEffect(() => {
    (async () => {
      try {
        let v = await payMethodService.get();
        if (!v.saved) { try { v = await payMethodService.sync(); } catch { /* no Stripe yet */ } }   // picks up a card saved at Stripe just now
        setPm(v);
      } catch { setPm(null); }
    })();
  }, []);
  const say = (t, m) => (typeof window !== 'undefined' && window.alert ? window.alert(`${t}\n${m}`) : Alert.alert(t, m));
  const savePm = async () => { try { const r = await payMethodService.setup(); await Linking.openURL(r.url); } catch (e) { say('Could not start', e.message); } };
  const toggleAuto = async () => {
    try {
      if (pm.autopay) { setPm(await payMethodService.autopay(false)); return; }
      const c = await payMethodService.consent();
      const ok = typeof window !== 'undefined' && window.confirm ? window.confirm(`Turn on autopay?\n\n${c.consent_text}`) : await new Promise(res => Alert.alert('Turn on autopay?', c.consent_text, [{ text: 'Cancel', onPress: () => res(false) }, { text: 'I agree', onPress: () => res(true) }]));
      if (ok) setPm(await payMethodService.autopay(true, c.consent_version));
    } catch (e) { say('Autopay', e.message); }
  };
  const removePm = async () => { try { setPm(await payMethodService.remove()); } catch (e) { say('Error', e.message); } };
  const [profile, setProfile] = useState(null);
  const [payments, setPayments] = useState([]);
  const [unpaid, setUnpaid] = useState([]);
  const [myRequests, setMyRequests] = useState([]);
  const [notes, setNotes] = useState([]);
  const openNote = async (n) => {
    if (!n.is_read) {
      try { await notificationService.markRead(n.id); } catch { /* still show it */ }
      setNotes(list => list.map(x => (x.id === n.id ? { ...x, is_read: true } : x)));
    }
    Alert.alert(n.title, n.body);
  };
  const [loading, setLoading] = useState(true);
  const [modalVisible, setModalVisible] = useState(false);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [category, setCategory] = useState('auto');
  const [submitting, setSubmitting] = useState(false);
  const [payFor, setPayFor] = useState(null);   // invoice being paid

  const asList = (x) => (Array.isArray(x) ? x : x?.items || []);

  const reloadInvoices = async () => {
    const raw = asList(await portalService.getInvoices(true));
    setUnpaid(raw);
    setProfile(p => ({ ...p, balance: raw.reduce((sum, i) => sum + Number(i.balance ?? i.total_due ?? 0), 0) }));
  };

  const payAhead = async () => {
    try {
      const r = await portalService.payAhead();
      await reloadInvoices();
      Alert.alert(r.created ? 'Next month is ready to pay' : 'Nothing new to create', r.created ? `The ${r.month} rent invoice is now in your list.` : `The ${r.month} invoice already exists or your lease doesn't cover it.`);
    } catch (err) { Alert.alert('Could not create it', err.message); }
  };

  const loadRequests = async () => setMyRequests(asList(await portalService.getMaintenance()));

  useEffect(() => {
    const init = async () => {
      try {
        // Tenants use ONLY the /portal/* endpoints (admin endpoints return 403 for the tenant role)
        const [me, unpaidRaw, pay, req, nts] = await Promise.all([
          portalService.getMe(),
          portalService.getInvoices(true).catch(() => []),
          portalService.getPayments().catch(() => []),
          portalService.getMaintenance().catch(() => []),
          notificationService.getAll().catch(() => []),
        ]);
        setNotes(asList(nts));
        const balance = asList(unpaidRaw).reduce((sum, i) => sum + Number(i.balance ?? i.total_due ?? i.amount_due ?? 0), 0);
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
      await portalService.submitMaintenance({ title: title.trim() || 'Maintenance Request', description: description.trim(), category: category !== 'auto' ? category : undefined });
      Alert.alert('✓ Request submitted');
      setModalVisible(false);
      setTitle('');
      setDescription('');
      setCategory('auto');
      await loadRequests();
    } catch (err) {
      Alert.alert('Error', err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const logout = async () => { await authService.logout(); navigation.replace('Login'); };

  if (loading) return <ActivityIndicator color="#4f8ef7" style={{ flex: 1, backgroundColor: '#0f1117' }} size="large" />;

  return (
    <>
      <FormModal
        visible={!!payFor}
        title={payFor ? `Pay ${(payFor.description || 'rent').toLowerCase()}` : ''}
        submitLabel="Pay online"
        initialValues={payFor ? { amount: String(payFor.balance) } : {}}
        fields={[
          { key: 'amount', label: payFor ? `Amount (you owe ${money(payFor.balance)}; pay all or part)` : 'Amount', keyboard: 'numeric', required: true },
          { key: 'note', label: 'How', type: 'custom', render: () => (
            <Text style={{ color: '#94a3b8', fontSize: 13, lineHeight: 18 }}>You'll pay online by card on Stripe's secure page. Paying cash, cheque or by bank transfer? Give it to your property manager; they record it and it shows here.</Text>) },
        ]}
        onClose={() => setPayFor(null)}
        onSubmit={async (v) => {
          const amount = parseFloat(v.amount);
          if (!(amount > 0)) throw new Error('Enter an amount');
          if (amount > payFor.balance + 0.004) throw new Error(`That is more than the ${money(payFor.balance)} you owe`);
          try {
            const { checkout_url } = await portalService.startCardPayment(payFor.id, amount);
            await Linking.openURL(checkout_url);
          } catch (e) {
            if (/not enabled|CONNECT_NOT_READY|not configured/i.test(e.message || '')) {
              throw new Error("Online payment isn't switched on for your building yet. Pay your property manager directly; they'll record it.");
            }
            throw e;
          }
        }}
      />
      <View style={styles.container}>
        <View style={styles.header}>
          <Text style={styles.headerTitle}>My Home</Text>
          <View style={{ flexDirection: 'row', alignItems: 'center' }}><ThemeToggle /><TouchableOpacity onPress={() => navigation.navigate('ChangePassword')} style={{ marginRight: 14 }}><Text style={styles.logout}>Password</Text></TouchableOpacity><TouchableOpacity onPress={logout}><Text style={styles.logout}>Log out</Text></TouchableOpacity></View>
        </View>

        <ScrollView contentContainerStyle={styles.scroll}>
          {/* Greeting */}
          <View style={styles.greetCard}>
            <Text style={styles.greetName}>Hi, {profile?.name?.split(' ')[0] || 'Resident'} 👋</Text>
            <Text style={styles.greetUnit}>Unit {profile?.unit || '—'}{profile?.lease?.status === 'pending_signature' ? ' · waiting for your signed lease' : ''}</Text>
          </View>

          {/* Messages from the office (announcements, notices) */}
          <View style={styles.sectionHeader}>
            <Text style={styles.sectionLabel}>Messages{notes.some(n => !n.is_read) ? ` · ${notes.filter(n => !n.is_read).length} new` : ''}</Text>
            {notes.length > 3 ? (
              <TouchableOpacity onPress={() => navigation.navigate('Notifications')}><Text style={{ color: tc('#4f8ef7'), fontSize: 13, fontWeight: '600' }}>See all</Text></TouchableOpacity>
            ) : null}
          </View>
          {notes.length === 0 ? <Text style={styles.empty}>No messages</Text> : notes.slice(0, 3).map(n => (
            <TouchableOpacity key={n.id} onPress={() => openNote(n)} activeOpacity={0.7}
              style={{ backgroundColor: tc('#13161f'), borderRadius: 12, padding: 14, marginBottom: 8, borderWidth: 1, borderColor: n.is_read ? tc('#1e2130') : '#4f8ef7' }}>
              <Text style={{ color: tc('#e2e8f0'), fontWeight: n.is_read ? '500' : '700', fontSize: 14 }} numberOfLines={1}>{n.is_read ? '' : '● '}{n.title}</Text>
              <Text style={{ color: tc('#94a3b8'), fontSize: 13, marginTop: 4 }} numberOfLines={2}>{n.body}</Text>
              <Text style={{ color: tc('#475569'), fontSize: 11, marginTop: 4 }}>{(n.created_at || '').slice(0, 10)}</Text>
            </TouchableOpacity>
          ))}

          {/* Ask EstateCore */}
          <TouchableOpacity onPress={() => navigation.navigate('Assistant')} activeOpacity={0.85}
            style={{ backgroundColor: 'rgb(10,10,10)', borderRadius: 18, padding: 16, marginBottom: 14, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
            <View style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: 'rgb(217,164,32)', alignItems: 'center', justifyContent: 'center' }}>
              <Text style={{ color: 'rgb(10,10,10)', fontSize: 21, fontWeight: '800' }}>✦</Text>
            </View>
            <View style={{ flex: 1 }}>
              <Text style={{ color: 'rgb(255,255,255)', fontWeight: '800', fontSize: 16 }}>Ask EstateCore</Text>
              <Text style={{ color: 'rgb(210,190,140)', fontSize: 13, marginTop: 3 }}>“When is rent due?” · “Report a leak…”</Text>
            </View>
            <Text style={{ color: 'rgb(240,199,94)', fontSize: 24, fontWeight: '700' }}>›</Text>
          </TouchableOpacity>

          {/* Door code */}
          <TouchableOpacity onPress={() => navigation.navigate('DoorCodes', { mode: 'tenant', hasLease: !!(profile?.lease || profile?.unit) })} activeOpacity={0.8}
            style={{ backgroundColor: tc('#13161f'), borderRadius: 12, padding: 16, marginBottom: 14, borderWidth: 1, borderColor: tc('#1e2130'), flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
            <View style={{ flex: 1 }}>
              <Text style={{ color: tc('#e2e8f0'), fontWeight: '700', fontSize: 15 }}>🔑 My door code</Text>
              <Text style={{ color: tc('#94a3b8'), fontSize: 13, marginTop: 4 }}>{(profile?.lease || profile?.unit)
                ? 'Choose or change your own 4-digit code for the building doors.'
                : 'Your door code unlocks once management assigns your lease/unit.'}</Text>
            </View>
            <Text style={{ color: tc('#4f8ef7'), fontSize: 18, fontWeight: '700' }}>›</Text>
          </TouchableOpacity>

          {/* Balance */}
          <View style={[styles.balanceCard, { borderLeftColor: profile?.balance > 0 ? '#f87171' : '#34d399' }]}>
            <Text style={styles.balanceLabel}>Current Balance</Text>
            <Text style={[styles.balanceValue, { color: profile?.balance > 0 ? '#f87171' : '#34d399' }]}>
              {profile?.balance != null ? `$${Number(profile.balance).toLocaleString()}` : '—'}
            </Text>
          </View>

          {/* Invoices */}
          <Text style={styles.sectionLabel}>Rent</Text>
          {unpaid.length === 0 ? <Text style={styles.empty}>Nothing due. You're all paid up.</Text> : unpaid.map((inv) => {
            const st = STATUS[inv.status] || STATUS.upcoming;
            return (
              <View key={inv.id} style={[styles.balanceCard, { borderLeftColor: st.color, marginBottom: 10 }]}>
                <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
                  <Text style={styles.balanceLabel}>{inv.description || 'Rent'} · {inv.status === 'due_at_signing' ? 'due when you sign' : `due ${inv.due_date}`}</Text>
                  <Text style={{ color: st.color, fontWeight: '700', fontSize: 12 }}>{st.label}{inv.status === 'late' ? ` · ${inv.days_late} day${inv.days_late === 1 ? '' : 's'}` : ''}</Text>
                </View>
                <Text style={[styles.balanceValue, { color: st.color }]}>{money(inv.balance)}</Text>
                <Text style={styles.balanceLabel}>
                  {money(inv.amount_due)} {(inv.kind === 'deposit' ? 'deposit' : 'rent')}{inv.late_fees > 0 ? ` + ${money(inv.late_fees)} late fee` : ''}{inv.paid_so_far > 0 ? ` · ${money(inv.paid_so_far)} paid so far` : ''}
                </Text>
                <TouchableOpacity style={styles.newBtn} onPress={() => setPayFor(inv)}>
                  <Text style={styles.newBtnText}>Pay</Text>
                </TouchableOpacity>
              </View>
            );
          })}
          <TouchableOpacity style={[styles.newBtn, { alignSelf: 'flex-start', marginBottom: 14 }]} onPress={payAhead}>
            <Text style={styles.newBtnText}>Pay next month ahead</Text>
          </TouchableOpacity>

          {/* Saved payment method + autopay */}
          <Text style={styles.sectionLabel}>Saved payment method</Text>
          <View style={{ backgroundColor: '#13161f', borderRadius: 12, padding: 16, borderWidth: 1, borderColor: '#1e2130', marginBottom: 14 }}>
            {pm && pm.saved ? (
              <>
                <Text style={{ color: '#e2e8f0', fontWeight: '600' }}>{pm.kind === 'us_bank_account' ? '🏦' : '💳'}  {(pm.brand || (pm.kind === 'us_bank_account' ? 'Bank account' : 'Card'))} ending {pm.last4}</Text>
                <Text style={{ color: '#64748b', fontSize: 12, marginTop: 6 }}>
                  {pm.paused ? 'Autopay is paused after failed attempts. Replace your payment method and turn it on again.'
                    : pm.autopay ? 'Autopay is ON: rent is charged on the due date.' : 'Autopay is off. You can still pay manually.'}
                </Text>
                <View style={{ flexDirection: 'row', gap: 10, marginTop: 12, flexWrap: 'wrap' }}>
                  <TouchableOpacity style={styles.newBtn} onPress={toggleAuto}><Text style={styles.newBtnText}>{pm.autopay ? 'Turn autopay off' : 'Turn autopay on'}</Text></TouchableOpacity>
                  <TouchableOpacity style={styles.newBtn} onPress={savePm}><Text style={styles.newBtnText}>Replace</Text></TouchableOpacity>
                  <TouchableOpacity onPress={removePm} style={{ paddingVertical: 8 }}><Text style={{ color: '#f87171', fontSize: 13 }}>Remove</Text></TouchableOpacity>
                </View>
              </>
            ) : (
              <>
                <Text style={{ color: '#64748b', fontSize: 12 }}>Save a card or bank account so you can pay faster or turn on autopay. It is stored securely by Stripe, not in this app.</Text>
                <TouchableOpacity style={[styles.newBtn, { alignSelf: 'flex-start', marginTop: 12 }]} onPress={savePm}><Text style={styles.newBtnText}>Add card or bank account</Text></TouchableOpacity>
              </>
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
            <Text style={{ color: '#94a3b8', fontSize: 12, marginBottom: 6 }}>What kind of problem? (we send it to the right person)</Text>
            <View style={{ marginBottom: 12 }}>
              <Chips value={category} onChange={setCategory} options={['auto', 'plumbing', 'electrical', 'hvac', 'appliance', 'locksmith', 'pest', 'roofing', 'painting', 'landscaping', 'general'].map(t => ({ key: t, label: t === 'auto' ? 'Not sure' : t.charAt(0).toUpperCase() + t.slice(1) }))} />
            </View>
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
