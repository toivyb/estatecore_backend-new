// Bring a client's buildings and tenants over from the system they use today: a rent-roll file (works with any
// system), or a live connection to Rent Manager or AppFolio. Everything is previewed first; nothing is written
// until "Import" is pressed.
import React, { useCallback, useEffect, useState } from 'react';
import { View, Text, StyleSheet, ScrollView, TouchableOpacity, ActivityIndicator, Alert, TextInput, Platform } from 'react-native';
import { importService } from '../api/services';
import { pickFile, appendFile } from '../utils/pickFile';
import { askYesNo } from '../utils/confirm';
import { Chips } from '../components/Pickers';

const say = (t, m) => (Platform.OS === 'web' ? window.alert(`${t}\n\n${m || ''}`) : Alert.alert(t, m));
const NAMES = { rentmanager: 'Rent Manager', appfolio_reports: 'AppFolio', appfolio: 'AppFolio Stack (partners)', rest: 'Other (REST API)' };
const LABELS = { company: 'Company code (the name before .api.rentmanager.com)', username: 'API user name', password: 'API password',
  location_id: 'Location ID (usually 1)', database: 'AppFolio database (the name before .appfolio.com)', client_id: 'Client ID', client_secret: 'Client secret' };
const ENT = { properties: 'buildings', tenants: 'tenants', leases: 'leases', invoices: 'charges', payments: 'payments', maintenance: 'requests' };

function Summary({ r }) {
  if (!r) return null;
  const e = r.entities || {};
  const lines = Object.keys(e).filter(k => e[k].created || e[k].updated || e[k].skipped)
    .map(k => `${ENT[k] || k}: ${e[k].created} new, ${e[k].updated} updated${e[k].skipped ? `, ${e[k].skipped} skipped` : ''}`);
  return (
    <View style={{ marginTop: 10 }}>
      {lines.length ? lines.map(l => <Text key={l} style={s.line}>• {l}</Text>) : <Text style={s.muted}>Nothing to bring over.</Text>}
      {(r.errors || []).slice(0, 8).map((x, i) => <Text key={i} style={s.warn}>⚠️ {x}</Text>)}
    </View>
  );
}

