// The "add tenant" form used on the client page and the Tenants screen.
import React from 'react';
import { View, Text, ScrollView, TouchableOpacity } from 'react-native';
import { Chips } from './Pickers';
import { tc } from '../theme';

export function tenantFields(vacant, { plate = true } = {}) {
  return [
    { key: 'name', label: 'Full name', required: true },
    { key: 'email', label: 'Email', keyboard: 'email-address', required: true },
    { key: 'phone', label: 'Mobile (for WhatsApp messages)', keyboard: 'phone-pad', placeholder: 'optional, with country code, e.g. +1 555 123 4567' },
    { key: 'password', label: 'Temporary password (12+ characters)', secure: true, required: true },
    ...(plate ? [{ key: 'plate', label: 'License plate (for the gate)', placeholder: 'optional' }] : []),
    { key: 'unit_id', label: 'Property & unit *', type: 'custom', render: (val, set) => (
      vacant.length === 0
        ? <Text style={{ color: '#f59e0b', fontSize: 13 }}>No vacant units. Add a building with units first.</Text>
        : <View style={{ maxHeight: 170, borderWidth: 1, borderColor: tc('#2e3450'), borderRadius: 10, overflow: 'hidden' }}>
            <ScrollView nestedScrollEnabled>
              {vacant.map(u => (
                <TouchableOpacity key={u.id} onPress={() => set(u.id)}
                  style={{ padding: 11, backgroundColor: tc(val === u.id ? '#1f3a6b' : '#1a1d27'), borderBottomWidth: 1, borderBottomColor: tc('#13161f') }}>
                  <Text style={{ color: tc('#e2e8f0'), fontWeight: '600' }}>{val === u.id ? '✓ ' : ''}{u.label}</Text>
                  <Text style={{ color: tc('#64748b'), fontSize: 12 }}>{u.sub}</Text>
                </TouchableOpacity>
              ))}
            </ScrollView>
          </View>
    ) },
    { key: 'move_in', label: 'Security deposit + first month\'s rent due at signing?', type: 'custom', render: (val, set) => (
      <Chips value={val || 'yes'} onChange={set} options={[{ key: 'yes', label: 'Yes, charge them' }, { key: 'no', label: 'No (already lives there)' }]} />
    ) },
    { key: 'deposit_amount', label: 'Security deposit ($)', keyboard: 'numeric', placeholder: 'leave empty = one month\'s rent; 0 = no deposit' },
  ];
}

// Checks the form and turns it into the body for POST /tenants.
export function tenantBody(v, extra = {}) {
  if ((v.password || '').length < 12) throw new Error('Password must be at least 12 characters');
  if (!v.unit_id) throw new Error('Choose the property and unit this tenant lives in');
  const dep = String(v.deposit_amount ?? '').trim();
  if (dep !== '' && !(Number(dep) >= 0)) throw new Error('The deposit must be a number (0 for none)');
  return {
    ...extra,
    name: v.name, email: v.email, password: v.password, plate: v.plate || '', phone: v.phone || '',
    unit_id: v.unit_id, move_in_charges: (v.move_in || 'yes') === 'yes',
    ...(dep !== '' ? { deposit_amount: Number(dep) } : {}),
  };
}
