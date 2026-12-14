// A new property company signs up on its own: picks a plan, gets a free trial, and is logged straight in.
import React, { useEffect, useState } from 'react';
import { View, Text, TextInput, TouchableOpacity, StyleSheet, ScrollView, ActivityIndicator, KeyboardAvoidingView, Platform } from 'react-native';
import { authService } from '../api/AuthService';

const money = (n) => `$${Number(n).toLocaleString(undefined, { maximumFractionDigits: 0 })}`;

export default function SignupScreen({ navigation }) {
  const [info, setInfo] = useState(null);
  const [loadErr, setLoadErr] = useState('');
  const [v, setV] = useState({ company: '', name: '', email: '', password: '', website: '' });
  const [plan, setPlan] = useState('access');
  const [cycle, setCycle] = useState('monthly');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [done, setDone] = useState('');       // the address the confirmation link went to

  useEffect(() => { authService.signupPlans().then(setInfo).catch(e => setLoadErr(e.message)); }, []);

  const submit = async () => {
    setErr('');
    if (!v.company.trim() || !v.name.trim() || !v.email.trim()) { setErr('Fill in your company, your name and your email.'); return; }
    if (v.password.length < 12) { setErr('The password needs at least 12 characters.'); return; }
    setBusy(true);
    try {
      await authService.signup({ ...v, email: v.email.trim(), plan, cycle });
      setDone(v.email.trim());
    } catch (e) { setErr(e.message); }
    finally { setBusy(false); }
  };

  if (done) {
    return (
      <View style={s.center}>
        <Text style={s.h1}>Check your email</Text>
        <Text style={[s.muted, { textAlign: 'center', maxWidth: 420 }]}>We sent a link to {done}. Open it to confirm your address and start your free trial.</Text>
        <TouchableOpacity onPress={() => navigation.reset({ index: 0, routes: [{ name: 'Dashboard' }] })}><Text style={s.link}>Continue</Text></TouchableOpacity>
      </View>
    );
  }
  if (loadErr) return <View style={s.center}><Text style={s.err}>{loadErr}</Text></View>;
  if (!info) return <View style={s.center}><ActivityIndicator color="#4f8ef7" size="large" /></View>;
  if (!info.open) {
    return (
      <View style={s.center}>
        <Text style={s.h1}>Sign-up isn't open right now</Text>
        <Text style={s.muted}>Contact us to get an EstateCore account.</Text>
        <TouchableOpacity onPress={() => navigation.replace('Login')}><Text style={s.link}>Back to sign in</Text></TouchableOpacity>
      </View>
    );
  }
  const chosen = info.plans.find(p => p.id === plan) || info.plans[0];
  const price = cycle === 'yearly' ? chosen.price_year : chosen.price_month;
  const fee = cycle === 'yearly' ? info.setup_fee_yearly : info.setup_fee;

  return (
    <KeyboardAvoidingView style={s.page} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={s.wrap} keyboardShouldPersistTaps="handled">
        <Text style={s.h1}>Start your free trial</Text>
        <Text style={s.muted}>{info.trial_days} days free. No card needed to start.</Text>

        <View style={s.cycleRow}>
          {['monthly', 'yearly'].map(c => (
            <TouchableOpacity key={c} onPress={() => setCycle(c)} style={[s.cycle, cycle === c && s.cycleOn]}>
              <Text style={[s.cycleText, cycle === c && { color: '#fff' }]}>{c === 'monthly' ? 'Monthly' : 'Yearly'}</Text>
            </TouchableOpacity>
          ))}
        </View>
        {info.plans.map(p => (
          <TouchableOpacity key={p.id} style={[s.plan, plan === p.id && s.planOn]} onPress={() => setPlan(p.id)} activeOpacity={0.85}>
            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline' }}>
              <Text style={s.planName}>{plan === p.id ? '✓ ' : ''}{p.name}</Text>
              <Text style={s.planPrice}>{money(cycle === 'yearly' ? p.price_year : p.price_month)}<Text style={s.per}>/{cycle === 'yearly' ? 'year' : 'month'}</Text></Text>
            </View>
            <Text style={s.planIncl}>{p.includes}</Text>
          </TouchableOpacity>
        ))}
        <Text style={s.terms}>
          Free until the trial ends. Then {money(price)} a {cycle === 'yearly' ? 'year' : 'month'}
          {fee > 0 ? `, plus a one-time ${money(fee)} setup fee on the first bill${cycle === 'monthly' && info.setup_fee_yearly < info.setup_fee ? ` (${money(info.setup_fee_yearly)} on a yearly plan)` : ''}` : ''}.
          {' '}Add your card any time before the trial ends; you can change plans or cancel.
        </Text>

        {[['company', 'Company name'], ['name', 'Your name'], ['email', 'Email (your login)'], ['password', 'Password (12+ characters)']].map(([k, label]) => (
          <TextInput key={k} style={s.input} placeholder={label} placeholderTextColor="#64748b" value={v[k]}
            onChangeText={t => setV(x => ({ ...x, [k]: t }))} secureTextEntry={k === 'password'}
            autoCapitalize={k === 'email' || k === 'password' ? 'none' : 'words'} keyboardType={k === 'email' ? 'email-address' : 'default'} />
        ))}
        {/* left empty by people; bots fill it in */}
        <TextInput style={{ height: 0, width: 0, opacity: 0, position: 'absolute' }} value={v.website}
          onChangeText={t => setV(x => ({ ...x, website: t }))} accessibilityElementsHidden importantForAccessibility="no-hide-descendants" />
        {err ? <Text style={s.err}>{err}</Text> : null}
        <TouchableOpacity style={[s.btn, busy && { opacity: 0.6 }]} onPress={submit} disabled={busy}>
          {busy ? <ActivityIndicator color="#fff" /> : <Text style={s.btnText}>Start free trial</Text>}
        </TouchableOpacity>
        <TouchableOpacity onPress={() => navigation.goBack()} style={{ marginTop: 18, alignItems: 'center' }}>
          <Text style={s.link}>I already have an account</Text>
        </TouchableOpacity>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const s = StyleSheet.create({
  page: { flex: 1, backgroundColor: '#0f1117' },
  center: { flex: 1, backgroundColor: '#0f1117', alignItems: 'center', justifyContent: 'center', padding: 24 },
  wrap: { padding: 22, paddingTop: 60, paddingBottom: 60, width: '100%', maxWidth: 560, alignSelf: 'center' },
  h1: { color: '#e2e8f0', fontSize: 24, fontWeight: '800', marginBottom: 4 },
  muted: { color: '#94a3b8', fontSize: 14, marginBottom: 16 },
  cycleRow: { flexDirection: 'row', gap: 8, marginBottom: 12 },
  cycle: { flex: 1, padding: 10, borderRadius: 10, borderWidth: 1, borderColor: '#2e3450', backgroundColor: '#1a1d27', alignItems: 'center' },
  cycleOn: { backgroundColor: '#4f8ef7', borderColor: '#4f8ef7' },
  cycleText: { color: '#94a3b8', fontWeight: '700' },
  plan: { backgroundColor: '#13161f', borderRadius: 12, borderWidth: 1, borderColor: '#1e2130', padding: 14, marginBottom: 10 },
  planOn: { borderColor: '#4f8ef7', borderWidth: 2 },
  planName: { color: '#e2e8f0', fontSize: 17, fontWeight: '800' },
  planPrice: { color: '#e2e8f0', fontSize: 18, fontWeight: '800' }, per: { color: '#64748b', fontSize: 12, fontWeight: '600' },
  planIncl: { color: '#94a3b8', fontSize: 13, marginTop: 6, lineHeight: 18 },
  terms: { color: '#94a3b8', fontSize: 13, lineHeight: 19, marginVertical: 12 },
  input: { backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450', borderRadius: 10, padding: 13, marginBottom: 12, color: '#e2e8f0', fontSize: 15 },
  err: { color: '#f87171', marginBottom: 10 },
  btn: { backgroundColor: '#4f8ef7', borderRadius: 10, padding: 15, alignItems: 'center', marginTop: 4 },
  btnText: { color: '#fff', fontSize: 16, fontWeight: '700' },
  link: { color: '#4f8ef7', fontSize: 14, marginTop: 10 },
});
