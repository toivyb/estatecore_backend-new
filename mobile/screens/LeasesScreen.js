/**
 * LeasesScreen (Admin)
 * Shows all active leases with expiry alerts. Tap to view/edit.
 */
import React, { useState, useCallback } from 'react';
import { tc } from '../theme';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity,
  RefreshControl, Alert,
} from 'react-native';
import { leaseService, propertyService, tenantService, unitService, billingService } from '../api/services';
import FormModal from '../components/FormModal';
import ChoiceModal from '../components/ChoiceModal';
import { ListPicker } from '../components/Pickers';
import { confirmAction } from '../utils/confirm';
import { fileUrl } from '../utils/fileUrl';
import { pickAndUploadLease } from '../utils/uploadLease';
import { Linking } from 'react-native';

const daysUntil = (dateStr) => {
  if (!dateStr) return null;
  const diff = new Date(dateStr) - new Date();
  return Math.ceil(diff / 86400000);
};

const LeaseCard = ({ item, onPress }) => {
  const days   = daysUntil(item.end_date);
  const expiry = item.end_date
    ? new Date(item.end_date).toLocaleDateString()
    : 'Month-to-month';

  let badge = null;
  if (item.status === 'pending_signature') badge = { label: 'Awaiting signed lease', color: '#f59e0b' };
  else if (days !== null && days <= 30 && days >= 0) {
    badge = { label: `Expires in ${days}d`, color: '#f59e0b' };
  } else if (days !== null && days < 0) {
    badge = { label: 'Expired', color: '#f87171' };
  }

  return (
    <TouchableOpacity style={styles.card} onPress={() => onPress(item)}>
      <View style={styles.cardTop}>
        <Text style={styles.tenantName}>{item.tenant_name}</Text>
        {badge && (
          <View style={[styles.badge, { backgroundColor: badge.color + '22',
            borderColor: badge.color }]}>
            <Text style={[styles.badgeText, { color: badge.color }]}>{badge.label}</Text>
          </View>
        )}
      </View>
      <Text style={styles.sub}>{item.property} {item.unit ? `· Unit ${item.unit}` : ''}</Text>
      <View style={styles.row}>
        <Text style={styles.meta}>💰 ${item.monthly_rent?.toLocaleString()}/mo</Text>
        <Text style={styles.meta}>📅 Ends: {expiry}</Text>
      </View>
    </TouchableOpacity>
  );
};

