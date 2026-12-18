// Building bills: electric, gas, water, trash... that the buildings owe. Bills arrive by e-mail (each building has
// its own address) or are added here as a photo/PDF. Text recognition fills in the details; a person checks and
// confirms them. Unusual bills are flagged, and reminders go out before bills are due.
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity, ActivityIndicator, Alert, Linking, Modal, TextInput,
  RefreshControl, Platform,
} from 'react-native';
import { billService, propertyService } from '../api/services';
import { BASE_URL, authService } from '../api/AuthService';
import { fileUrl } from '../utils/fileUrl';
import { pickFile, appendFile } from '../utils/pickFile';
import { askYesNo } from '../utils/confirm';
import { openDownload } from '../utils/download';
import { Chips, ListPicker } from '../components/Pickers';
import FormModal from '../components/FormModal';

const money = (n) => (n == null ? '—' : `$${Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
const day = (iso) => {
  if (!iso) return '—';
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
};
const STATE = {
  review:   { label: 'To check', color: '#a78bfa' },
  overdue:  { label: 'Overdue',  color: '#f87171' },
  due_soon: { label: 'Due soon', color: '#f59e0b' },
  unpaid:   { label: 'Unpaid',   color: '#60a5fa' },
  paid:     { label: 'Paid',     color: '#34d399' },
};
const TABS = [
  { key: 'review', label: 'To check' }, { key: 'open', label: 'Unpaid' },
  { key: 'paid', label: 'Paid' }, { key: 'all', label: 'All' },
];
const say = (t, m) => (Platform.OS === 'web' ? window.alert(`${t}\n\n${m || ''}`) : Alert.alert(t, m));

export default function BillsScreen({ navigation, route }) {
  const propertyId = route?.params?.propertyId || null;
  const propertyName = route?.params?.propertyName || null;
  const [d, setD] = useState(null);
  const [tab, setTab] = useState('open');
  const [tabSet, setTabSet] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [open, setOpen] = useState(null);           // bill being checked / viewed
  const [props, setProps] = useState([]);
  const [busy, setBusy] = useState(false);
  const [addresses, setAddresses] = useState(null);
  const [pickFor, setPickFor] = useState(false);    // platform admin: choose the building before uploading
  const [exporting, setExporting] = useState(false);
  const [role, setRole] = useState(null);

  const load = useCallback(async () => {
    try {
      const r = await billService.list({ ...(propertyId ? { property_id: propertyId } : {}), status: 'all' });
      setD(r);
      if (!tabSet) { setTab(r.summary.review ? 'review' : 'open'); setTabSet(true); }
    } catch (e) { say('Could not load bills', e.message); }
  }, [propertyId, tabSet]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    propertyService.getAll().then(p => setProps(Array.isArray(p) ? p : p.properties || [])).catch(() => {});
    authService.getUser().then(u => setRole(u && u.role)).catch(() => {});
  }, []);

  const rows = useMemo(() => {
    if (!d) return [];
    if (tab === 'all') return d.bills;
    if (tab === 'open') return d.bills.filter(b => ['overdue', 'due_soon', 'unpaid'].includes(b.state));
    return d.bills.filter(b => b.state === tab);
  }, [d, tab]);

  const openBill = async (id) => {
    try { setOpen(await billService.get(id)); } catch (e) { say('Could not open the bill', e.message); }
  };

  const upload = async (pid) => {
    const target = pid || propertyId;
    if (!target && role === 'platform_admin') { setPickFor(true); return; }
    let f;
    try { f = await pickFile(); } catch (e) { return; }
    if (!f) return;
    setBusy(true);
    try {
      const form = new FormData();
      appendFile(form, 'file', f);
      if (target) form.append('property_id', String(target));
      const b = await billService.upload(form);
      await load();
      setOpen(b);
      if (b.duplicate) say('Already added', 'This exact file was added before, so here it is again.');
    } catch (e) { say('Could not add the bill', e.message); }
    finally { setBusy(false); }
  };

  const showAddresses = async () => {
    try { setAddresses(await billService.addresses()); } catch (e) { say('Could not load addresses', e.message); }
  };

  const doExport = async (v) => {
    try {
      const { url } = await billService.exportLink({ ...(v.from ? { from: v.from } : {}), ...(v.to ? { to: v.to } : {}),
        ...(propertyId ? { property_id: propertyId } : {}) });
      await openDownload(`${BASE_URL}${url}`);
    } catch (e) { say('Could not prepare the export', e.message); }
  };

  const checkNow = async () => {
    setBusy(true);
    try { const r = await billService.checkInbox(); say('Bills mailbox', r.detail || 'Checked.'); await load(); }
    catch (e) { say('Bills mailbox', e.message); }
    finally { setBusy(false); }
  };

  if (!d) return <View style={s.container}><ActivityIndicator color="#4f8ef7" style={{ marginTop: 120 }} size="large" /></View>;
  const sm = d.summary;

  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title} numberOfLines={1}>{propertyName ? `Bills · ${propertyName}` : 'Building bills'}</Text>
        <TouchableOpacity onPress={() => upload()} disabled={busy}>
          {busy ? <ActivityIndicator color="#4f8ef7" /> : <Text style={s.add}>+ Add</Text>}
        </TouchableOpacity>
      </View>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 60 }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={async () => { setRefreshing(true); await load(); setRefreshing(false); }} tintColor="#4f8ef7" />}>

        <View style={s.tiles}>
          <Tile label="To check" value={sm.review} color="#a78bfa" onPress={() => setTab('review')} />
          <Tile label="Overdue" value={sm.overdue} color="#f87171" onPress={() => setTab('open')} />
          <Tile label="Due in 7 days" value={sm.due_soon} color="#f59e0b" onPress={() => setTab('open')} />
        </View>
        <View style={s.tiles}>
          <Tile label="Unpaid total" value={money(sm.unpaid_total)} color="#60a5fa" onPress={() => setTab('open')} />
          <Tile label="Paid this month" value={money(sm.paid_this_month)} color="#34d399" onPress={() => setTab('paid')} />
        </View>
        {sm.alerts ? (
          <Text style={s.alertLine}>⚠️ {sm.alerts} bill{sm.alerts === 1 ? ' is' : 's are'} unusually high: look for the ⚠️ below.</Text>
        ) : null}

        <View style={s.card}>
          <Text style={s.cardTitle}>Getting bills in</Text>
          {d.inbox.ready ? (
            <Text style={s.muted}>Each building has its own e-mail address for bills. Give it to the utility company (paperless billing) or forward bills to it. Bills sent there show up here to check.</Text>
          ) : (
            <Text style={[s.muted, { color: '#f59e0b' }]}>Bills by e-mail aren't switched on yet{role === 'platform_admin' ? ': set up the bills mailbox in Server settings → Building bills inbox.' : '. Until then, add bills here with + Add (photo or PDF).'}</Text>
          )}
          {role === 'platform_admin' && d.inbox.last_check ? (
            <Text style={[s.muted, { marginTop: 6, color: d.inbox.last_ok === false ? '#f87171' : '#64748b' }]}>
              Last checked {new Date(d.inbox.last_check).toLocaleString()}: {d.inbox.last_detail}
            </Text>
          ) : null}
          <View style={s.btnRow}>
            {d.inbox.ready ? <Btn label="Bills addresses" onPress={showAddresses} /> : null}
            {role === 'platform_admin' && d.inbox.ready ? <Btn label="Check mailbox now" onPress={checkNow} /> : null}
            {role === 'platform_admin' && !d.inbox.ready ? <Btn label="Server settings" onPress={() => navigation.navigate('ServerSettings')} /> : null}
            <Btn label="Export for accountant" onPress={() => setExporting(true)} />
          </View>
        </View>

        <View style={{ marginTop: 16 }}><Chips options={TABS} value={tab} onChange={setTab} /></View>

        {rows.length === 0 ? (
          <Text style={[s.muted, { marginTop: 20, textAlign: 'center' }]}>
            {tab === 'review' ? 'Nothing waiting to be checked.' : tab === 'open' ? 'No unpaid bills.' : 'No bills here yet.'}
          </Text>
        ) : rows.map(b => (
          <TouchableOpacity key={b.id} style={s.bill} onPress={() => openBill(b.id)} activeOpacity={0.8}>
            <View style={{ flex: 1 }}>
              <Text style={s.billVendor} numberOfLines={1}>
                {b.alert_level === 'spike' ? '⚠️ ' : ''}{b.vendor || 'Unknown company'}{b.category ? ` · ${b.category}` : ''}
              </Text>
              <Text style={s.billSub} numberOfLines={1}>
                {b.property_name || 'No building yet'}{b.account_number ? ` · #${b.account_number}` : ''}
              </Text>
              <Text style={s.billSub}>
                {b.state === 'paid' ? `Paid ${day(b.paid_on)}` : `Due ${day(b.due_date)}`}
                {b.days_left != null && b.days_left >= 0 && b.state !== 'review' ? ` · ${b.days_left === 0 ? 'today' : `in ${b.days_left} day${b.days_left === 1 ? '' : 's'}`}` : ''}
              </Text>
            </View>
            <View style={{ alignItems: 'flex-end' }}>
              <Text style={s.billAmount}>{money(b.amount)}</Text>
              <Text style={[s.badge, { color: STATE[b.state]?.color || '#94a3b8', borderColor: STATE[b.state]?.color || '#2e3450' }]}>
                {STATE[b.state]?.label || b.state}
              </Text>
            </View>
          </TouchableOpacity>
        ))}
      </ScrollView>

      <BillSheet bill={open} props={props} onClose={() => setOpen(null)}
        onChanged={async (b) => { setOpen(b); await load(); }}
        onRemoved={async () => { setOpen(null); await load(); }} />

      <AddressSheet data={addresses} onClose={() => setAddresses(null)}
        onNew={async (kind, id) => {
          const ok = await askYesNo('New address?', 'The old address stops working. Anyone sending bills to it (the utility company) needs the new one.', 'Make a new one', 'Cancel');
          if (!ok) return;
          try { await billService.newAddress(kind, id); setAddresses(await billService.addresses()); }
          catch (e) { say('Could not change it', e.message); }
        }} />

      <FormModal visible={exporting} title="Export bills (CSV)" submitLabel="Download"
        fields={[{ key: 'from', label: 'Due from (YYYY-MM-DD, optional)', placeholder: '2026-01-01' },
                 { key: 'to', label: 'Due until (YYYY-MM-DD, optional)', placeholder: '2026-12-31' }]}
        onClose={() => setExporting(false)} onSubmit={doExport} />

      <Modal visible={pickFor} transparent animationType="fade" onRequestClose={() => setPickFor(false)}>
        <View style={s.overlay}><View style={s.sheet}>
          <Text style={s.sheetTitle}>Which building is this bill for?</Text>
          <ListPicker items={props.map(p => ({ id: p.id, label: p.name, sub: p.address }))} value={null}
            onChange={(id) => { setPickFor(false); upload(id); }} empty="No buildings yet." />
          <Btn label="Cancel" onPress={() => setPickFor(false)} />
        </View></View>
      </Modal>
    </View>
  );
}

