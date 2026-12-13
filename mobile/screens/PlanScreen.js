// The client's own EstateCore plan: trial, card, plan changes, paying when something is overdue.
import React, { useCallback, useEffect, useState } from 'react';
import { View, Text, StyleSheet, ScrollView, TouchableOpacity, ActivityIndicator, Alert, Linking, Platform } from 'react-native';
import { planService } from '../api/services';
import { askYesNo } from '../utils/confirm';

const money = (n) => `$${Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
const day = (iso) => { if (!iso) return ''; const [y, m, d] = iso.split('-').map(Number); return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: 'long', day: 'numeric', year: 'numeric' }); };
const say = (t, m) => (Platform.OS === 'web' ? window.alert(`${t}\n\n${m || ''}`) : Alert.alert(t, m));
const STATUS = {
  trialing: ['Free trial', '#a78bfa'], active: ['Active', '#34d399'], past_due: ['Payment needed', '#f59e0b'],
  suspended: ['Paused', '#f87171'], canceled: ['Ended', '#f87171'],
};

export default function PlanScreen({ navigation, route }) {
  const [p, setP] = useState(null);
  const [busy, setBusy] = useState(false);
  const welcome = route?.params?.welcome;

  const load = useCallback(async () => {
    try { setP(await planService.get()); } catch (e) { say('Could not load your plan', e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const go = async (fn) => {
    setBusy(true);
    try { const r = await fn(); if (r && r.url) Linking.openURL(r.url); }
    catch (e) { say('Plan', e.message); }
    finally { setBusy(false); }
  };
  const change = async (plan, cycle) => {
    const target = p.plans.find(x => x.id === plan);
    const price = cycle === 'yearly' ? target.price_year : target.price_month;
    const ok = await askYesNo('Change plan?', `${target.name}, ${money(price)} a ${cycle === 'yearly' ? 'year' : 'month'}.${p.card_on_file ? ' Your next bill is adjusted for the difference.' : ''}`, 'Change', 'Cancel');
    if (!ok) return;
    setBusy(true);
    try { setP(await planService.change({ plan, cycle })); } catch (e) { say('Could not change the plan', e.message); }
    finally { setBusy(false); }
  };

  if (!p) return <View style={s.container}><ActivityIndicator color="#4f8ef7" style={{ marginTop: 120 }} size="large" /></View>;

  const [label, color] = STATUS[p.status] || ['', '#94a3b8'];
  const overdue = ['past_due', 'suspended', 'canceled'].includes(p.status);
  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title}>Your plan</Text>
        <View style={{ width: 50 }} />
      </View>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 60 }}>
        {p.exempt ? (
          <View style={s.card}><Text style={s.big}>Your account is free</Text><Text style={s.muted}>There's no plan to pay.</Text></View>
        ) : (
          <>
            {welcome ? <Text style={s.welcome}>Welcome! Your account is ready. Add your buildings from the dashboard; your free trial has started.</Text> : null}
            <View style={s.card}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
                <Text style={s.big}>{p.plan_name} · {money(p.price)}/{p.cycle === 'yearly' ? 'year' : 'month'}</Text>
                <Text style={[s.badge, { color, borderColor: color }]}>{label}</Text>
              </View>
              {p.status === 'trialing' ? (
                <Text style={s.muted}>Free until {day(p.trial_ends)} ({p.trial_days_left} day{p.trial_days_left === 1 ? '' : 's'} left). {p.card_on_file ? 'Your card is on file: the plan starts automatically then.' : 'Add a card before then to keep going. Nothing is charged until the trial ends.'}</Text>
              ) : null}
              {p.setup_fee > 0 && !p.setup_fee_charged ? (
                <Text style={s.muted}>One-time setup fee of {money(p.setup_fee)} on the first bill{p.cycle === 'monthly' ? ' (less on a yearly plan)' : ''}.</Text>
              ) : null}
              {p.status === 'past_due' ? (
                <Text style={[s.muted, { color: '#f59e0b' }]}>A payment is overdue. Please pay by {day(p.pause_on)}, or your team's logins will be paused. Tenants and gates keep working either way.</Text>
              ) : null}
              {p.status === 'suspended' ? (
                <Text style={[s.muted, { color: '#f87171' }]}>Your team's logins are paused until the plan is paid. Tenants can still pay rent and gates keep working.</Text>
              ) : null}
              <View style={s.btnRow}>
                {overdue ? <Btn primary label="Pay now" busy={busy} onPress={() => go(planService.payNow)} /> : null}
                {!overdue && !p.card_on_file ? <Btn primary label="Add a card" busy={busy} onPress={() => go(planService.checkout)} /> : null}
                {p.card_on_file ? <Btn label="Update card · invoices" busy={busy} onPress={() => go(planService.portal)} /> : null}
              </View>
              {!p.stripe_ready ? <Text style={[s.muted, { marginTop: 8 }]}>Online card payments for plans aren't switched on yet. We'll be in touch.</Text> : null}
            </View>

            <Text style={s.label}>Plans</Text>
            {p.plans.map(x => {
              const mine = x.id === p.plan;
              return (
                <View key={x.id} style={[s.card, mine && { borderColor: '#4f8ef7' }]}>
                  <View style={{ flexDirection: 'row', justifyContent: 'space-between' }}>
                    <Text style={s.planName}>{mine ? '✓ ' : ''}{x.name}</Text>
                    <Text style={s.planName}>{money(x.price_month)}<Text style={s.per}>/month</Text></Text>
                  </View>
                  <Text style={s.muted}>{x.includes}</Text>
                  <View style={s.btnRow}>
                    {!mine ? <Btn label={`Switch to ${x.name}`} busy={busy} onPress={() => change(x.id, p.cycle)} /> : null}
                    {mine ? <Btn label={p.cycle === 'yearly' ? 'Pay monthly instead' : `Pay yearly (${money(x.price_year)}/year)`} busy={busy}
                      onPress={() => change(x.id, p.cycle === 'yearly' ? 'monthly' : 'yearly')} /> : null}
                  </View>
                </View>
              );
            })}
          </>
        )}
      </ScrollView>
    </View>
  );
}

function Btn({ label, onPress, primary, busy }) {
  return (
    <TouchableOpacity style={[s.btn, primary && s.btnPrimary, busy && { opacity: 0.6 }]} onPress={onPress} disabled={busy}>
      <Text style={[s.btnText, primary && { color: '#fff' }]}>{label}</Text>
    </TouchableOpacity>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  back: { color: '#4f8ef7', fontSize: 15 }, title: { fontSize: 18, fontWeight: '700', color: '#e2e8f0' },
  welcome: { color: '#34d399', fontSize: 14, marginBottom: 12, lineHeight: 20 },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 14, borderWidth: 1, borderColor: '#1e2130', marginBottom: 10 },
  big: { color: '#e2e8f0', fontSize: 17, fontWeight: '800', flexShrink: 1 },
  muted: { color: '#94a3b8', fontSize: 13, lineHeight: 19, marginTop: 8 },
  badge: { fontSize: 12, fontWeight: '700', borderWidth: 1, borderRadius: 6, paddingHorizontal: 8, paddingVertical: 3, overflow: 'hidden' },
  label: { fontSize: 12, fontWeight: '600', color: '#475569', letterSpacing: 1, marginBottom: 8, marginTop: 14, textTransform: 'uppercase' },
  planName: { color: '#e2e8f0', fontSize: 16, fontWeight: '800' }, per: { color: '#64748b', fontSize: 12 },
  btnRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 12 },
  btn: { paddingHorizontal: 12, paddingVertical: 9, borderRadius: 8, backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450' },
  btnPrimary: { backgroundColor: '#4f8ef7', borderColor: '#4f8ef7' },
  btnText: { color: '#cbd5e1', fontWeight: '600', fontSize: 13 },
});
