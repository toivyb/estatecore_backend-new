// Change password — available to every role (owner, manager, maintenance, tenant).
import React, { useEffect, useRef, useState } from 'react';
import { View, Text, StyleSheet, TextInput, TouchableOpacity, ActivityIndicator, Alert, ScrollView, Platform } from 'react-native';
import { authService } from '../api/AuthService';
import { authApi } from '../api/services';

const MIN = 12;

export default function ChangePasswordScreen({ navigation }) {
  const [cur, setCur] = useState('');
  const [next, setNext] = useState('');
  const [again, setAgain] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  // Sign in with Google: tied to one Google account, turned on here with the password (browser app)
  const [googleId, setGoogleId] = useState(null);
  const [linked, setLinked] = useState(false);
  const [gMsg, setGMsg] = useState('');
  const curRef = useRef('');
  curRef.current = cur;
  useEffect(() => {
    authApi.me().then(m => setLinked(!!m.google_linked)).catch(() => {});
    if (Platform.OS === 'web' && typeof document !== 'undefined') {
      authService.authConfig().then(c => c && c.google_client_id && setGoogleId(c.google_client_id)).catch(() => {});
    }
  }, []);
  useEffect(() => {
    if (!googleId || linked) return undefined;
    let alive = true;
    const onCredential = async (resp) => {
      if (!curRef.current) { setGMsg('Type your current password above first, then press the Google button.'); return; }
      try {
        const r = await authApi.googleLink(resp.credential, curRef.current);
        if (alive) { setLinked(true); setGMsg(`Google sign-in is on (${r.google_email}).`); setCur(''); }
      } catch (e) { if (alive) setGMsg(e.message); }
    };
    const draw = () => {
      const g = window.google && window.google.accounts && window.google.accounts.id;
      const box = document.getElementById('google-link');
      if (!g || !box || !alive) return;
      g.initialize({ client_id: googleId, callback: onCredential, ux_mode: 'popup', auto_select: false });
      box.innerHTML = '';
      g.renderButton(box, { theme: 'outline', size: 'large', text: 'continue_with', shape: 'pill', width: 280 });
    };
    if (window.google && window.google.accounts) draw();
    else {
      let tag = document.getElementById('gsi-script');
      if (!tag) {
        tag = document.createElement('script');
        tag.id = 'gsi-script'; tag.src = 'https://accounts.google.com/gsi/client'; tag.async = true; tag.defer = true;
        document.head.appendChild(tag);
      }
      tag.addEventListener('load', draw);
    }
    return () => { alive = false; };
  }, [googleId, linked]);

  const submit = async () => {
    setErr('');
    if (!cur) return setErr('Enter your current password.');
    if (next.length < MIN) return setErr(`New password must be at least ${MIN} characters.`);
    if (next !== again) return setErr('The two new passwords do not match.');
    if (next === cur) return setErr('Choose a password different from the current one.');
    setBusy(true);
    try {
      await authApi.changePassword(cur, next);
      await authService.clearAll();          // the server signs out every device; sign in again with the new password
      Alert.alert('Password changed', 'Please log in with your new password.');
      navigation.replace('Login');
    } catch (e) {
      setErr(e.message === 'SESSION_EXPIRED' ? 'Your session expired. Log in again.' : e.message);
    } finally { setBusy(false); }
  };

  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title}>Change password</Text>
        <View style={{ width: 50 }} />
      </View>
      <ScrollView contentContainerStyle={{ padding: 20 }} keyboardShouldPersistTaps="handled">
        <Text style={s.label}>Current password</Text>
        <TextInput style={s.input} secureTextEntry value={cur} onChangeText={setCur} autoCapitalize="none" placeholderTextColor="#475569" />
        <Text style={s.label}>New password (at least {MIN} characters)</Text>
        <TextInput style={s.input} secureTextEntry value={next} onChangeText={setNext} autoCapitalize="none" placeholderTextColor="#475569" />
        <Text style={s.label}>Repeat new password</Text>
        <TextInput style={s.input} secureTextEntry value={again} onChangeText={setAgain} autoCapitalize="none" placeholderTextColor="#475569" onSubmitEditing={submit} />
        {!!err && <Text style={s.err}>{err}</Text>}
        <TouchableOpacity style={s.btn} onPress={submit} disabled={busy}>
          {busy ? <ActivityIndicator color="#fff" /> : <Text style={s.btnText}>Change password</Text>}
        </TouchableOpacity>
        <Text style={s.note}>You will be signed out on all devices and need to log in again.</Text>

        {googleId ? (
          <View style={{ marginTop: 30 }}>
            <Text style={[s.label, { fontWeight: '700' }]}>Sign in with Google</Text>
            {linked ? (
              <>
                <Text style={s.note}>On: this login opens with your Google account.</Text>
                <TouchableOpacity onPress={async () => { try { await authApi.googleUnlink(); setLinked(false); setGMsg('Google sign-in is off.'); } catch (e) { setGMsg(e.message); } }}>
                  <Text style={[s.note, { color: '#4f8ef7' }]}>Turn off</Text>
                </TouchableOpacity>
              </>
            ) : (
              <>
                <Text style={s.note}>Type your current password above, then choose your Google account:</Text>
                <View style={{ alignItems: 'center', marginTop: 10 }}><View nativeID="google-link" style={{ minHeight: 44 }} /></View>
              </>
            )}
            {gMsg ? <Text style={[s.note, { color: '#cbd5e1' }]}>{gMsg}</Text> : null}
          </View>
        ) : null}
      </ScrollView>
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  back: { color: '#4f8ef7', fontSize: 15 }, title: { fontSize: 18, fontWeight: '700', color: '#e2e8f0' },
  label: { color: '#94a3b8', fontSize: 13, marginTop: 16, marginBottom: 6 },
  input: { backgroundColor: '#13161f', borderWidth: 1, borderColor: '#1e2130', borderRadius: 10, padding: 12, color: '#e2e8f0', fontSize: 15 },
  err: { color: '#f87171', marginTop: 14, fontSize: 14 },
  btn: { backgroundColor: '#4f8ef7', borderRadius: 10, padding: 14, alignItems: 'center', marginTop: 22 },
  btnText: { color: '#fff', fontWeight: '700', fontSize: 15 },
  note: { color: '#64748b', fontSize: 12, marginTop: 14, textAlign: 'center' },
});