export default function ImportScreen({ navigation, route }) {
  const cid = route && route.params ? route.params.clientId : undefined;      // set when the operator works for a client
  const clientName = route && route.params ? route.params.name : undefined;
  const [mode, setMode] = useState('primary');
  const [prov, setProv] = useState(null);
  const [conns, setConns] = useState(null);
  const [file, setFile] = useState(null);          // chosen rent-roll file
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [pick, setPick] = useState('rentmanager');
  const [cfg, setCfg] = useState({});
  const [tested, setTested] = useState({});        // connection id -> test result

  const load = useCallback(async () => {
    try {
      const [p, c] = await Promise.all([importService.providers(cid), importService.connections(cid)]);
      setProv(p); setConns(c.connections || []); setMode(c.mode || 'primary');
    } catch (e) { say('Could not load', e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const send = async (f, dry) => {
    const form = new FormData();
    appendFile(form, 'file', f);
    if (dry) form.append('dry_run', 'true');
    return importService.rentRoll(form, cid);
  };
  const chooseFile = async () => {
    const f = await pickFile({ csv: true }).catch(() => null);
    if (!f) return;
    setBusy(true); setPreview(null);
    try { setFile(f); setPreview(await send(f, true)); }
    catch (e) { setFile(null); say('That file could not be read', e.message); }
    finally { setBusy(false); }
  };
  const importFile = async () => {
    setBusy(true);
    try { const r = await send(file, false); setPreview(null); setFile(null); say('Imported', 'The buildings and tenants are in. Check them on the dashboard.'); setPreview({ ...r, done: true }); }
    catch (e) { say('Import failed', e.message); }
    finally { setBusy(false); }
  };

  const connect = async () => {
    const need = (prov[pick] && prov[pick].required) || [];
    const missing = need.filter(k => !String(cfg[k] || '').trim());
    if (missing.length) { say('Missing', `Fill in: ${missing.map(k => LABELS[k] || k).join(', ')}`); return; }
    setBusy(true);
    try {
      const config = {};
      for (const k of need) config[k] = k === 'location_id' ? Number(cfg[k]) || cfg[k] : String(cfg[k]).trim();
      const c = await importService.connect({ provider: pick, label: NAMES[pick], config }, cid);
      setCfg({}); await load();
      await runTest(c.id);
    } catch (e) { say('Could not connect', e.message); }
    finally { setBusy(false); }
  };
  const runTest = async (id) => {
    setBusy(true);
    try { const r = await importService.test(id, cid); setTested(t => ({ ...t, [id]: r })); }
    catch (e) { setTested(t => ({ ...t, [id]: { ok: false, error: e.message } })); }
    finally { setBusy(false); }
  };
  const runSync = async (id) => {
    const ok = await askYesNo('Import now?', 'Buildings and tenants from the other system are added here, and kept up to date automatically.', 'Import', 'Cancel');
    if (!ok) return;
    setBusy(true);
    try { const r = await importService.sync(id, cid); setTested(t => ({ ...t, [id]: { ...t[id], synced: r } })); await load(); }
    catch (e) { say('Import failed', e.message); }
    finally { setBusy(false); }
  };

  if (!prov || !conns) return <View style={s.container}><ActivityIndicator color="#4f8ef7" style={{ marginTop: 120 }} size="large" /></View>;

  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title}>{clientName ? `Bring data over · ${clientName}` : 'Bring data over'}</Text>
        {busy ? <ActivityIndicator color="#4f8ef7" /> : <View style={{ width: 50 }} />}
      </View>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 60 }} keyboardShouldPersistTaps="handled">
        <Text style={s.label}>Who runs the business</Text>
        <View style={s.card}>
          <Chips options={[{ key: 'primary', label: 'EstateCore runs it' }, { key: 'shadow', label: 'Shadow: their system stays in charge' }]}
            value={mode} onChange={async (m) => {
              if (m === mode) return;
              try { await importService.setMode(m, cid); setMode(m); } catch (e) { say('Could not change it', e.message); }
            }} />
          <Text style={[s.muted, { marginTop: 8 }]}>{mode === 'shadow'
            ? 'Shadow: their current system stays the system of record. What comes over is a copy that is kept in line with it; EstateCore will not bill, charge, add late fees or record payments for this client.'
            : 'EstateCore bills and collects. Imports add what is new and keep any changes made here.'}</Text>
        </View>

        <Text style={s.label}>From a rent roll file (any system)</Text>
        <View style={s.card}>
          <Text style={s.muted}>Export the rent roll from your current system as a CSV file (in Excel: Save As → CSV) with columns like Property, Unit, Tenant, Email, Rent, Lease start, Lease end. You'll see what it would add before anything changes.</Text>
          <View style={s.btnRow}><Btn label={file ? 'Choose another file' : 'Choose file'} onPress={chooseFile} /></View>
          {preview ? (
            <View>
              <Text style={[s.muted, { marginTop: 10 }]}>{preview.done ? 'Imported:' : `${file ? file.name : 'The file'} would bring over:`}</Text>
              <Summary r={preview} />
              {preview.mapping && preview.mapping.matched ? (
                <Text style={[s.muted, { marginTop: 6 }]}>Read {preview.mapping.rows} row{preview.mapping.rows === 1 ? '' : 's'}, using columns: {Object.values(preview.mapping.matched).join(', ')}</Text>
              ) : null}
              {!preview.done ? <View style={s.btnRow}><Btn primary label="Import" onPress={importFile} /></View> : null}
            </View>
          ) : null}
        </View>

        <Text style={s.label}>Live connection</Text>
        {conns.map(c => {
          const t = tested[c.id];
          return (
            <View key={c.id} style={s.card}>
              <Text style={s.name}>{NAMES[c.provider] || c.provider}</Text>
              <Text style={s.muted}>{c.last_sync_at ? `Last import ${new Date(c.last_sync_at).toLocaleString()} · ${c.last_status === 'ok' ? 'worked' : 'failed'}` : 'Not imported yet'}{c.last_error ? `\n${c.last_error}` : ''}</Text>
              {t ? (
                t.ok ? (
                  <View>
                    <Text style={[s.muted, { color: '#34d399', marginTop: 8 }]}>Connected. Found {Object.entries(t.counts || {}).map(([k, n]) => `${n} ${ENT[k] || k}`).join(', ')}.</Text>
                    {Object.entries(t.check || {}).filter(([, v]) => v.always_empty && v.always_empty.length).map(([k, v]) => (
                      <Text key={k} style={s.warn}>⚠️ {ENT[k] || k}: {v.always_empty.join(', ')} came back empty. Fields that were there: {(v.fields_found || []).slice(0, 15).join(', ')}. Send this to support so the connection can be adjusted.</Text>
                    ))}
                    {t.synced ? <><Text style={s.muted}>Imported:</Text><Summary r={t.synced} /></> : <><Text style={s.muted}>Importing would bring over:</Text><Summary r={t.would_do} /></>}
                  </View>
                ) : <Text style={s.warn}>⚠️ {t.error}</Text>
              ) : null}
              <View style={s.btnRow}>
                <Btn label="Test" onPress={() => runTest(c.id)} />
                <Btn primary label="Import now" onPress={() => runSync(c.id)} />
                <Btn label="Remove" onPress={async () => {
                  if (!(await askYesNo('Remove this connection?', 'Imported buildings and tenants stay.', 'Remove', 'Keep'))) return;
                  try { await importService.remove(c.id, cid); await load(); } catch (e) { say('Could not remove', e.message); }
                }} />
              </View>
            </View>
          );
        })}
        <View style={s.card}>
          <Text style={s.name}>Connect a system</Text>
          <Chips options={['rentmanager', 'appfolio_reports'].filter(k => prov[k]).map(k => ({ key: k, label: NAMES[k] }))} value={pick} onChange={(k) => { setPick(k); setCfg({}); }} />
          <Text style={[s.muted, { marginTop: 8 }]}>{prov[pick] && prov[pick].help}</Text>
          {((prov[pick] && prov[pick].required) || []).map(k => (
            <View key={k}>
              <Text style={s.fLabel}>{LABELS[k] || k}</Text>
              <TextInput style={s.input} value={cfg[k] || ''} onChangeText={(t) => setCfg(x => ({ ...x, [k]: t }))}
                secureTextEntry={/password|secret/.test(k)} autoCapitalize="none" keyboardType={k === 'location_id' ? 'numeric' : 'default'} />
            </View>
          ))}
          <View style={s.btnRow}><Btn primary label="Connect and test" onPress={connect} /></View>
          <Text style={[s.muted, { marginTop: 8 }]}>These connections follow each company's published instructions but haven't been tried on a real account yet. "Test" shows exactly what came back before anything is imported. The file import always works.</Text>
        </View>
      </ScrollView>
    </View>
  );
}

