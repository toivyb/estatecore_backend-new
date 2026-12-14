// Settings: email, WhatsApp and payments (Stripe) — everything that used to need a server file.
import React, { useCallback, useEffect, useState } from 'react';
import { View, Text, StyleSheet, ScrollView, TouchableOpacity, ActivityIndicator, Alert, Linking } from 'react-native';
import { settingsService } from '../api/services';
import FormModal from '../components/FormModal';
import { Chips } from '../components/Pickers';
import ThemeToggle from '../components/ThemeToggle';
import { currentMode } from '../theme';

export default function SettingsScreen({ navigation }) {
  const [d, setD] = useState(null);
  const [stripe, setStripe] = useState(null);
  const [form, setForm] = useState(null);   // 'email' | 'whatsapp' | 'testEmail' | 'testWa'
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { setD(await settingsService.get()); } catch (e) { Alert.alert('Could not load', e.message); }
    try { setStripe(await settingsService.connectStatus()); } catch { setStripe({ error: true }); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const msg = (t, m) => (typeof window !== 'undefined' && window.alert ? window.alert(`${t}\n${m}`) : Alert.alert(t, m));

  const connect = async () => {
    setBusy(true);
    try {
      const r = await settingsService.connectOnboard();
      if (r.onboarding_url) Linking.openURL(r.onboarding_url); else msg('Stripe', 'No link was returned.');
    } catch (e) { msg('Stripe could not start', e.message); }
    finally { setBusy(false); }
  };

  if (!d) return <View style={s.container}><ActivityIndicator color="#4f8ef7" style={{ marginTop: 120 }} size="large" /></View>;
  const e = d.email, w = d.whatsapp, p = d.payments;
  const ready = stripe && !stripe.error && (stripe.charges_enabled || stripe.status === 'active' || stripe.onboarded);

  const emailFields = [
    { key: 'smtp_host', label: 'Mail server (e.g. smtp.gmail.com)', required: true },
    { key: 'smtp_port', label: 'Port (587 usual, 465 for SSL)', keyboard: 'numeric' },
    { key: 'smtp_user', label: 'Username' },
    { key: 'smtp_password', label: e.has_password ? 'Password (leave blank to keep saved)' : 'Password', secure: true },
    { key: 'mail_from', label: 'Send from (email address)', keyboard: 'email-address', required: true },
    { key: 'password', label: 'Your login password (to confirm)', secure: true, required: true },
  ];
  const waFields = (v) => [
    { key: 'provider', label: 'Provider', type: 'custom', render: (val, set) => (
      <Chips value={val || 'twilio'} onChange={set} options={[{ key: 'twilio', label: 'Twilio' }, { key: 'meta', label: 'Meta Cloud API' }]} />) },
    ...((v && v.provider === 'meta') ? [{ key: 'meta_phone_id', label: 'Phone number ID', required: true }]
      : [{ key: 'twilio_sid', label: 'Twilio Account SID', required: true }, { key: 'whatsapp_from', label: 'WhatsApp sender number (+1…)', keyboard: 'phone-pad', required: true }]),
    { key: 'token', label: w.has_token ? 'Auth token / access token (blank keeps saved)' : 'Auth token / access token', secure: true },
    ...((v && v.provider === 'meta')
      ? [{ key: 'wa_template', label: 'Approved template name (for announcements)', placeholder: 'e.g. tenant_notice' },
         { key: 'wa_template_lang', label: 'Template language code', placeholder: 'en_US' }]
      : [{ key: 'twilio_content_sid', label: 'Approved template Content SID (for announcements)', placeholder: 'HX…' }]),
    { key: 'password', label: 'Your login password (to confirm)', secure: true, required: true },
  ];

  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title}>Settings</Text>
        <View style={{ width: 50 }} />
      </View>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 60 }}>
        <Text style={s.label}>Appearance</Text>
        <View style={[s.card, { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }]}>
          <Text style={s.status}>Theme: {({ dark: 'Dark', light: 'Light', auto: 'Follow device' })[currentMode()]}</Text>
          <ThemeToggle style={{ marginRight: 0 }} />
        </View>

        {d.shared_with_clients ? <Text style={[s.sub, { marginBottom: 6 }]}>As platform admin, the email and WhatsApp you set here are also used for every client that hasn't set up its own.</Text> : null}
        <Text style={s.label}>Email</Text>
        <View style={s.card}>
          <Text style={s.status}>{e.active_source ? `✅ On (${({ app: 'set here', platform: "using the platform operator's email", server: 'set on the server' })[e.active_source] || 'on'})` : '⚠️ Not set up — no emails are being sent'}</Text>
          <Text style={s.sub}>Announcements to tenants, maintenance alerts to staff and password-reset links use this. {e.smtp_host ? `Server: ${e.smtp_host}:${e.smtp_port}` : ''}</Text>
          <View style={s.btnRow}>
            <TouchableOpacity style={s.btn} onPress={() => setForm('email')}><Text style={s.btnText}>{e.smtp_host ? 'Change' : 'Set up'}</Text></TouchableOpacity>
            {!!e.active_source && <TouchableOpacity style={s.btn2} onPress={() => setForm('testEmail')}><Text style={s.btn2Text}>Send test email</Text></TouchableOpacity>}
          </View>
        </View>

        <Text style={s.label}>WhatsApp</Text>
        <View style={s.card}>
          <Text style={s.status}>{w.configured ? `✅ On (${w.provider === 'meta' ? 'Meta Cloud API' : 'Twilio'})` : '⚠️ Not set up'}</Text>
          <Text style={s.sub}>Announcements go to tenants with a mobile number, and new jobs to maintenance staff. WhatsApp only delivers messages the person didn't start if you use a template approved by Meta (one variable, {'{{1}}'}, holding the message).{w.wa_template || w.twilio_content_sid ? ` Template in use: ${w.wa_template || w.twilio_content_sid}.` : ' No template saved yet, so messages outside a 24-hour chat window will be refused.'}</Text>
          {w.configured && !w.own ? <Text style={s.sub}>Using the platform operator's WhatsApp.</Text> : null}
          <View style={s.btnRow}>
            <TouchableOpacity style={s.btn} onPress={() => setForm('whatsapp')}><Text style={s.btnText}>{w.configured ? 'Change' : 'Set up'}</Text></TouchableOpacity>
            {w.configured && <TouchableOpacity style={s.btn2} onPress={() => setForm('testWa')}><Text style={s.btn2Text}>Send test message</Text></TouchableOpacity>}
          </View>
        </View>

        <Text style={s.label}>Payments (Stripe)</Text>
        <View style={s.card}>
          <Text style={s.status}>{p.platform_key_set ? '✅ Platform Stripe key is set' : '⚠️ Platform Stripe key is missing'}</Text>
          <Text style={s.sub}>Webhook secret: {p.webhook_secret_set ? 'set' : 'missing'}. {d.shared_with_clients ? 'Edit the keys under Server settings.' : 'The platform admin manages these keys.'}</Text>
          {!p.connect_webhook_secret_set && <Text style={[s.sub, { color: '#f59e0b' }]}>⚠️ The Connect webhook secret is missing, so payments and autopay results won't be recorded.</Text>}
          <Text style={s.sub}>In Stripe → Developers → Webhooks (Connect), send these events to {p.webhook_urls ? p.webhook_urls.connect : '/payments/connect/webhook'}: {(p.connect_webhook_events || []).join(', ')}.</Text>
          {d.shared_with_clients ? (
            <TouchableOpacity style={[s.btn, { alignSelf: 'flex-start', marginTop: 10 }]} onPress={() => navigation.navigate('ServerSettings')}><Text style={s.btnText}>Server settings (Stripe keys, rent rules…)</Text></TouchableOpacity>
          ) : null}
          {!d.shared_with_clients ? <Text style={[s.status, { marginTop: 12 }]}>{ready ? '✅ Your Stripe account is connected for receiving rent' : 'Your account for receiving rent is not connected yet'}</Text> : null}
          {stripe && !stripe.error && !d.shared_with_clients ? (
            <Text style={s.sub}>Tenants' online payments go straight into your own Stripe account and Stripe pays them out to your bank. {Number(stripe.platform_fee_percent) > 0 ? `EstateCore keeps ${stripe.platform_fee_percent}% of each online payment.` : `No EstateCore fee${stripe.fee_free_until ? ` until ${stripe.fee_free_until}` : ''}.`} Stripe's processing fees are charged by Stripe to your account.</Text>
          ) : null}
          {d.shared_with_clients ? (
            <Text style={s.sub}>As platform admin you don't connect an account here: each client connects their own (from their client page or their Settings), and your cut lands in the Stripe account whose secret key is saved in Server settings.</Text>
          ) : (
          <View style={s.btnRow}>
            <TouchableOpacity style={s.btn} disabled={busy} onPress={connect}><Text style={s.btnText}>{ready ? 'Open Stripe setup' : 'Connect Stripe account'}</Text></TouchableOpacity>
            <TouchableOpacity style={s.btn2} onPress={load}><Text style={s.btn2Text}>Refresh status</Text></TouchableOpacity>
          </View>
          )}
        </View>
      </ScrollView>

      <FormModal visible={form === 'email'} title="Email settings" submitLabel="Save"
        initialValues={{ smtp_host: e.smtp_host || '', smtp_port: String(e.smtp_port || 587), smtp_user: e.smtp_user || '', mail_from: e.mail_from || '' }}
        fields={emailFields} onClose={() => setForm(null)}
        onSubmit={async (v) => { await settingsService.saveEmail({ ...v, smtp_port: Number(v.smtp_port) || 587 }); await load(); }} />
      <FormModal visible={form === 'testEmail'} title="Send a test email" submitLabel="Send" initialValues={{ to: '' }}
        fields={[{ key: 'to', label: 'Send to (blank = your own email)', keyboard: 'email-address' }]} onClose={() => setForm(null)}
        onSubmit={async (v) => { const r = await settingsService.testEmail(v.to); msg('Email', r.message); }} />
      <FormModal visible={form === 'whatsapp'} title="WhatsApp settings" submitLabel="Save"
        initialValues={{ provider: w.provider || 'twilio', twilio_sid: w.twilio_sid || '', whatsapp_from: w.whatsapp_from || '', meta_phone_id: w.meta_phone_id || '', wa_template: w.wa_template || '', wa_template_lang: w.wa_template_lang || 'en_US', twilio_content_sid: w.twilio_content_sid || '' }}
        fields={waFields} onClose={() => setForm(null)}
        onSubmit={async (v) => { await settingsService.saveWhatsapp(v); await load(); }} />
      <FormModal visible={form === 'testWa'} title="Send a test WhatsApp" submitLabel="Send" initialValues={{ to: '' }}
        fields={[{ key: 'to', label: 'Your phone number (+1…)', keyboard: 'phone-pad', required: true }]} onClose={() => setForm(null)}
        onSubmit={async (v) => { const r = await settingsService.testWhatsapp(v.to); msg('WhatsApp', r.message); }} />
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  back: { color: '#4f8ef7', fontSize: 15 },
  title: { fontSize: 18, fontWeight: '700', color: '#e2e8f0' },
  label: { fontSize: 12, fontWeight: '600', color: '#475569', letterSpacing: 1, marginTop: 18, marginBottom: 8, textTransform: 'uppercase' },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 16, borderWidth: 1, borderColor: '#1e2130' },
  status: { color: '#e2e8f0', fontSize: 14, fontWeight: '600' },
  sub: { color: '#64748b', fontSize: 12, marginTop: 6, lineHeight: 17 },
  btnRow: { flexDirection: 'row', gap: 10, marginTop: 14, flexWrap: 'wrap' },
  btn: { backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 9 },
  btnText: { color: '#fff', fontWeight: '600', fontSize: 13 },
  btn2: { borderWidth: 1, borderColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 9 },
  btn2Text: { color: '#4f8ef7', fontWeight: '600', fontSize: 13 },
});