function Tile({ label, value, color, onPress }) {
  return (
    <TouchableOpacity style={s.tile} onPress={onPress} activeOpacity={0.8}>
      <Text style={[s.tileValue, { color }]}>{value}</Text>
      <Text style={s.tileLabel}>{label}</Text>
    </TouchableOpacity>
  );
}

function Btn({ label, onPress, kind }) {
  return (
    <TouchableOpacity style={[s.btn, kind === 'primary' && s.btnPrimary, kind === 'danger' && s.btnDanger]} onPress={onPress}>
      <Text style={[s.btnText, kind === 'primary' && { color: '#fff' }, kind === 'danger' && { color: '#f87171' }]}>{label}</Text>
    </TouchableOpacity>
  );
}

const FIELDS = [
  ['vendor', 'Company'], ['account_number', 'Account number'], ['amount', 'Amount due ($)'],
  ['due_date', 'Due date (YYYY-MM-DD)'], ['bill_date', 'Bill date'], ['period_start', 'Service from'],
  ['period_end', 'Service to'], ['usage', 'Usage'], ['usage_unit', 'Usage unit (kWh, therms, gal…)'],
];

function BillSheet({ bill, props, onClose, onChanged, onRemoved }) {
  const [v, setV] = useState({});
  const [err, setErr] = useState('');
  const [saving, setSaving] = useState(false);
  const [paying, setPaying] = useState(false);
  const [showText, setShowText] = useState(false);
  useEffect(() => {
    if (!bill) return;
    const o = {};
    for (const [k] of FIELDS) o[k] = bill[k] == null ? '' : (k === 'amount' ? Number(bill[k]).toFixed(2) : String(bill[k]));
    o.category = bill.category || ''; o.property_id = bill.property_id || null;
    setV(o); setErr(''); setShowText(false);
  }, [bill]);
  if (!bill) return null;
  const review = bill.status === 'review';
  const found = new Set(bill.found || []);

  const save = async (confirm) => {
    setSaving(true); setErr('');
    try {
      const body = { ...v, ...(confirm ? { confirm: true } : {}) };
      if (!body.category) delete body.category;
      const b = await billService.update(bill.id, body);
      await onChanged(b);
      if (b.alert_level === 'spike') say('Unusual bill', b.alert);
      else if (confirm) say('Confirmed', 'The bill is now on the unpaid list.');
    } catch (e) { setErr(e.message); }
    finally { setSaving(false); }
  };

  return (
    <Modal visible transparent animationType="slide" onRequestClose={onClose}>
      <View style={s.overlay}>
        <View style={[s.sheet, { maxHeight: '92%' }]}>
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
            <Text style={s.sheetTitle}>{review ? 'Check this bill' : bill.vendor || 'Bill'}</Text>
            <TouchableOpacity onPress={onClose}><Text style={s.close}>✕</Text></TouchableOpacity>
          </View>
          <ScrollView keyboardShouldPersistTaps="handled" nestedScrollEnabled>
            {bill.file_url ? (
              <TouchableOpacity onPress={() => Linking.openURL(fileUrl(bill.file_url))}>
                <Text style={s.link}>📄 Open the bill{bill.file_name ? ` (${bill.file_name})` : ''}</Text>
              </TouchableOpacity>
            ) : bill.source === 'email' ? <Text style={s.muted}>Read from the e-mail itself{bill.email_subject ? `: “${bill.email_subject}”` : ''}</Text> : null}
            {bill.read_note ? <Text style={s.note}>{bill.read_note}</Text> : null}
            {bill.alert ? <Text style={[s.note, { color: bill.alert_level === 'spike' ? '#f87171' : '#94a3b8' }]}>{bill.alert_level === 'spike' ? '⚠️ ' : 'ℹ️ '}{bill.alert}</Text> : null}
            {review ? <Text style={s.muted}>Fields marked ✓ were read from the bill. Check them against the bill, fix anything wrong, then confirm.</Text> : null}

            <Text style={s.fLabel}>Building</Text>
            <ListPicker items={props.map(p => ({ id: p.id, label: p.name, sub: p.address }))} value={v.property_id}
              onChange={(id) => setV(x => ({ ...x, property_id: id }))} empty="No buildings yet." />
            <Text style={s.fLabel}>Type</Text>
            <Chips options={['electric', 'gas', 'water', 'sewer', 'trash', 'internet', 'oil', 'other'].map(c => ({ key: c, label: c }))}
              value={v.category} onChange={(c) => setV(x => ({ ...x, category: c }))} />
            {FIELDS.map(([k, label]) => (
              <View key={k}>
                <Text style={s.fLabel}>{label}{found.has(k) ? '  ✓' : ''}</Text>
                <TextInput style={s.input} value={v[k] || ''} onChangeText={t => setV(x => ({ ...x, [k]: t }))}
                  placeholderTextColor="#475569" keyboardType={k === 'amount' || k === 'usage' ? 'decimal-pad' : 'default'}
                  placeholder={k.endsWith('date') || k.startsWith('period') ? 'YYYY-MM-DD' : ''} autoCapitalize="none" />
              </View>
            ))}
            {err ? <Text style={s.err}>{err}</Text> : null}

            <View style={s.btnRow}>
              {review ? <Btn kind="primary" label={saving ? 'Saving…' : 'Confirm bill'} onPress={() => !saving && save(true)} /> : null}
              {!review && bill.status !== 'void' ? <Btn kind="primary" label={saving ? 'Saving…' : 'Save changes'} onPress={() => !saving && save(false)} /> : null}
              {bill.status === 'unpaid' ? <Btn label="Mark paid" onPress={() => setPaying(true)} /> : null}
              {bill.status === 'paid' ? <Btn label="Mark unpaid" onPress={async () => {
                try { await onChanged(await billService.unpaid(bill.id)); } catch (e) { setErr(e.message); }
              }} /> : null}
              {bill.status !== 'paid' ? <Btn kind="danger" label="Not a bill / duplicate" onPress={async () => {
                const ok = await askYesNo('Remove this bill?', 'It disappears from the lists and totals.', 'Remove', 'Keep');
                if (!ok) return;
                try { await billService.remove(bill.id); await onRemoved(); } catch (e) { setErr(e.message); }
              }} /> : null}
            </View>
            {bill.status === 'paid' ? <Text style={s.muted}>Paid {day(bill.paid_on)} by {bill.paid_method}{bill.paid_note ? ` — ${bill.paid_note}` : ''}</Text> : null}

            {bill.history && bill.history.length ? (
              <View style={{ marginTop: 14 }}>
                <Text style={s.fLabel}>Earlier bills on this account</Text>
                {bill.history.map(h => (
                  <View key={h.id} style={s.histRow}>
                    <Text style={s.histText}>{day(h.period_end || h.due_date)}</Text>
                    <Text style={s.histText}>{h.usage != null ? `${Number(h.usage).toLocaleString()} ${h.usage_unit || ''}` : ''}</Text>
                    <Text style={[s.histText, { fontWeight: '700' }]}>{money(h.amount)}</Text>
                  </View>
                ))}
              </View>
            ) : null}
            {bill.text ? (
              <View style={{ marginTop: 14 }}>
                <TouchableOpacity onPress={() => setShowText(t => !t)}><Text style={s.link}>{showText ? '▾' : '▸'} What the reader saw</Text></TouchableOpacity>
                {showText ? <Text selectable style={s.raw}>{bill.text}</Text> : null}
              </View>
            ) : null}
          </ScrollView>
        </View>
      </View>
      <FormModal visible={paying} title="Mark paid" submitLabel="Mark paid"
        initialValues={{ paid_on: new Date().toISOString().slice(0, 10), method: 'ach' }}
        fields={[
          { key: 'paid_on', label: 'Paid on (YYYY-MM-DD)', required: true },
          { key: 'method', label: 'How', type: 'custom', render: (val, set) => (
            <Chips options={[['ach', 'Bank'], ['check', 'Check'], ['card', 'Card'], ['autopay', 'Autopay'], ['cash', 'Cash'], ['other', 'Other']].map(([key, label]) => ({ key, label }))}
              value={val} onChange={set} />) },
          { key: 'note', label: 'Note (check number, confirmation…)' },
        ]}
        onClose={() => setPaying(false)}
        onSubmit={async (x) => { const b = await billService.paid(bill.id, x); await onChanged(b); }} />
    </Modal>
  );
}

