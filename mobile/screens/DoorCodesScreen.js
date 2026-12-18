// mobile/screens/DoorCodesScreen.js — tenant door code (tenant chooses own 4-digit code;
// admin can set/reset/revoke for a lease). The code itself is never shown back by the server.
import React, { useCallback, useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity,
  ActivityIndicator, Alert, TextInput, Platform,
} from 'react-native';
import { doorCodeService } from '../api/services';
import { confirmAction } from '../utils/confirm';
import { tc } from '../theme';

const STATUS = {
  pending:  { label: 'Sending to building…', color: '#f59e0b', hint: 'Saved. It starts working once the building connector confirms it (usually under a minute).' },
  active:   { label: 'Active',               color: '#34d399', hint: 'This code opens the building doors on your lease.' },
  revoking: { label: 'Removing…',            color: '#f59e0b', hint: 'Removal was sent to the building. It keeps retrying until the panel confirms.' },
  revoked:  { label: 'Removed',              color: '#64748b', hint: 'This code no longer works anywhere.' },
  conflict: { label: 'Choose another code',  color: '#f87171', hint: 'That code is already in use in this building. Pick a different 4-digit code.' },
};
const TRIVIAL = new Set(['0000','1111','2222','3333','4444','5555','6666','7777','8888','9999',
  '1234','4321','1212','2121','1122','2211','2580','0852']);

function validate(code) {
  if (!/^\d{4}$/.test(code)) return 'Your door code must be exactly 4 digits';
  if (code[0] === '0') return "Your door code can't start with 0";
  if (TRIVIAL.has(code)) return 'That code is too easy to guess — choose another';
  return null;
}
const say = (t, m) => (Platform.OS === 'web' && typeof window !== 'undefined' && window.alert
  ? window.alert(`${t}\n${m}`) : Alert.alert(t, m));

