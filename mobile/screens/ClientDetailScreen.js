// One client: their buildings, and under each building the tenants who live there. Add and edit from here.
import React, { useCallback, useEffect, useState } from 'react';
import { View, Text, StyleSheet, ScrollView, TouchableOpacity, ActivityIndicator, Alert, RefreshControl, Linking } from 'react-native';
import { clientService, propertyService, tenantService, unitService } from '../api/services';
import FormModal from '../components/FormModal';
import { Chips } from '../components/Pickers';
import BuildingList from '../components/BuildingList';
import { tenantFields, tenantBody } from '../components/tenantForm';
import { confirmAction } from '../utils/confirm';
import { pickAndUploadLease } from '../utils/uploadLease';

const money = (n) => `$${Number(n || 0).toLocaleString()}`;

export default function ClientDetailScreen({ navigation, route }) {
  const { id } = route.params;
  const [c, setC] = useState(null);
  const [loading, setLoading] = useState(true);
  const [addProp, setAddProp] = useState(false);
  const [addTenant, setAddTenant] = useState(null);      // building the new tenant goes into ({} = any)
  const [edit, setEdit] = useState(false);
  const [vacant, setVacant] = useState([]);
  const [feeEdit, setFeeEdit] = useState(false);
  const [planEdit, setPlanEdit] = useState(false);
  const [del, setDel] = useState(null);          // what deleting would remove (shown before asking for the password)
  const [busy, setBusy] = useState(false);
  const stripeAction = async (fn, after) => {
    setBusy(true);
    try { const r = await fn(); if (after) await after(r); await load(true); }
    catch (e) { Alert.alert('Stripe', e.message); }
    finally { setBusy(false); }
  };

  const load = useCallback(async (silent) => {
    if (!silent) setLoading(true);
    try { setC(await clientService.get(id)); }
    catch (e) { Alert.alert('Could not load', e.message); }
    finally { setLoading(false); }
  }, [id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => navigation.addListener('focus', () => load(true)), [navigation, load]);

  const openAddTenant = async (building) => {
    try {
      const list = building && building.id ? [building] : (c.property_list || []);
      const lists = await Promise.all(list.map(async (p) => {
        const u = await unitService.list(p.id);
        return (Array.isArray(u) ? u : []).filter(x => !x.occupied && !x.reserved)
          .map(x => ({ id: x.id, label: `${p.name} · Unit ${x.unit_number}`, sub: `${money(x.monthly_rent)}/mo` }));
      }));
      setVacant(lists.flat());
      setAddTenant(building || {});
    } catch (e) { Alert.alert('Error', e.message); }
  };

  if (loading || !c) return <View style={s.container}><ActivityIndicator color="#4f8ef7" style={{ marginTop: 100 }} size="large" /></View>;

  const owed = (c.tenant_list || []).reduce((sum, t) => sum + Number(t.balance || 0), 0);

  return (
    <View style={s.container}>
      <View style={s.header}>
        <TouchableOpacity onPress={() => navigation.goBack()}><Text style={s.back}>‹ Back</Text></TouchableOpacity>
        <Text style={s.title} numberOfLines={1}>{c.name}</Text>
        <TouchableOpacity onPress={() => setEdit(true)}><Text style={s.back}>Edit</Text></TouchableOpacity>
      </View>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 60 }} refreshControl={<RefreshControl refreshing={false} onRefresh={() => load(true)} tintColor="#4f8ef7" />}>
        <View style={s.card}>
          <Text style={s.sub}>Owner login</Text>
          <Text style={s.name}>{c.owners.length ? c.owners.map(o => `${o.name} · ${o.email}`).join('\n') : 'None yet'}</Text>
          <Text style={[s.sub, { marginTop: 8 }]}>{c.property_list.length} building{c.property_list.length === 1 ? '' : 's'} · {c.tenant_list.length} tenant{c.tenant_list.length === 1 ? '' : 's'} · {money(owed)} owed</Text>
        </View>

        {(() => {
          const p = c.payments || {};
          const st = { ready: ['✅ Ready: rent goes straight to their Stripe account', '#34d399'],
                       incomplete: ['⏳ Stripe setup started but not finished', '#f59e0b'],
                       not_connected: ['⚠️ No Stripe account yet: tenants can only pay cash/bank', '#f59e0b'] }[p.stripe] || ['', '#94a3b8'];
          const fee = p.fee_source === 'free' ? `No fee until ${p.fee_free_until} (free period), then ${p.fee_after_free}%`
            : `${p.fee_percent}% of each online rent payment (${p.fee_source === 'client' ? 'this client' : 'your default'})`;
          return (
            <View style={s.card}>
              <Text style={s.sub}>Payments</Text>
              <Text style={[s.name, { color: st[1] }]}>{st[0]}</Text>
              <Text style={[s.sub, { marginTop: 6 }]}>Your cut: {fee}</Text>
              {p.fees_all_time && p.fees_all_time.payments ? (
                <Text style={[s.sub, { marginTop: 4 }]}>
                  Kept this month: ${Number(p.fees_this_month.net).toLocaleString(undefined, { minimumFractionDigits: 2 })}
                  {p.fees_this_month.returned ? ` (${'$'}${Number(p.fees_this_month.returned).toFixed(2)} given back on refunds/disputes)` : ''}
                  {' · '}all time: ${Number(p.fees_all_time.net).toLocaleString(undefined, { minimumFractionDigits: 2 })}
                </Text>
              ) : null}
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 10 }}>
                {p.stripe !== 'ready' ? (
                  <TouchableOpacity style={s.smallBtn} disabled={busy} onPress={() => stripeAction(() => clientService.stripeInvite(id), (r) => Alert.alert('Email sent', r.msg))}>
                    <Text style={s.smallBtnText}>Email setup steps to owner</Text>
                  </TouchableOpacity>
                ) : null}
                <TouchableOpacity style={s.smallBtn} disabled={busy} onPress={() => stripeAction(() => clientService.stripeLink(id), (r) => Linking.openURL(r.url))}>
                  <Text style={s.smallBtnText}>{p.stripe === 'ready' ? 'Update Stripe details' : 'Open Stripe setup now'}</Text>
                </TouchableOpacity>
                {p.stripe_account_id ? (
                  <TouchableOpacity style={s.smallBtn} disabled={busy} onPress={() => stripeAction(() => clientService.stripeRefresh(id))}>
                    <Text style={s.smallBtnText}>Refresh</Text>
                  </TouchableOpacity>
                ) : null}
                <TouchableOpacity style={s.smallBtn} onPress={() => setFeeEdit(true)}><Text style={s.smallBtnText}>Change fee</Text></TouchableOpacity>
              </View>
            </View>
          );
        })()}

        <View style={s.card}>
          <Text style={s.sub}>Their current system</Text>
          <Text style={{ color: '#e2e8f0', fontWeight: '700', fontSize: 14, marginTop: 4 }}>{c.operating_mode === 'shadow' ? 'Shadow: their system stays in charge' : 'EstateCore runs the business'}</Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 10 }}>
            <TouchableOpacity style={s.smallBtn} onPress={() => navigation.navigate('Import', { clientId: id, name: c.name })}>
              <Text style={s.smallBtnText}>Connect / bring data over</Text>
            </TouchableOpacity>
            <TouchableOpacity style={s.smallBtn} onPress={async () => {
              try { const p = await clientService.deletePreview(id); if (p.blocked) Alert.alert('Not yet', p.blocked); else setDel(p); } catch (e) { Alert.alert('Could not check', e.message); }
            }}>
              <Text style={[s.smallBtnText, { color: '#f87171' }]}>Delete this client</Text>
            </TouchableOpacity>
          </View>
        </View>

        {(() => {
          const pl = c.plan || { exempt: true };
          const words = { trialing: `Free trial until ${pl.trial_ends}`, active: 'Paying', past_due: `Payment overdue (paused on ${pl.pause_on || '—'})`,
                          suspended: 'Paused: staff logins blocked until paid', canceled: 'Plan ended' };
          return (
            <View style={s.card}>
              <Text style={s.sub}>EstateCore plan</Text>
              <Text style={[s.name, { color: pl.exempt ? '#94a3b8' : ['suspended', 'past_due', 'canceled'].includes(pl.status) ? '#f87171' : '#34d399' }]}>
                {pl.exempt ? 'Free (no plan)' : `${pl.plan_name} · $${pl.price}/${pl.cycle === 'yearly' ? 'year' : 'month'} · ${words[pl.status] || pl.status}`}
              </Text>
              {!pl.exempt ? <Text style={[s.sub, { marginTop: 6 }]}>{pl.card_on_file ? 'Card on file' : 'No card yet'}{pl.setup_fee_charged ? ' · setup fee done' : ` · setup fee $${pl.setup_fee} due after the trial`}</Text> : null}
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 10 }}>
                <TouchableOpacity style={s.smallBtn} onPress={() => setPlanEdit(true)}><Text style={s.smallBtnText}>{pl.exempt ? 'Put on a plan' : 'Change plan / trial'}</Text></TouchableOpacity>
                {!pl.exempt ? (
                  <TouchableOpacity style={s.smallBtn} disabled={busy} onPress={async () => {
                    try { await clientService.setPlan(id, { exempt: true }); await load(true); } catch (e) { Alert.alert('Could not change it', e.message); }
                  }}><Text style={s.smallBtnText}>Make free</Text></TouchableOpacity>
                ) : null}
                {pl.status === 'suspended' ? (
                  <TouchableOpacity style={s.smallBtn} disabled={busy} onPress={async () => {
                    try { await clientService.setPlan(id, { unpause: true }); await load(true); } catch (e) { Alert.alert('Could not change it', e.message); }
                  }}><Text style={s.smallBtnText}>Un-pause (new grace period)</Text></TouchableOpacity>
                ) : null}
              </View>
            </View>
          );
        })()}

        <View style={s.actions}>
          <TouchableOpacity style={s.action} onPress={() => navigation.navigate('Broadcast', { clientId: id, clientName: c.name, properties: c.property_list.map(p => ({ id: p.id, name: p.name })) })}>
            <Text style={s.actionText}>📢  Message tenants</Text>
          </TouchableOpacity>
          <TouchableOpacity style={s.action} onPress={() => openAddTenant(null)}>
            <Text style={s.actionText}>👤  Add tenant</Text>
          </TouchableOpacity>
        </View>

        <View style={s.sectionHead}>
          <Text style={s.section}>Buildings & tenants</Text>
          <TouchableOpacity onPress={() => setAddProp(true)}><Text style={s.add}>+ Add building</Text></TouchableOpacity>
        </View>
        <BuildingList
          buildings={c.property_list}
          unassigned={c.unassigned_tenants || []}
          onOpenBuilding={(p) => navigation.navigate('PropertyDetail', { property: p })}
          onOpenTenant={(t) => navigation.navigate('TenantDetail', { tenant: t })}
          onAddTenant={(p) => openAddTenant(p)}
        />
      </ScrollView>

      <FormModal visible={addProp} title={`Add building to ${c.name}`} submitLabel="Add building"
        fields={[
          { key: 'name', label: 'Name', required: true, placeholder: 'Maple Court' },
          { key: 'address', label: 'Address' },
          { key: 'units', label: 'Number of units', keyboard: 'numeric', placeholder: '1' },
          { key: 'monthly_rent', label: 'Default rent per unit ($)', keyboard: 'numeric', placeholder: '0' },
        ]}
        onClose={() => setAddProp(false)}
        onSubmit={async (v) => {
          await propertyService.create({ client_id: id, name: v.name, address: v.address || '', units: Number(v.units || 1), monthly_rent: Number(v.monthly_rent || 0) });
          await load(true);
        }} />

      <FormModal visible={!!addTenant} title={addTenant && addTenant.name ? `Add tenant to ${addTenant.name}` : `Add tenant to ${c.name}`} submitLabel="Add tenant"
        initialValues={{ move_in: 'yes' }}
        fields={tenantFields(vacant)}
        onClose={() => setAddTenant(null)}
        onSubmit={async (v) => {
          const t = await tenantService.create(tenantBody(v, { client_id: id }));
          await load(true);
          if (t && t.lease_id) {
            confirmAction('Signed lease needed', `${v.name} moves in once their signed lease is uploaded. Upload it now?`, async () => {
              try { await pickAndUploadLease(t.lease_id); await load(true); }
              catch (e) { Alert.alert('Could not upload', e.message); }
            }, 'Upload lease');
          }
        }} />

      <FormModal visible={!!del} title={`Delete ${c.name} for good?`} submitLabel="Delete forever"
        fields={[
          { key: 'note', type: 'custom', render: () => (
            <Text style={{ color: '#f87171', lineHeight: 20, marginBottom: 6 }}>
              This removes {del ? `${del.properties} building(s), ${del.tenants} tenant(s), ${del.payments} payment record(s)` : ''} and everything else
              that belongs to them, including their logins and connections. It cannot be undone. A backup is taken first.
            </Text>) },
          { key: 'confirm_name', label: `Type the name exactly: ${c.name}`, required: true },
          { key: 'password', label: 'Your own login password', secure: true, required: true },
        ]}
        onClose={() => setDel(null)}
        onSubmit={async (v) => {
          await clientService.remove(id, { password: v.password, confirm_name: v.confirm_name });
          setDel(null);
          Alert.alert('Deleted', `${c.name} was removed.`);
          navigation.goBack();
        }} />
      <FormModal visible={feeEdit} title={`Your cut from ${c.name}`} submitLabel="Save"
        initialValues={{ fee: c.payments && c.payments.fee_override != null ? String(c.payments.fee_override) : '', free_until: (c.payments && c.payments.fee_free_until) || '' }}
        fields={[
          { key: 'fee', label: '% of each online rent payment', keyboard: 'numeric', placeholder: 'leave empty = your default (Server settings)' },
          { key: 'free_until', label: 'No fee until (free period)', placeholder: 'YYYY-MM-DD, or empty' },
        ]}
        onClose={() => setFeeEdit(false)}
        onSubmit={async (v) => {
          await clientService.update(id, { platform_fee_percent: (v.fee || '').trim(), fee_free_until: (v.free_until || '').trim() });
          await load(true);
        }} />

      <FormModal visible={planEdit} title={`${c.name}: EstateCore plan`} submitLabel="Save"
        initialValues={{ plan: (c.plan && c.plan.plan) || 'essentials', cycle: (c.plan && c.plan.cycle) || 'monthly',
                         trial_ends: (c.plan && c.plan.trial_ends) || '', waive: 'no' }}
        fields={[
          { key: 'plan', label: 'Plan', type: 'custom', render: (val, set) => (
            <Chips options={[['essentials', 'Essentials'], ['access', 'Access'], ['complete', 'Complete']].map(([key, label]) => ({ key, label }))} value={val} onChange={set} />) },
          { key: 'cycle', label: 'Billing', type: 'custom', render: (val, set) => (
            <Chips options={[['monthly', 'Monthly'], ['yearly', 'Yearly']].map(([key, label]) => ({ key, label }))} value={val} onChange={set} />) },
          { key: 'trial_ends', label: 'Free trial until (YYYY-MM-DD)', placeholder: 'empty = the usual trial from today' },
          { key: 'waive', label: 'Skip the setup fee?', type: 'custom', render: (val, set) => (
            <Chips options={[['no', 'No'], ['yes', 'Yes, skip it']].map(([key, label]) => ({ key, label }))} value={val} onChange={set} />) },
        ]}
        onClose={() => setPlanEdit(false)}
        onSubmit={async (v) => {
          await clientService.setPlan(id, { plan: v.plan, cycle: v.cycle, ...(v.trial_ends ? { trial_ends: v.trial_ends.trim() } : {}),
            ...(v.waive === 'yes' ? { waive_setup_fee: true } : {}) });
          await load(true);
        }} />

      <FormModal visible={edit} title="Edit client" submitLabel="Save" initialValues={{ name: c.name }}
        fields={[
          { key: 'name', label: 'Client / company name', required: true },
          { key: 'owner_password', label: 'Reset owner password (12+ characters)', secure: true, placeholder: 'leave empty to keep' },
        ]}
        onClose={() => setEdit(false)}
        onSubmit={async (v) => {
          await clientService.update(id, { name: v.name, ...(v.owner_password ? { owner_password: v.owner_password } : {}) });
          await load(true);
        }} />
    </View>
  );
}