function AddressSheet({ data, onClose, onNew }) {
  if (!data) return null;
  return (
    <Modal visible transparent animationType="slide" onRequestClose={onClose}>
      <View style={s.overlay}>
        <View style={[s.sheet, { maxHeight: '85%' }]}>
          <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
            <Text style={s.sheetTitle}>Bills addresses</Text>
            <TouchableOpacity onPress={onClose}><Text style={s.close}>✕</Text></TouchableOpacity>
          </View>
          <ScrollView>
            <Text style={s.muted}>Give the utility company the building's address for paperless bills, or forward bills to it. A bill sent to the company-wide address is matched to the building by its account number (pick the building the first time).</Text>
            {data.clients.map(c => (
              <View key={`c${c.org_id}`} style={s.addrRow}>
                <Text style={s.addrName}>{c.name} — all buildings</Text>
                <Text selectable style={s.addr}>{c.address || 'not available yet'}</Text>
                <TouchableOpacity onPress={() => onNew('client', c.org_id)}><Text style={s.small}>New address</Text></TouchableOpacity>
              </View>
            ))}
            {data.buildings.map(b => (
              <View key={`b${b.property_id}`} style={s.addrRow}>
                <Text style={s.addrName}>{b.name}</Text>
                <Text selectable style={s.addr}>{b.address || 'not available yet'}</Text>
                <TouchableOpacity onPress={() => onNew('building', b.property_id)}><Text style={s.small}>New address</Text></TouchableOpacity>
              </View>
            ))}
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  back: { color: '#4f8ef7', fontSize: 15 }, add: { color: '#4f8ef7', fontSize: 15, fontWeight: '700' },
  title: { fontSize: 18, fontWeight: '700', color: '#e2e8f0', flex: 1, textAlign: 'center', marginHorizontal: 8 },
  tiles: { flexDirection: 'row', gap: 10, marginBottom: 10 },
  tile: { flex: 1, backgroundColor: '#13161f', borderRadius: 12, padding: 12, borderWidth: 1, borderColor: '#1e2130' },
  tileValue: { fontSize: 20, fontWeight: '800' }, tileLabel: { color: '#64748b', fontSize: 12, marginTop: 2 },
  alertLine: { color: '#f87171', fontSize: 13, marginBottom: 8 },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 14, borderWidth: 1, borderColor: '#1e2130', marginTop: 6 },
  cardTitle: { color: '#e2e8f0', fontWeight: '700', fontSize: 15, marginBottom: 6 },
  muted: { color: '#94a3b8', fontSize: 13, lineHeight: 19 },
  btnRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 12 },
  btn: { paddingHorizontal: 12, paddingVertical: 9, borderRadius: 8, backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450' },
  btnPrimary: { backgroundColor: '#4f8ef7', borderColor: '#4f8ef7' }, btnDanger: { borderColor: '#7f1d1d' },
  btnText: { color: '#cbd5e1', fontWeight: '600', fontSize: 13 },
  bill: { flexDirection: 'row', backgroundColor: '#13161f', borderRadius: 12, padding: 14, marginTop: 10, borderWidth: 1, borderColor: '#1e2130' },
  billVendor: { color: '#e2e8f0', fontWeight: '700', fontSize: 15, textTransform: 'none' },
  billSub: { color: '#64748b', fontSize: 12, marginTop: 2 },
  billAmount: { color: '#e2e8f0', fontWeight: '800', fontSize: 16 },
  badge: { fontSize: 11, fontWeight: '700', borderWidth: 1, borderRadius: 6, paddingHorizontal: 6, paddingVertical: 2, marginTop: 6, overflow: 'hidden' },
  overlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.6)', justifyContent: 'flex-end' },
  sheet: { backgroundColor: '#13161f', borderTopLeftRadius: 16, borderTopRightRadius: 16, padding: 18, paddingBottom: 30, width: '100%', maxWidth: 720, alignSelf: 'center' },
  sheetTitle: { color: '#e2e8f0', fontSize: 17, fontWeight: '700', marginBottom: 10 },
  close: { color: '#94a3b8', fontSize: 20, padding: 4 },
  link: { color: '#4f8ef7', fontWeight: '600', marginVertical: 6 },
  note: { color: '#f59e0b', fontSize: 13, marginVertical: 6, lineHeight: 19 },
  fLabel: { color: '#94a3b8', fontSize: 12, marginTop: 12, marginBottom: 5 },
  input: { backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450', borderRadius: 8, padding: 10, color: '#e2e8f0' },
  err: { color: '#f87171', marginTop: 10 },
  histRow: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 6, borderBottomWidth: 1, borderBottomColor: '#1a1d27' },
  histText: { color: '#cbd5e1', fontSize: 13, flex: 1 },
  raw: { color: '#94a3b8', fontSize: 11, fontFamily: Platform.OS === 'ios' ? 'Menlo' : 'monospace', marginTop: 6 },
  addrRow: { paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: '#1a1d27' },
  addrName: { color: '#e2e8f0', fontWeight: '600' }, addr: { color: '#4f8ef7', marginTop: 3 },
  small: { color: '#64748b', fontSize: 12, marginTop: 4 },
});
