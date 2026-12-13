// mobile/screens/PropertyDetailScreen.js
import React, { useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, ScrollView, ActivityIndicator, Alert, TouchableOpacity,
} from 'react-native';
import { propertyService, unitService, tenantService } from '../api/services';
import FormModal from '../components/FormModal';
import ChoiceModal from '../components/ChoiceModal';
import { confirmAction, askYesNo } from '../utils/confirm';
import { pickAndUploadLease } from '../utils/uploadLease';

export default function PropertyDetailScreen({ route, navigation }) {
  const { property: initial } = route.params;
  const [property, setProperty] = useState(initial);
  const [financials, setFinancials] = useState(null);
  const [units, setUnits] = useState([]);
  const [loading, setLoading] = useState(true);
  const [unitForm, setUnitForm] = useState(null);   // { mode: 'add' } | { mode: 'edit', unit }
  const [sheet, setSheet] = useState(null);         // unit whose action menu is open
  const [assignTo, setAssignTo] = useState(null);   // unit being filled
  const [tenantChoices, setTenantChoices] = useState([]);
  const [editing, setEditing] = useState(false);

  const reloadUnits = async () => {
    const [u, p] = await Promise.all([propertyService.getUnits(initial.id), propertyService.getById(initial.id)]);
    setUnits(Array.isArray(u) ? u : u.units || []);
    setProperty(p);
  };
  const uploadFor = async (u) => {
    try {
      const r = await pickAndUploadLease(u.pending_lease_id || u.lease_id);
      if (r) { Alert.alert('Signed lease saved', `${u.tenant_name} is now moved in.`); await reloadUnits(); }
    } catch (e) { Alert.alert('Could not upload', e.message); }
  };
  const openAssign = async (u) => {
    try { const t = await tenantService.getAll(); setTenantChoices(Array.isArray(t) ? t : t.tenants || []); setAssignTo(u); }
    catch (e) { Alert.alert('Error', e.message); }
  };

  useEffect(() => {
    navigation.setOptions({ title: initial.name });
    Promise.all([
      propertyService.getById(initial.id),
      propertyService.getFinancials(initial.id),
      propertyService.getUnits(initial.id),
    ])
      .then(([prop, fin, u]) => {
        setProperty(prop);
        setFinancials(fin);
        setUnits(Array.isArray(u) ? u : u.units || []);
      })
      .catch(err => Alert.alert('Error', err.message))
      .finally(() => setLoading(false));
  }, [initial.id]);

  const Row = ({ label, value }) => (
    <View style={styles.row}>
      <Text style={styles.rowLabel}>{label}</Text>
      <Text style={styles.rowValue}>{value ?? '—'}</Text>
    </View>
  );

  if (loading) return <ActivityIndicator color="#4f8ef7" style={{ flex: 1, backgroundColor: '#0f1117' }} size="large" />;

  return (
    <ScrollView style={styles.container} contentContainerStyle={{ paddingBottom: 40 }}>
      {/* Info */}
      <View style={styles.section}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
          <Text style={styles.sectionTitle}>Property Info</Text>
          <TouchableOpacity onPress={() => setEditing(true)}><Text style={{ color: '#4f8ef7', fontWeight: '600' }}>Edit</Text></TouchableOpacity>
        </View>
        <Row label="Name" value={property.name} />
        <Row label="Address" value={property.address} />
        <Row label="Units" value={property.occupied_units != null ? `${property.occupied_units} of ${property.units} occupied` : property.units} />
        <Row label="Status" value={property.status} />
        <Row label="Type" value={property.property_type} />
        <Row label="Rent/mo" value={property.rent_amount != null ? `$${Number(property.rent_amount).toLocaleString()}` : null} />
      </View>

      {/* Bills this building owes (electric, gas, water...) */}
      <TouchableOpacity style={styles.section} activeOpacity={0.8}
        onPress={() => navigation.navigate('Bills', { propertyId: property.id, propertyName: property.name })}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
          <Text style={styles.sectionTitle}>Building bills</Text>
          <Text style={{ color: '#4f8ef7', fontWeight: '600' }}>Open ›</Text>
        </View>
        <Text style={{ color: '#94a3b8', fontSize: 13 }}>Electric, gas, water and other bills for this building: add one, check new ones, mark paid.</Text>
      </TouchableOpacity>

      {/* Financials */}
      {financials && (
        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Financials</Text>
          <Row label="Collected" value={financials.collected != null ? `$${Number(financials.collected).toLocaleString()}` : null} />
          <Row label="Outstanding" value={financials.outstanding != null ? `$${Number(financials.outstanding).toLocaleString()}` : null} />
          <Row label="Expenses" value={financials.expenses != null ? `$${Number(financials.expenses).toLocaleString()}` : null} />
        </View>
      )}

      {/* Units */}
      <View style={styles.section}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
          <Text style={styles.sectionTitle}>Units ({units.length})</Text>
          <TouchableOpacity onPress={() => setUnitForm({ mode: 'add' })} style={{ backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 6 }}>
            <Text style={{ color: '#fff', fontWeight: '700', fontSize: 13 }}>+ Add unit</Text>
          </TouchableOpacity>
        </View>
        {units.length === 0 ? <Text style={styles.unitLabel}>No units yet. Add one to set its rent and move tenants in.</Text> : null}
        {units.map((u) => (
          <TouchableOpacity key={u.id} style={styles.unitRow} onPress={() => setSheet(u)}>
            <View style={{ flex: 1 }}>
              <Text style={[styles.unitLabel, { color: '#e2e8f0', fontWeight: '600' }]}>Unit {u.unit_number} · ${Number(u.monthly_rent).toLocaleString()}/mo</Text>
              <Text style={{ color: '#64748b', fontSize: 12, marginTop: 2 }}>
                {u.occupied ? u.tenant_name : 'No tenant'}{u.bedrooms != null ? ` · ${u.bedrooms} bd` : ''}
              </Text>
            </View>
            <Text style={[styles.unitStatus, { color: u.occupied ? '#34d399' : u.reserved ? '#f59e0b' : '#f87171' }]}>{u.occupied ? 'Occupied' : u.reserved ? 'Awaiting lease' : 'Vacant'}</Text>
          </TouchableOpacity>
        ))}
      </View>

      <FormModal
        visible={editing}
        title="Edit property"
        initialValues={{ name: property.name || '', address: property.address || '' }}
        fields={[{ key: 'name', label: 'Name', required: true }, { key: 'address', label: 'Address' }]}
        onClose={() => setEditing(false)}
        onSubmit={async (v) => {
          const p = await propertyService.update(property.id, { name: v.name, address: v.address || '' });
          setProperty(prev => ({ ...prev, ...p }));
          navigation.setOptions({ title: p.name || v.name });
        }}
      />

      <FormModal
        visible={!!unitForm}
        title={unitForm && unitForm.mode === 'edit' ? `Edit unit ${unitForm.unit.unit_number}` : 'Add unit'}
        submitLabel={unitForm && unitForm.mode === 'edit' ? 'Save' : 'Add'}
        initialValues={unitForm && unitForm.mode === 'edit'
          ? { unit_number: unitForm.unit.unit_number, monthly_rent: String(unitForm.unit.monthly_rent), bedrooms: unitForm.unit.bedrooms != null ? String(unitForm.unit.bedrooms) : '' }
          : {}}
        fields={unitForm && unitForm.mode === 'edit' ? [
          { key: 'unit_number', label: 'Unit number', required: true },
          { key: 'monthly_rent', label: 'Rent per month ($) — applies to future leases', keyboard: 'numeric', required: true },
          { key: 'bedrooms', label: 'Bedrooms', keyboard: 'numeric' },
        ] : [
          { key: 'unit_number', label: 'Unit number', placeholder: 'e.g. 4B (or leave blank and use "How many")' },
          { key: 'count', label: 'How many (adds numbered units in a row)', placeholder: 'optional', keyboard: 'numeric' },
          { key: 'monthly_rent', label: 'Rent per month ($)', keyboard: 'numeric', required: true },
          { key: 'bedrooms', label: 'Bedrooms', keyboard: 'numeric' },
        ]}
        onClose={() => setUnitForm(null)}
        onSubmit={async (v) => {
          if (unitForm.mode === 'edit') {
            await unitService.update(unitForm.unit.id, { unit_number: v.unit_number, monthly_rent: parseFloat(v.monthly_rent), bedrooms: v.bedrooms || null });
          } else {
            if (!(v.unit_number || '').trim() && !parseInt(v.count, 10)) throw new Error('Enter a unit number, or how many units to add');
            await unitService.add(property.id, { unit_number: v.unit_number, count: parseInt(v.count, 10) || 0, monthly_rent: parseFloat(v.monthly_rent), bedrooms: v.bedrooms || null });
          }
          await reloadUnits();
        }}
      />

      <ChoiceModal
        visible={!!sheet}
        title={sheet ? `Unit ${sheet.unit_number}` : ''}
        subtitle={sheet ? `$${Number(sheet.monthly_rent).toLocaleString()}/mo · ${sheet.occupied ? sheet.tenant_name : sheet.reserved ? `Reserved for ${sheet.tenant_name}, waiting for signed lease` : 'Vacant'}` : ''}
        items={sheet ? [
          ...(sheet.reserved ? [{ key: 'sign', label: 'Upload signed lease', sub: `Moves ${sheet.tenant_name} in` }] : []),
          sheet.occupied
            ? { key: 'out', label: 'Move tenant out', sub: `Ends ${sheet.tenant_name}'s lease today` }
            : sheet.reserved
              ? { key: 'out', label: 'Cancel reservation', sub: `Releases the unit` }
              : { key: 'assign', label: 'Assign a tenant', sub: 'Pick from your tenants (signed lease required)' },
          { key: 'edit', label: 'Edit rent / number' },
          { key: 'delete', label: 'Delete unit', danger: true },
        ] : []}
        onClose={() => setSheet(null)}
        onPick={(it) => {
          const u = sheet; setSheet(null);
          if (it.key === 'edit') setUnitForm({ mode: 'edit', unit: u });
          if (it.key === 'assign') openAssign(u);
          if (it.key === 'sign') uploadFor(u);
          if (it.key === 'out') confirmAction('Move out', `End ${u.tenant_name}'s lease for unit ${u.unit_number}?`, async () => {
            try { await unitService.unassign(u.id); await reloadUnits(); } catch (e) { Alert.alert('Could not move out', e.message); }
          }, 'Move out');
          if (it.key === 'delete') confirmAction('Delete unit', `Delete unit ${u.unit_number}?`, async () => {
            try { await unitService.remove(u.id); await reloadUnits(); } catch (e) { Alert.alert('Could not delete', e.message); }
          });
        }}
      />

      <ChoiceModal
        visible={!!assignTo}
        title={assignTo ? `Assign to unit ${assignTo.unit_number}` : ''}
        subtitle={assignTo ? `Rent will be $${Number(assignTo.monthly_rent).toLocaleString()}/mo` : ''}
        emptyText="No tenants yet. Add one on the Tenants screen first."
        items={tenantChoices.map(t => ({ key: String(t.id), label: t.name, sub: t.unit_number ? `Currently ${t.property_name} · unit ${t.unit_number} (will be moved)` : 'Not placed yet' }))}
        onClose={() => setAssignTo(null)}
        onPick={async (it) => {
          const u = assignTo; setAssignTo(null);
          try {
            const charge = await askYesNo('Move-in charges', `Bill a security deposit and the first month's rent ($${Number(u.monthly_rent).toLocaleString()} each), due at signing? Choose No for a tenant who already lives there or has paid.`, 'Yes, bill them', 'No');
            const r = await unitService.assign(u.id, { tenant_id: parseInt(it.key, 10), move_in_charges: charge });
            await reloadUnits();
            confirmAction('Unit reserved', 'The tenant moves in once their signed lease is uploaded. Upload it now?', () => uploadFor(r), 'Upload lease');
          }
          catch (e) { Alert.alert('Could not assign', e.message); }
        }}
      />

      <TouchableOpacity
        style={{ margin: 20, padding: 14, borderRadius: 10, borderWidth: 1, borderColor: '#f87171', alignItems: 'center' }}
        onPress={() => confirmAction('Delete property', `Delete "${property.name}"? This can't be undone.`, async () => {
          try { await propertyService.remove(property.id); navigation.goBack(); }
          catch (e) { Alert.alert('Could not delete', e.message); }
        })}
      >
        <Text style={{ color: '#f87171', fontWeight: '700' }}>Delete property</Text>
      </TouchableOpacity>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
  section: {
    backgroundColor: '#13161f', borderRadius: 12, margin: 16,
    padding: 16, borderWidth: 1, borderColor: '#1e2130',
  },
  sectionTitle: { fontSize: 13, fontWeight: '700', color: '#4f8ef7', marginBottom: 12, textTransform: 'uppercase', letterSpacing: 0.8 },
  row: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: '#1a1d27' },
  rowLabel: { fontSize: 14, color: '#64748b' },
  rowValue: { fontSize: 14, color: '#e2e8f0', fontWeight: '500', textAlign: 'right', flex: 1, marginLeft: 16 },
  unitRow: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 8 },
  unitLabel: { color: '#94a3b8', fontSize: 14 },
  unitStatus: { fontSize: 13, fontWeight: '600' },
});
