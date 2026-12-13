// A client's buildings, each with its tenants listed underneath. Used on the dashboard and the client page.
import React from 'react';
import { View, Text, TouchableOpacity, StyleSheet } from 'react-native';

const money = (n) => `$${Number(n || 0).toLocaleString()}`;

export function tenantBadge(t) {
  if (t.lease_status === 'pending_signature') return { text: t.balance > 0 ? `Due at signing ${money(t.balance)}` : 'Waiting for signed lease', color: '#f59e0b' };
  if (t.rent_status === 'late') return { text: `Late · ${money(t.balance)}`, color: '#f87171' };
  if (t.rent_status === 'partial') return { text: 'Part paid', color: '#f59e0b' };
  if (t.rent_status === 'due_soon') return { text: `Due soon · ${money(t.balance)}`, color: '#f59e0b' };
  return { text: 'Paid up', color: '#34d399' };
}

function TenantRow({ t, onPress }) {
  const b = tenantBadge(t);
  return (
    <TouchableOpacity style={s.tenant} onPress={onPress} activeOpacity={0.7}>
      <Text style={s.unit}>{t.unit_number ? `Unit ${t.unit_number}` : '—'}</Text>
      <View style={{ flex: 1 }}>
        <Text style={s.tname} numberOfLines={1}>{t.name}</Text>
        <Text style={s.tsub} numberOfLines={1}>{t.monthly_rent != null ? `${money(t.monthly_rent)}/mo` : 'No unit yet'}</Text>
      </View>
      <Text style={[s.badge, { color: b.color }]} numberOfLines={1}>{b.text}</Text>
    </TouchableOpacity>
  );
}

export default function BuildingList({ buildings, unassigned = [], onOpenBuilding, onOpenTenant, onAddTenant, compact }) {
  if (!buildings.length && !unassigned.length) return <Text style={s.empty}>No buildings yet</Text>;
  return (
    <View>
      {buildings.map(p => (
        <View key={p.id} style={[s.building, compact && { marginBottom: 8 }]}>
          <TouchableOpacity style={s.bhead} onPress={() => onOpenBuilding && onOpenBuilding(p)} activeOpacity={0.7}>
            <View style={{ flex: 1 }}>
              <Text style={s.bname}>🏢  {p.name}</Text>
              <Text style={s.bsub}>{p.address ? `${p.address} · ` : ''}{p.occupied}/{p.units} occupied{p.reserved ? ` · ${p.reserved} waiting to sign` : ''}</Text>
            </View>
            <Text style={s.arrow}>›</Text>
          </TouchableOpacity>
          {(p.tenants || []).length === 0
            ? <Text style={s.none}>No tenants in this building yet</Text>
            : p.tenants.map(t => <TenantRow key={t.id} t={t} onPress={() => onOpenTenant && onOpenTenant(t)} />)}
          {onAddTenant ? (
            <TouchableOpacity onPress={() => onAddTenant(p)} style={s.addRow}><Text style={s.add}>+ Add tenant to {p.name}</Text></TouchableOpacity>
          ) : null}
        </View>
      ))}
      {unassigned.length > 0 && (
        <View style={s.building}>
          <View style={s.bhead}><Text style={s.bname}>Not in a building yet</Text></View>
          {unassigned.map(t => <TenantRow key={t.id} t={t} onPress={() => onOpenTenant && onOpenTenant(t)} />)}
        </View>
      )}
    </View>
  );
}

const s = StyleSheet.create({
  building: { backgroundColor: '#13161f', borderRadius: 12, marginBottom: 12, borderWidth: 1, borderColor: '#1e2130', overflow: 'hidden' },
  bhead: { flexDirection: 'row', alignItems: 'center', padding: 14, backgroundColor: '#1a1d27' },
  bname: { fontSize: 15, fontWeight: '700', color: '#e2e8f0' },
  bsub: { fontSize: 12, color: '#64748b', marginTop: 3 },
  arrow: { fontSize: 22, color: '#475569', marginLeft: 8 },
  tenant: { flexDirection: 'row', alignItems: 'center', paddingVertical: 11, paddingHorizontal: 14, borderTopWidth: 1, borderTopColor: '#1e2130' },
  unit: { width: 64, fontSize: 12, color: '#94a3b8', fontWeight: '600' },
  tname: { fontSize: 14, color: '#e2e8f0', fontWeight: '600' },
  tsub: { fontSize: 12, color: '#64748b', marginTop: 2 },
  badge: { fontSize: 12, fontWeight: '700', marginLeft: 8, maxWidth: 150, textAlign: 'right' },
  none: { color: '#475569', fontSize: 13, paddingHorizontal: 14, paddingVertical: 10 },
  addRow: { paddingVertical: 11, paddingHorizontal: 14, borderTopWidth: 1, borderTopColor: '#1e2130' },
  add: { color: '#4f8ef7', fontSize: 13, fontWeight: '600' },
  empty: { color: '#475569', fontSize: 13, marginBottom: 10 },
});
