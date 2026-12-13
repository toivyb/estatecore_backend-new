// Opened from the password-reset email: choose a new password, then log in.
import React, { useState } from 'react';
import { View, Text, TextInput, TouchableOpacity, StyleSheet, ActivityIndicator } from 'react-native';
import { authService } from '../api/AuthService';

export default function ResetPasswordScreen({ navigation, route }) {
  const token = (route.params || {}).token || '';
  const [pw, setPw] = useState('');
  const [pw2, setPw2] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [done, setDone] = useState(false);

  const toLogin = () => {
    if (typeof window !== 'undefined' && window.history && window.history.replaceState) window.history.replaceState(null, '', '/');
    navigation.replace('Login');
  };
  const submit = async () => {
    if (pw.length < 12) return setMsg('Use at least 12 characters.');
    if (pw !== pw2) return setMsg("The two passwords don't match.");
    setBusy(true); setMsg('');
    try { await authService.resetPassword(token, pw); setDone(true); }
    catch (e) { setMsg(e.message); }
    finally { setBusy(false); }
  };

  return (
    <View style={s.container}>
      <View style={s.card}>
        <Text style={s.title}>{done ? 'Password changed' : 'Choose a new password'}</Text>
        {done ? (
          <>
            <Text style={s.sub}>You can log in with your new password now. You were signed out everywhere else.</Text>
            <TouchableOpacity style={s.btn} onPress={toLogin}><Text style={s.btnText}>Go to log in</Text></TouchableOpacity>
          </>
        ) : !token ? (
          <>
            <Text style={s.sub}>This link is incomplete. Ask for a new one with "Forgot password?" on the log-in screen.</Text>
            <TouchableOpacity style={s.btn} onPress={toLogin}><Text style={s.btnText}>Go to log in</Text></TouchableOpacity>
          </>
        ) : (
          <>
            <TextInput style={s.input} placeholder="New password (12+ characters)" placeholderTextColor="#475569" secureTextEntry value={pw} onChangeText={setPw} autoCapitalize="none" />
            <TextInput style={s.input} placeholder="Type it again" placeholderTextColor="#475569" secureTextEntry value={pw2} onChangeText={setPw2} autoCapitalize="none" />
            {msg ? <Text style={s.err}>{msg}</Text> : null}
            <TouchableOpacity style={s.btn} onPress={submit} disabled={busy}>
              {busy ? <ActivityIndicator color="#fff" /> : <Text style={s.btnText}>Save new password</Text>}
            </TouchableOpacity>
            <TouchableOpacity onPress={toLogin} style={{ marginTop: 14, alignItems: 'center' }}><Text style={{ color: '#4f8ef7' }}>Back to log in</Text></TouchableOpacity>
          </>
        )}
      </View>
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, justifyContent: 'center', alignItems: 'center', backgroundColor: '#0f1117', padding: 24 },
  card: { width: '100%', maxWidth: 420, backgroundColor: '#13161f', borderRadius: 14, padding: 22, borderWidth: 1, borderColor: '#1e2130' },
  title: { color: '#e2e8f0', fontSize: 20, fontWeight: '700', marginBottom: 14 },
  sub: { color: '#94a3b8', fontSize: 14, lineHeight: 20, marginBottom: 16 },
  input: { backgroundColor: '#1a1d27', borderRadius: 10, paddingHorizontal: 14, paddingVertical: 12, color: '#e2e8f0', fontSize: 15, borderWidth: 1, borderColor: '#2e3450', marginBottom: 12 },
  err: { color: '#f87171', marginBottom: 10 },
  btn: { backgroundColor: '#4f8ef7', borderRadius: 10, paddingVertical: 13, alignItems: 'center' },
  btnText: { color: '#fff', fontWeight: '700', fontSize: 15 },
});