export default function DoorCodesScreen({ route }) {
  const { mode = 'tenant', leaseId = null, tenantName = null, hasLease = true } = route.params || {};
  const isAdmin = mode === 'admin';
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState('');
  const [confirm, setConfirm] = useState('');
  const [password, setPassword] = useState('');

  const load = useCallback(async () => {
    try {
      const list = await doorCodeService.list(isAdmin && leaseId ? { lease_id: leaseId } : {});
      setRows(Array.isArray(list) ? list : []);
    } catch (e) { say('Door code', e.message); }
    finally { setLoading(false); }
  }, [isAdmin, leaseId]);

  useEffect(() => { load(); }, [load]);

  const live = rows.find(r => ['pending', 'active', 'revoking', 'conflict'].includes(r.status)) || null;
  const needsPassword = !isAdmin && live && ['pending', 'active'].includes(live.status);

  const save = async () => {
    const err = validate(code);
    if (err) return say('Door code', err);
    if (code !== confirm) return say('Door code', 'The two codes do not match');
    if (needsPassword && !password) return say('Door code', 'Enter your account password to change your door code');
    setBusy(true);
    try {
      const body = { code };
      if (isAdmin && leaseId) body.lease_id = leaseId;
      if (needsPassword) body.password = password;
      const r = await doorCodeService.set(body);
      setCode(''); setConfirm(''); setPassword('');
      say('✓ Door code saved', r.msg || 'Code saved. It works once the building connector confirms it.');
      await load();
    } catch (e) { say('Door code', e.message); }
    finally { setBusy(false); }
  };

  const revoke = (row) => confirmAction(
    'Remove door code?',
    'The code will stop working at every building door. Removal keeps retrying until the panel confirms it.',
    async () => {
      setBusy(true);
      try { await doorCodeService.revoke(row.id); await load(); }
      catch (e) { say('Door code', e.message); }
      finally { setBusy(false); }
    }, 'Remove code');

  if (loading) return <ActivityIndicator color="#4f8ef7" style={{ flex: 1, backgroundColor: tc('#0f1117') }} size="large" />;

  const st = live ? (STATUS[live.status] || STATUS.pending) : null;
  return (
    <ScrollView style={styles.container} contentContainerStyle={styles.scroll}>
      <Text style={styles.title}>{isAdmin ? `Door code${tenantName ? ` — ${tenantName}` : ''}` : 'My door code'}</Text>
      <Text style={styles.sub}>
        {isAdmin
          ? 'Set or reset the 4-digit code for this lease, or remove it. When the tenant moves out, the code is removed from every door automatically.'
          : 'Choose your own 4-digit code for the building doors. When you move out, it stops working everywhere.'}
      </Text>

      {!hasLease && !live ? (
        <View style={[styles.card, { borderLeftColor: '#f59e0b' }]}>
          <Text style={styles.cardLabel}>Assign a lease first</Text>
          <Text style={[styles.status, { color: '#f59e0b' }]}>No lease/unit yet</Text>
          <Text style={styles.hint}>{isAdmin
            ? 'Move this tenant into a unit (create their lease) first. Then come back here to set their 4-digit door code — it is tied to the lease, so move-out removes it from every door automatically.'
            : 'Management has not assigned your lease/unit yet. Once they do, you can choose your own 4-digit door code here.'}</Text>
        </View>
      ) : null}

      <View style={[styles.card, { borderLeftColor: st ? st.color : '#475569' }]}>
        <Text style={styles.cardLabel}>Status</Text>
        <Text style={[styles.status, { color: st ? st.color : '#94a3b8' }]}>{st ? st.label : 'No code yet'}</Text>
        <Text style={styles.hint}>{st ? st.hint : hasLease ? 'Set a code below and it will be sent to the building doors.' : 'A code can be set once a lease/unit is assigned.'}</Text>
        {live?.property_name ? <Text style={styles.meta}>{live.property_name}</Text> : null}
        {live?.valid_until ? <Text style={styles.meta}>Works until {String(live.valid_until).slice(0, 10)} (lease end)</Text> : null}
        {live?.last_synced_at ? <Text style={styles.meta}>Confirmed by building {String(live.last_synced_at).replace('T', ' ').slice(0, 16)} UTC</Text> : null}
        {live?.last_error && live.status !== 'conflict' ? <Text style={[styles.meta, { color: '#f59e0b' }]}>Last problem: {live.last_error}</Text> : null}
        <TouchableOpacity onPress={load} style={{ marginTop: 10 }}>
          <Text style={{ color: tc('#4f8ef7'), fontSize: 13, fontWeight: '600' }}>Refresh status</Text>
        </TouchableOpacity>
      </View>

      {(hasLease || live) && (!live || live.status !== 'revoking') ? (
        <View style={styles.card}>
          <Text style={styles.cardLabel}>{live ? 'Change code' : 'Set code'}</Text>
          <Text style={styles.hint}>Exactly 4 digits, can't start with 0, nothing obvious like 1234. The code is never shown here after you save it.</Text>
          <TextInput style={styles.codeInput} placeholder="••••" placeholderTextColor="#475569"
            keyboardType="number-pad" maxLength={4} secureTextEntry value={code}
            onChangeText={t => setCode(t.replace(/\D/g, '').slice(0, 4))} />
          <TextInput style={styles.codeInput} placeholder="Repeat code" placeholderTextColor="#475569"
            keyboardType="number-pad" maxLength={4} secureTextEntry value={confirm}
            onChangeText={t => setConfirm(t.replace(/\D/g, '').slice(0, 4))} />
          {needsPassword ? (
            <TextInput style={styles.input} placeholder="Your account password (to change the code)"
              placeholderTextColor="#475569" secureTextEntry value={password} onChangeText={setPassword} />
          ) : null}
          <TouchableOpacity style={styles.primaryBtn} onPress={save} disabled={busy}>
            {busy ? <ActivityIndicator color="#fff" size="small" />
              : <Text style={styles.primaryText}>{live ? 'Change my code' : 'Save code'}</Text>}
          </TouchableOpacity>
        </View>
      ) : null}

      {live && live.status !== 'revoked' ? (
        <TouchableOpacity style={styles.dangerBtn} onPress={() => revoke(live)} disabled={busy}>
          <Text style={styles.dangerText}>Remove code from all doors</Text>
        </TouchableOpacity>
      ) : null}

      {rows.filter(r => r !== live).length ? (
        <>
          <Text style={styles.sectionLabel}>Earlier codes</Text>
          {rows.filter(r => r !== live).map(r => (
            <View key={r.id} style={styles.row}>
              <Text style={styles.rowText}>{r.property_name || 'Building'}</Text>
              <Text style={{ color: (STATUS[r.status] || STATUS.revoked).color, fontSize: 13, fontWeight: '600' }}>
                {(STATUS[r.status] || {}).label || r.status}
              </Text>
            </View>
          ))}
        </>
      ) : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  scroll: { padding: 20, paddingBottom: 40 },
  title: { fontSize: 22, fontWeight: '700', color: '#e2e8f0' },
  sub: { fontSize: 13, color: '#94a3b8', marginTop: 6, marginBottom: 16, lineHeight: 18 },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 16, marginBottom: 14, borderWidth: 1, borderColor: '#1e2130', borderLeftWidth: 4 },
  cardLabel: { fontSize: 12, color: '#64748b', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8 },
  status: { fontSize: 20, fontWeight: '700' },
  hint: { fontSize: 13, color: '#94a3b8', marginTop: 6, lineHeight: 18 },
  meta: { fontSize: 12, color: '#64748b', marginTop: 6 },
  codeInput: { backgroundColor: '#1a1d27', borderRadius: 10, padding: 14, color: '#e2e8f0', fontSize: 22, letterSpacing: 8, textAlign: 'center', borderWidth: 1, borderColor: '#2e3450', marginTop: 12 },
  input: { backgroundColor: '#1a1d27', borderRadius: 10, padding: 14, color: '#e2e8f0', fontSize: 14, borderWidth: 1, borderColor: '#2e3450', marginTop: 12 },
  primaryBtn: { backgroundColor: '#4f8ef7', borderRadius: 10, padding: 14, alignItems: 'center', marginTop: 14 },
  primaryText: { color: '#fff', fontSize: 15, fontWeight: '700' },
  dangerBtn: { borderRadius: 10, padding: 14, alignItems: 'center', borderWidth: 1, borderColor: '#f87171', marginBottom: 14 },
  dangerText: { color: '#f87171', fontWeight: '700' },
  sectionLabel: { fontSize: 12, fontWeight: '700', color: '#475569', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 10, marginTop: 6 },
  row: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: '#1a1d27' },
  rowText: { color: '#94a3b8', fontSize: 14 },
});
