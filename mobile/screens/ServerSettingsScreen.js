// Server settings (platform admin only): Stripe keys, web address, rent rules, gate key... Everything that used to
// need the server's .env file. Secrets are stored encrypted and never shown again (only the last 4 characters).
import React, { useCallback, useEffect, useState } from 'react';
import { View, Text, StyleSheet, ScrollView, TouchableOpacity, ActivityIndicator, Alert } from 'react-native';
import { platformService } from '../api/services';
import FormModal from '../components/FormModal';
import { Chips } from '../components/Pickers';

const SOURCE = { app: 'set here', server: 'from server file', default: 'default' };

function shown(f) {
  if (f.kind === 'secret') return f.set ? f.masked : 'Not set';
  if (f.value === '' || f.value == null) return f.default != null ? `${f.default} (default)` : 'Not set';
  return String(f.value);
}

export default function ServerSettingsScreen({ navigation }) {
  const [d, setD] = useState(null);
  const [editing, setEditing] = useState(null);     // section being edited
  const [resetting, setResetting] = useState(null); // field whose saved value is being removed

  const [bk, setBk] = useState(null);           // backups: last result and files
  const load = useCallback(async () => {
    try { setD(await platformService.get()); } catch (e) { Alert.alert('Could not load', e.message); }
    try { setBk(await platformService.backups()); } catch { setBk(null); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const say = (t, m) => Alert.alert(t, m);
  const testBills = async () => {
    try { const r = await platformService.testBillsInbox(); say('Bills mailbox', r.message); }
    catch (e) { say('Bills mailbox', e.message); }
  };
  const testStripe = async () => {
    try { const r = await platformService.testStripe(); say('Stripe', r.message); }
    catch (e) { say('Stripe', e.message); }
  };

  if (!d) return <View style={s.container}><ActivityIndicator color="#4f8ef7" style={{ marginTop: 120 }} size="large" /></View>;

  const fieldsFor = (sec) => [
    ...sec.fields.map(f => ({
      key: f.key,
      label: f.label + (f.min != null && f.max != null ? ` (${f.min}–${f.max})` : ''),
      ...(f.kind === 'yesno' ? { type: 'custom', render: (val, set) => (
        <Chips options={[{ key: 'yes', label: 'Yes' }, { key: 'no', label: 'No' }]} value={val || f.value || f.default} onChange={set} />) } : {}),
      secure: f.kind === 'secret',
      keyboard: f.kind === 'int' || f.kind === 'number' ? 'numeric' : (f.kind === 'emails' ? 'email-address' : 'default'),
      placeholder: f.kind === 'secret' ? (f.set ? `saved ${f.masked} — leave empty to keep` : (f.hint || '')) : (f.hint || (f.default != null ? `default ${f.default}` : '')),
    })),
    { key: '__password', label: 'Your login password (to confirm)', secure: true, required: true },
  ];

  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title}>Server settings</Text>
        <View style={{ width: 50 }} />
      </View>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 60 }}>
        {d.secrets_problem ? <Text style={[s.intro, { color: '#f87171', marginBottom: 10 }]}>⚠️ {d.secrets_problem}</Text> : null}
        <Text style={s.intro}>Anything saved here replaces the server file (.env) right away, no restart needed. Secret keys are stored encrypted and are never shown again, only their last 4 characters. Changing a setting asks for your password.</Text>

        {d.sections.map(sec => (
          <View key={sec.id}>
            <Text style={s.label}>{sec.title}</Text>
            <View style={s.card}>
              {sec.fields.map(f => (
                <View key={f.key} style={s.row}>
                  <View style={{ flex: 1 }}>
                    <Text style={s.fieldLabel}>{f.label}</Text>
                    <Text style={[s.value, f.kind === 'secret' && !f.set && { color: '#f59e0b' }]} numberOfLines={2}>{shown(f)}</Text>
                  </View>
                  <View style={{ alignItems: 'flex-end' }}>
                    <Text style={s.source}>{SOURCE[f.source]}</Text>
                    {f.source === 'app' ? (
                      <TouchableOpacity onPress={() => setResetting(f)}><Text style={s.reset}>Remove</Text></TouchableOpacity>
                    ) : null}
                  </View>
                </View>
              ))}
              {sec.id === 'backup' && bk ? (
                <View style={{ marginTop: 10 }}>
                  <Text style={[s.hint, { color: bk.last_ok === false ? '#f87171' : bk.last_ok ? '#34d399' : '#94a3b8' }]}>
                    {bk.running ? 'Backing up now…' : bk.last_run ? `Last backup ${new Date(bk.last_run).toLocaleString()}: ${bk.last_detail}` : 'No backup has run yet. Backups run every night at 2:40.'}
                  </Text>
                  <Text style={s.hint}>{bk.files.length} backup{bk.files.length === 1 ? '' : 's'} on this computer in {bk.folder}{bk.offsite ? `, copies in ${bk.offsite}` : ' (no off-site copy yet)'}. {bk.encrypted ? 'Encrypted.' : 'Not encrypted: set a backup password so the server file and keys are included.'}</Text>
                  <Text style={s.hint}>To restore: double-click scripts\windows\restore-latest-backup.bat on the server.</Text>
                </View>
              ) : null}
              {sec.id === 'plans' ? (
                <Text style={[s.hint, { marginTop: 10 }]}>Clients pay you on your own Stripe account (the secret key above). In Stripe → Developers → Webhooks, the platform webhook needs these events: checkout.session.completed, customer.subscription.created, customer.subscription.updated, customer.subscription.deleted, invoice.created, invoice.paid, invoice.payment_failed. To let clients update their card, switch on Stripe → Settings → Billing → Customer portal. Clients you added yourself stay free.</Text>
              ) : null}
              {sec.id === 'bills' ? (
                <Text style={[s.hint, { marginTop: 10 }]}>Make a mailbox just for bills (e.g. bills@yourcompany.com). The server reads new e-mails every 5 minutes and files each bill under the building it was sent to. Every building's own address is on the Building bills screen → Bills addresses.</Text>
              ) : null}
              {sec.id === 'payments' ? (
                <View style={{ marginTop: 10 }}>
                  <Text style={s.fieldLabel}>Stripe webhooks: in Stripe → Developers → Webhooks, add these addresses</Text>
                  {/^http:\/\/localhost/.test(d.public_url) ? (
                    <Text style={[s.hint, { color: '#f59e0b' }]}>Set the web address below first (e.g. https://app.estatecorehq.com) so these show the real addresses.</Text>
                  ) : null}
                  <Text selectable style={s.url}>Platform: {d.webhooks.platform}</Text>
                  <Text selectable style={s.url}>Connect: {d.webhooks.connect}</Text>
                  <Text style={s.hint}>Each one shows a signing secret (whsec_…) — paste it into the matching field above.</Text>
                </View>
              ) : null}
              <View style={s.btnRow}>
                <TouchableOpacity style={s.btn} onPress={() => setEditing(sec)}><Text style={s.btnText}>Edit</Text></TouchableOpacity>
                {sec.id === 'payments' ? (
                  <TouchableOpacity style={s.btn2} onPress={testStripe}><Text style={s.btn2Text}>Test Stripe key</Text></TouchableOpacity>
                ) : null}
                {sec.id === 'bills' ? (
                  <TouchableOpacity style={s.btn2} onPress={testBills}><Text style={s.btn2Text}>Test mailbox</Text></TouchableOpacity>
                ) : null}
                {sec.id === 'backup' ? (
                  <TouchableOpacity style={s.btn2} onPress={async () => {
                    try { const r = await platformService.runBackup(); say('Backup', r.message); setTimeout(load, 20000); }
                    catch (e) { say('Backup', e.message); }
                  }}><Text style={s.btn2Text}>Back up now</Text></TouchableOpacity>
                ) : null}
              </View>
            </View>
          </View>
        ))}

        <Text style={s.label}>Stays in the server file</Text>
        <View style={s.card}>
          <Text style={s.hint}>{d.server_only.join(', ')}: the server needs these before it can open the database or unlock the saved secrets, so they can't be changed from the app.</Text>
        </View>
      </ScrollView>

      <FormModal visible={!!editing} title={editing ? editing.title : ''} submitLabel="Save"
        initialValues={editing ? Object.fromEntries(editing.fields.filter(f => f.kind !== 'secret').map(f => [f.key,
          f.source === 'app' ? String(f.value ?? '')
            : (f.key === 'BASE_URL' && typeof window !== 'undefined' && window.location && /^https:/.test(window.location.origin) ? window.location.origin : '')])) : {}}
        fields={editing ? fieldsFor(editing) : []}
        onClose={() => setEditing(null)}
        onSubmit={async (v) => {
          const values = {};
          for (const f of editing.fields) {
            const raw = v[f.key];
            if (f.kind === 'secret') { if (raw && String(raw).trim()) values[f.key] = String(raw).trim(); }
            else values[f.key] = raw == null ? '' : String(raw);
          }
          const r = await platformService.save({ values, password: v.__password });
          setD(r);
          say('Saved', r.changed && r.changed.length ? `Updated: ${r.changed.length} setting${r.changed.length === 1 ? '' : 's'}.` : 'Nothing changed.');
        }} />

      <FormModal visible={!!resetting} title={resetting ? `Remove "${resetting.label}"?` : ''} submitLabel="Remove"
        fields={[{ key: '__password', label: 'Your login password (to confirm)', secure: true, required: true }]}
        onClose={() => setResetting(null)}
        onSubmit={async (v) => {
          const r = await platformService.save({ clear: [resetting.key], password: v.__password });
          setD(r);
        }} />
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  back: { color: '#4f8ef7', fontSize: 15 }, title: { fontSize: 18, fontWeight: '700', color: '#e2e8f0' },
  intro: { color: '#94a3b8', fontSize: 13, lineHeight: 19, marginBottom: 6 },
  label: { fontSize: 12, fontWeight: '600', color: '#475569', letterSpacing: 1, marginBottom: 8, marginTop: 18, textTransform: 'uppercase' },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 14, borderWidth: 1, borderColor: '#1e2130' },
  row: { flexDirection: 'row', alignItems: 'center', paddingVertical: 9, borderBottomWidth: 1, borderBottomColor: '#1a1d27' },
  fieldLabel: { color: '#94a3b8', fontSize: 12 },
  value: { color: '#e2e8f0', fontSize: 14, fontWeight: '600', marginTop: 2 },
  source: { color: '#64748b', fontSize: 11 },
  reset: { color: '#f87171', fontSize: 12, marginTop: 4 },
  url: { color: '#93c5fd', fontSize: 12, marginTop: 6 },
  hint: { color: '#64748b', fontSize: 12, marginTop: 6, lineHeight: 17 },
  btnRow: { flexDirection: 'row', gap: 10, marginTop: 12, flexWrap: 'wrap' },
  btn: { backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 16, paddingVertical: 9 },
  btnText: { color: '#fff', fontWeight: '700', fontSize: 13 },
  btn2: { backgroundColor: '#1e3a5f', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 9 },
  btn2Text: { color: '#93c5fd', fontWeight: '700', fontSize: 13 },
});