export default function LeasesScreen({ navigation }) {
  const [leases,    setLeases]    = useState([]);
  const [expiring,  setExpiring]  = useState([]);
  const [awaiting,  setAwaiting]  = useState([]);
  const [refreshing, setRefreshing] = useState(false);
  const [tab,       setTab]       = useState('active');
  const [sheet,     setSheet]     = useState(null);   // lease whose action menu is open
  const [edit,      setEdit]      = useState(null);   // lease being edited
  const [creating,  setCreating]  = useState(false);
  const [choices,   setChoices]   = useState({ tenants: [], units: [] });

  const load = useCallback(async (pull = false) => {
    if (pull) setRefreshing(true);
    try {
      const [all, exp, pend] = await Promise.all([
        leaseService.getAll(),
        leaseService.getExpiring(30),
        leaseService.getByStatus('pending_signature'),
      ]);
      setLeases(all);
      setExpiring(exp);
      setAwaiting(pend);
    } catch (e) {
      console.error(e);
    } finally {
      setRefreshing(false);
    }
  }, []);

  React.useEffect(() => { load(); }, [load]);

  const openCreate = async () => {
    try {
      const [t, props] = await Promise.all([tenantService.getAll(), propertyService.getAll()]);
      const plist = Array.isArray(props) ? props : props.properties || [];
      const unitLists = await Promise.all(plist.map(p => unitService.list(p.id).catch(() => [])));
      const units = [];
      plist.forEach((p, i) => (Array.isArray(unitLists[i]) ? unitLists[i] : unitLists[i].units || [])
        .filter(u => !u.occupied).forEach(u => units.push({ ...u, property_name: p.name })));
      setChoices({ tenants: Array.isArray(t) ? t : t.tenants || [], units });
      setCreating(true);
    } catch (e) { Alert.alert('Error', e.message); }
  };

  const uploadFor = async (l) => {
    try {
      const r = await pickAndUploadLease(l.id);
      if (r) { Alert.alert('Signed lease saved', `${l.tenant_name} is moved in.`); load(); }
    } catch (e) { Alert.alert('Could not upload', e.message); }
  };

  const billNow = () => confirmAction('Create invoices', 'Create this month\'s rent invoices for every active lease? Leases already billed are skipped.', async () => {
    try {
      const r = await billingService.generate();
      Alert.alert('Invoices', `${r.created} created, ${r.skipped_existing} already existed.`);
    } catch (e) { Alert.alert('Could not create invoices', e.message); }
  }, 'Create');

  const data = tab === 'expiring' ? expiring : tab === 'awaiting' ? awaiting : leases;

  return (
    <View style={styles.container}>
      {/* Alert banner */}
      {expiring.length > 0 && (
        <TouchableOpacity
          style={styles.alertBanner}
          onPress={() => setTab('expiring')}
        >
          <Text style={styles.alertText}>
            ⚠️ {expiring.length} lease{expiring.length > 1 ? 's' : ''} expiring within 30 days
          </Text>
        </TouchableOpacity>
      )}

      {/* Tabs */}
      <View style={styles.tabs}>
        {['active', 'awaiting', 'expiring'].map(t => (
          <TouchableOpacity
            key={t}
            style={[styles.tab, tab === t && styles.tabActive]}
            onPress={() => setTab(t)}
          >
            <Text style={[styles.tabText, tab === t && styles.tabTextActive]}>
              {t === 'active'
                ? `Active (${leases.length})`
                : t === 'awaiting' ? `✍️ Awaiting signature (${awaiting.length})`
                : `⚠️ Expiring (${expiring.length})`}
            </Text>
          </TouchableOpacity>
        ))}
      </View>

      <FlatList
        data={data}
        keyExtractor={i => String(i.id)}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={() => load(true)}
            tintColor="#4f8ef7" />
        }
        ListEmptyComponent={
          <Text style={styles.empty}>No leases found</Text>
        }
        contentContainerStyle={styles.list}
        renderItem={({ item }) => (
          <LeaseCard
            item={item}
            onPress={(l) => setSheet(l)}
          />
        )}
      />

      <TouchableOpacity style={[styles.fab, { bottom: 80, backgroundColor: tc('#1e3a5f') }]} onPress={billNow}>
        <Text style={styles.fabText}>Generate invoices</Text>
      </TouchableOpacity>

      <ChoiceModal
        visible={!!sheet}
        title={sheet ? `${sheet.tenant_name}` : ''}
        subtitle={sheet ? `${sheet.property || ''}${sheet.unit ? ' · Unit ' + sheet.unit : ''}` : ''}
        items={sheet && sheet.status === 'pending_signature'
          ? [{ key: 'sign', label: 'Upload signed lease', sub: 'The tenant moves in once it is on file' }, { key: 'end', label: 'Cancel this lease', danger: true }]
          : [...(sheet && sheet.signed ? [{ key: 'view', label: 'View signed lease' }] : [{ key: 'sign', label: 'Upload signed lease' }]),
             { key: 'edit', label: 'Edit rent / end date' }, { key: 'end', label: 'End lease (move out)', danger: true }]}
        onClose={() => setSheet(null)}
        onPick={(it) => {
          const l = sheet; setSheet(null);
          if (it.key === 'edit') setEdit(l);
          else if (it.key === 'sign') uploadFor(l);
          else if (it.key === 'view') leaseService.documentUrl(l.id).then(d => Linking.openURL(fileUrl(d.url))).catch(e => Alert.alert('Could not open', e.message));
          else confirmAction('End lease', `End ${l.tenant_name}'s lease? The unit becomes vacant.`, async () => {
            try { await leaseService.deactivate(l.id); load(); } catch (e) { Alert.alert('Could not end lease', e.message); }
          }, 'End lease');
        }}
      />

      <FormModal
        visible={!!edit}
        title="Edit lease"
        initialValues={edit ? { monthly_rent: String(edit.monthly_rent ?? ''), end_date: edit.end_date || '' } : {}}
        fields={[
          { key: 'monthly_rent', label: 'Rent per month ($)', keyboard: 'numeric', required: true },
          { key: 'end_date', label: 'End date (blank = month-to-month)', placeholder: 'YYYY-MM-DD' },
        ]}
        onClose={() => setEdit(null)}
        onSubmit={async (v) => {
          await leaseService.update(edit.id, { monthly_rent: parseFloat(v.monthly_rent), end_date: (v.end_date || '').trim() || null });
          load();
        }}
      />

      <FormModal
        visible={creating}
        title="New lease (reserves the unit)"
        submitLabel="Create"
        initialValues={{ start_date: new Date().toISOString().slice(0, 10) }}
        fields={[
          { key: 'unit_id', label: 'Vacant unit', required: true, type: 'custom',
            render: (v, set) => <ListPicker value={v} onChange={set} empty="No vacant units. Add units on the property page."
              items={choices.units.map(u => ({ id: u.id, label: `${u.property_name} · Unit ${u.unit_number}`, sub: `$${Number(u.monthly_rent).toLocaleString()}/mo` }))} /> },
          { key: 'tenant_id', label: 'Tenant', required: true, type: 'custom',
            render: (v, set) => <ListPicker value={v} onChange={set} empty="No tenants yet."
              items={choices.tenants.map(t => ({ id: t.id, label: t.name, sub: t.unit_number ? `Now in ${t.property_name} · Unit ${t.unit_number} (will move)` : 'Not placed yet' }))} /> },
          { key: 'start_date', label: 'Start date', placeholder: 'YYYY-MM-DD', required: true },
          { key: 'end_date', label: 'End date (blank = month-to-month)', placeholder: 'YYYY-MM-DD' },
          { key: 'monthly_rent', label: 'Rent override (blank = the unit\'s rent)', keyboard: 'numeric' },
        ]}
        onClose={() => setCreating(false)}
        onSubmit={async (v) => {
          const u = choices.units.find(x => x.id === v.unit_id);
          const body = { tenant_id: v.tenant_id, property_id: u.property_id, unit_number: u.unit_number, start_date: v.start_date.trim() };
          if ((v.end_date || '').trim()) body.end_date = v.end_date.trim();
          if ((v.monthly_rent || '').trim()) body.monthly_rent = parseFloat(v.monthly_rent);
          const made = await leaseService.create(body);
          load();
          confirmAction('Signed lease needed', 'The tenant moves in once the signed lease is uploaded. Upload it now?', () => uploadFor(made), 'Upload lease');
        }}
      />

      <TouchableOpacity
        style={styles.fab}
        onPress={openCreate}
      >
        <Text style={styles.fabText}>+ New Lease</Text>
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  container:     { flex: 1, backgroundColor: tc('#0f1117') },
  alertBanner:   { backgroundColor: '#f59e0b22', borderBottomWidth: 1,
                   borderBottomColor: '#f59e0b', paddingVertical: 10, paddingHorizontal: 16 },
  alertText:     { color: '#f59e0b', fontSize: 13, fontWeight: '600' },
  tabs:          { flexDirection: 'row', backgroundColor: '#13161f',
                   borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  tab:           { flex: 1, paddingVertical: 12, alignItems: 'center' },
  tabActive:     { borderBottomWidth: 2, borderBottomColor: '#4f8ef7' },
  tabText:       { color: '#475569', fontSize: 13 },
  tabTextActive: { color: '#4f8ef7', fontWeight: '600' },
  list:          { padding: 16 },
  card:          { backgroundColor: '#13161f', borderRadius: 12, padding: 16,
                   marginBottom: 10, borderWidth: 1, borderColor: '#1e2130' },
  cardTop:       { flexDirection: 'row', justifyContent: 'space-between',
                   alignItems: 'center', marginBottom: 4 },
  tenantName:    { color: '#e2e8f0', fontSize: 16, fontWeight: '600' },
  sub:           { color: '#94a3b8', fontSize: 13, marginBottom: 10 },
  row:           { flexDirection: 'row', justifyContent: 'space-between' },
  meta:          { color: '#64748b', fontSize: 13 },
  badge:         { borderRadius: 6, borderWidth: 1, paddingHorizontal: 8, paddingVertical: 3 },
  badgeText:     { fontSize: 11, fontWeight: '600' },
  empty:         { color: '#475569', textAlign: 'center', paddingTop: 60 },
  fab:           { position: 'absolute', bottom: 24, right: 20, backgroundColor: '#4f8ef7',
                   borderRadius: 24, paddingHorizontal: 20, paddingVertical: 14,
                   elevation: 6, shadowColor: '#4f8ef7', shadowOpacity: 0.5, shadowRadius: 8 },
  fabText:       { color: '#fff', fontWeight: '700', fontSize: 15 },
});