function Btn({ label, onPress, primary }) {
  return (
    <TouchableOpacity style={[s.btn, primary && s.btnPrimary]} onPress={onPress}>
      <Text style={[s.btnText, primary && { color: '#fff' }]}>{label}</Text>
    </TouchableOpacity>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  back: { color: '#4f8ef7', fontSize: 15 }, title: { fontSize: 18, fontWeight: '700', color: '#e2e8f0' },
  label: { fontSize: 12, fontWeight: '600', color: '#475569', letterSpacing: 1, marginBottom: 8, marginTop: 16, textTransform: 'uppercase' },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 14, borderWidth: 1, borderColor: '#1e2130', marginBottom: 10 },
  name: { color: '#e2e8f0', fontWeight: '700', fontSize: 15, marginBottom: 6 },
  muted: { color: '#94a3b8', fontSize: 13, lineHeight: 19 },
  line: { color: '#cbd5e1', fontSize: 13, lineHeight: 20 },
  warn: { color: '#f59e0b', fontSize: 13, lineHeight: 19, marginTop: 6 },
  fLabel: { color: '#94a3b8', fontSize: 12, marginTop: 10, marginBottom: 5 },
  input: { backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450', borderRadius: 8, padding: 10, color: '#e2e8f0' },
  btnRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 12 },
  btn: { paddingHorizontal: 12, paddingVertical: 9, borderRadius: 8, backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450' },
  btnPrimary: { backgroundColor: '#4f8ef7', borderColor: '#4f8ef7' },
  btnText: { color: '#cbd5e1', fontWeight: '600', fontSize: 13 },
});