const s = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14, backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  back: { color: '#4f8ef7', fontSize: 15 }, title: { fontSize: 18, fontWeight: '700', color: '#e2e8f0', flex: 1, textAlign: 'center', marginHorizontal: 8 },
  card: { backgroundColor: '#13161f', borderRadius: 12, padding: 14, marginBottom: 10, borderWidth: 1, borderColor: '#1e2130' },
  name: { fontSize: 15, fontWeight: '600', color: '#e2e8f0' }, sub: { fontSize: 12, color: '#64748b', marginTop: 3 },
  actions: { flexDirection: 'row', gap: 10, marginBottom: 4 },
  smallBtn: { backgroundColor: '#1e3a5f', borderRadius: 8, paddingHorizontal: 10, paddingVertical: 7 },
  smallBtnText: { color: '#93c5fd', fontWeight: '600', fontSize: 12 },
  action: { flex: 1, backgroundColor: '#1e3a5f', borderRadius: 10, paddingVertical: 12, alignItems: 'center' },
  actionText: { color: '#93c5fd', fontWeight: '700', fontSize: 14 },
  sectionHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 18, marginBottom: 10 },
  section: { fontSize: 15, fontWeight: '700', color: '#94a3b8' }, add: { color: '#4f8ef7', fontSize: 14, fontWeight: '600' },
});
