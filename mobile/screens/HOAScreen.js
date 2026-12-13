// mobile/screens/HOAScreen.js
// HOA admin: unpaid dues, violations, architectural requests, notices.
import React, { useCallback, useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity,
  RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { hoaService, propertyService, tenantService } from '../api/services';
import FormModal from '../components/FormModal';
import { PropertyPicker, ListPicker, Chips } from '../components/Pickers';
import { confirmAction } from '../utils/confirm';

const TABS = ['Dues', 'Plans', 'Members', 'Violations', 'Requests', 'Notices'];
const ADDABLE = { Plans: 'Dues plan', Members: 'Member', Violations: 'Violation', Notices: 'Notice' };
const money = (n) => `$${Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export default function HOAScreen() {
  const [tab, setTab] = useState('Dues');
  const [rows, setRows] = useState([]);
  const [delinq, setDelinq] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [form, setForm] = useState(null);   // 'add' | { charge: plan }
  const [props, setProps] = useState([]);
  const [tenants, setTenants] = useState([]);
  const [members, setMembers] = useState([]);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      let data = [];
      if (tab === 'Dues') {
        const [a, d] = await Promise.all([hoaService.assessments('unpaid'), hoaService.delinquency()]);
        data = a; setDelinq(d);
      } else if (tab === 'Plans') data = await hoaService.duesPlans();
      else if (tab === 'Members') data = await hoaService.members();
      else if (tab === 'Violations') data = await hoaService.violations();
      else if (tab === 'Requests') data = await hoaService.requests('pending');
      else data = await hoaService.announcements();
      setRows(Array.isArray(data) ? data : []);
    } catch (err) {
      if (err.message !== 'SESSION_EXPIRED') Alert.alert('Could not load', err.message);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [tab]);

  useEffect(() => { load(); }, [load]);

  const openAdd = async () => {
    try {
      const p = await propertyService.getAll();
      setProps(Array.isArray(p) ? p : p.properties || []);
      if (tab === 'Members') { const t = await tenantService.getAll(); setTenants(Array.isArray(t) ? t : t.tenants || []); }
      if (tab === 'Violations') setMembers(await hoaService.members());
      setForm('add');
    } catch (err) { Alert.alert('Error', err.message); }
  };

  const propName = (id) => (props.find(p => p.id === id) || {}).name;
  const addFields = () => {
    const property = { key: 'property_id', label: 'Property', required: true, type: 'custom',
      render: (v, set) => <PropertyPicker properties={props} value={v} onChange={set} /> };
    if (tab === 'Plans') return [property,
      { key: 'name', label: 'Name', placeholder: 'e.g. Monthly HOA dues', required: true },
      { key: 'amount', label: 'Amount ($)', keyboard: 'numeric', required: true },
      { key: 'frequency', label: 'How often', type: 'custom', render: (v, set) => (
        <Chips value={v || 'monthly'} onChange={set} options={[{ key: 'monthly', label: 'Monthly' }, { key: 'quarterly', label: 'Quarterly' }, { key: 'annual', label: 'Annual' }, { key: 'one_time', label: 'One time' }]} />) }];
    if (tab === 'Members') return [property,
      { key: 'user_id', label: 'Tenant', required: true, type: 'custom',
        render: (v, set) => <ListPicker items={tenants.map(t => ({ id: t.id, label: t.name, sub: t.property_name ? `${t.property_name}${t.unit_number ? ' · Unit ' + t.unit_number : ''}` : 'No unit yet' }))} value={v} onChange={set} empty="No tenants yet." /> },
      { key: 'unit_number', label: 'Unit (optional)' }];
    if (tab === 'Violations') return [
      { key: 'member_id', label: 'Member', required: true, type: 'custom',
        render: (v, set) => <ListPicker items={members.filter(m => m.is_active).map(m => ({ id: m.id, label: m.name || m.email, sub: `${propName(m.property_id) || 'Property ' + m.property_id}${m.unit_number ? ' · Unit ' + m.unit_number : ''}` }))} value={v} onChange={set} empty="No HOA members yet. Add members first." /> },
      { key: 'category', label: 'What happened', placeholder: 'e.g. Noise, parking, trash', required: true },
      { key: 'description', label: 'Details' }];
    return [property,
      { key: 'kind', label: 'Type', type: 'custom', render: (v, set) => <Chips value={v || 'notice'} onChange={set} options={[{ key: 'notice', label: 'Notice' }, { key: 'meeting', label: 'Meeting' }]} /> },
      { key: 'title', label: 'Title', required: true },
      { key: 'body', label: 'Message' },
      { key: 'meeting_at', label: 'Meeting date and time (meetings only)', placeholder: '2026-12-20T18:00' },
      { key: 'location', label: 'Location (meetings only)' }];
  };
  const submitAdd = async (v) => {
    if (tab === 'Plans') return hoaService.createDues({ property_id: v.property_id, name: v.name, amount: parseFloat(v.amount), frequency: v.frequency || 'monthly' });
    if (tab === 'Members') return hoaService.addMember({ property_id: v.property_id, user_id: v.user_id, unit_number: v.unit_number });
    if (tab === 'Violations') return hoaService.createViolation({ member_id: v.member_id, category: v.category, description: v.description });
    const r = await hoaService.createAnnouncement({ property_id: v.property_id, kind: v.kind || 'notice', title: v.title, body: v.body, meeting_at: v.meeting_at, location: v.location });
    if (r && r.msg) Alert.alert('Announcement posted', r.msg);
    return r;
  };

  const act = async (fn) => {
    try { await fn(); load(true); } catch (err) { Alert.alert('Error', err.message); }
  };

  const renderItem = ({ item }) => {
    if (tab === 'Dues') {
      return (
        <View style={styles.card}>
          <View style={styles.row}><Text style={styles.title}>{item.description}</Text><Text style={styles.amount}>{money(item.balance)}</Text></View>
          <Text style={[styles.meta, item.overdue && { color: '#f87171' }]}>
            Due {item.due_date}{item.overdue ? '  ·  overdue' : ''}
          </Text>
        </View>
      );
    }
    if (tab === 'Plans') {
      return (
        <View style={styles.card}>
          <View style={styles.row}><Text style={styles.title}>{item.name}</Text><Text style={styles.amount}>{money(item.amount)}</Text></View>
          <Text style={styles.meta}>{item.frequency.replace('_', ' ')}{item.is_active ? '' : '  ·  inactive'}</Text>
          <View style={styles.actions}>
            <TouchableOpacity style={styles.btnPrimary} onPress={() => setForm({ charge: item })}><Text style={styles.btnPrimaryText}>Charge members</Text></TouchableOpacity>
          </View>
        </View>
      );
    }
    if (tab === 'Members') {
      return (
        <View style={styles.card}>
          <View style={styles.row}><Text style={styles.title}>{item.name || item.email}</Text><Text style={styles.status}>{item.is_active ? 'active' : 'inactive'}</Text></View>
          <Text style={styles.meta}>{item.email}{item.unit_number ? `  ·  Unit ${item.unit_number}` : ''}</Text>
          {item.is_active ? (
            <View style={styles.actions}>
              <TouchableOpacity style={styles.btnGhost} onPress={() => confirmAction('Remove member', `Remove ${item.name || item.email} from the HOA?`, () => act(() => hoaService.removeMember(item.id)), 'Remove')}><Text style={styles.btnGhostText}>Remove</Text></TouchableOpacity>
            </View>
          ) : null}
        </View>
      );
    }
    if (tab === 'Violations') {
      return (
        <View style={styles.card}>
          <View style={styles.row}><Text style={styles.title}>{item.category}</Text><Text style={styles.status}>{item.status}</Text></View>
          {item.description ? <Text style={styles.body}>{item.description}</Text> : null}
          {['open', 'warning'].includes(item.status) ? (
            <View style={styles.actions}>
              <TouchableOpacity style={styles.btnGhost} onPress={() => act(() => hoaService.updateViolation(item.id, { status: 'resolved' }))}><Text style={styles.btnGhostText}>Resolve</Text></TouchableOpacity>
              <TouchableOpacity style={styles.btnGhost} onPress={() => act(() => hoaService.updateViolation(item.id, { status: 'dismissed' }))}><Text style={styles.btnGhostText}>Dismiss</Text></TouchableOpacity>
            </View>
          ) : null}
        </View>
      );
    }
    if (tab === 'Requests') {
      return (
        <View style={styles.card}>
          <Text style={styles.title}>{item.title}</Text>
          {item.description ? <Text style={styles.body}>{item.description}</Text> : null}
          <View style={styles.actions}>
            <TouchableOpacity style={styles.btnPrimary} onPress={() => act(() => hoaService.decideRequest(item.id, 'approved'))}><Text style={styles.btnPrimaryText}>Approve</Text></TouchableOpacity>
            <TouchableOpacity style={styles.btnGhost} onPress={() => act(() => hoaService.decideRequest(item.id, 'denied'))}><Text style={styles.btnGhostText}>Deny</Text></TouchableOpacity>
          </View>
        </View>
      );
    }
    return (
      <View style={styles.card}>
        <Text style={styles.title}>{item.kind === 'meeting' ? '📅 ' : '📢 '}{item.title}</Text>
        {item.meeting_at ? <Text style={styles.meta}>{new Date(item.meeting_at).toLocaleString()}{item.location ? `  ·  ${item.location}` : ''}</Text> : null}
        {item.body ? <Text style={styles.body}>{item.body}</Text> : null}
        <View style={styles.actions}>
          <TouchableOpacity style={styles.btnGhost} onPress={() => confirmAction('Delete notice', `Delete "${item.title}"?`, () => act(() => hoaService.deleteAnnouncement(item.id)))}><Text style={styles.btnGhostText}>Delete</Text></TouchableOpacity>
        </View>
      </View>
    );
  };

  return (
    <View style={styles.container}>
      <View style={[styles.header, { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }]}>
        <Text style={styles.headerTitle}>HOA</Text>
        {ADDABLE[tab] ? <TouchableOpacity style={styles.btnPrimary} onPress={openAdd}><Text style={styles.btnPrimaryText}>+ {ADDABLE[tab]}</Text></TouchableOpacity> : null}
      </View>
      <View style={styles.tabs}>
        {TABS.map((t) => (
          <TouchableOpacity key={t} style={[styles.tab, tab === t && styles.tabActive]} onPress={() => setTab(t)}>
            <Text style={[styles.tabText, tab === t && styles.tabTextActive]}>{t}</Text>
          </TouchableOpacity>
        ))}
      </View>
      {tab === 'Dues' && delinq ? (
        <View style={styles.banner}><Text style={styles.bannerVal}>{money(delinq.total)}</Text><Text style={styles.bannerLabel}>delinquent across {delinq.members.length} member(s)</Text></View>
      ) : null}
      {loading ? (
        <ActivityIndicator color="#4f8ef7" style={{ marginTop: 60 }} size="large" />
      ) : (
        <FlatList
          data={rows}
          keyExtractor={(r) => String(r.id)}
          renderItem={renderItem}
          contentContainerStyle={styles.list}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); load(true); }} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={styles.empty}>Nothing here</Text>}
        />
      )}
      <FormModal
        visible={form === 'add'}
        title={`Add ${(ADDABLE[tab] || '').toLowerCase()}`}
        submitLabel="Add"
        fields={addFields}
        onClose={() => setForm(null)}
        onSubmit={async (v) => { await submitAdd(v); load(true); }}
      />
      <FormModal
        visible={!!(form && form.charge)}
        title={form && form.charge ? `Charge: ${form.charge.name}` : ''}
        submitLabel="Charge everyone"
        fields={[{ key: 'due_date', label: 'Due date', placeholder: 'YYYY-MM-DD', required: true }]}
        onClose={() => setForm(null)}
        onSubmit={async (v) => {
          const r = await hoaService.chargeDues(form.charge.id, v.due_date.trim());
          Alert.alert('Dues posted', `${r.created} charged, ${r.skipped_existing} already charged for ${r.period}.`);
          load(true);
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  headerTitle: { fontSize: 20, fontWeight: '700', color: '#e2e8f0' },
  tabs: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, padding: 14, backgroundColor: '#13161f' },
  tab: { paddingHorizontal: 12, paddingVertical: 6, borderRadius: 8, backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450' },
  tabActive: { backgroundColor: '#1e3a5f', borderColor: '#4f8ef7' },
  tabText: { fontSize: 12, color: '#64748b', fontWeight: '500' },
  tabTextActive: { color: '#4f8ef7' },
  banner: { margin: 16, marginBottom: 0, padding: 16, borderRadius: 12, backgroundColor: '#13161f', borderLeftWidth: 3, borderLeftColor: '#f87171' },
  bannerVal: { fontSize: 24, fontWeight: '700', color: '#e2e8f0' },
  bannerLabel: { fontSize: 12, color: '#64748b', marginTop: 2 },
  list: { padding: 16, paddingBottom: 40 },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 16, marginBottom: 10, borderWidth: 1, borderColor: '#1e2130' },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  title: { fontSize: 15, fontWeight: '600', color: '#e2e8f0', flex: 1, marginRight: 8 },
  amount: { fontSize: 15, fontWeight: '700', color: '#f59e0b' },
  status: { fontSize: 12, color: '#64748b', textTransform: 'capitalize' },
  meta: { fontSize: 12, color: '#64748b', marginTop: 4 },
  body: { fontSize: 13, color: '#94a3b8', marginTop: 6, lineHeight: 18 },
  actions: { flexDirection: 'row', gap: 10, marginTop: 12 },
  btnPrimary: { backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 },
  btnPrimaryText: { color: '#fff', fontWeight: '600', fontSize: 13 },
  btnGhost: { borderRadius: 8, borderWidth: 1, borderColor: '#2e3450', paddingHorizontal: 14, paddingVertical: 8 },
  btnGhostText: { color: '#94a3b8', fontSize: 13 },
  empty: { textAlign: 'center', color: '#475569', marginTop: 60, fontSize: 15 },
});
