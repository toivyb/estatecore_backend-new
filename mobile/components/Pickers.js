import React from 'react';
import { View, Text, TouchableOpacity, ScrollView, StyleSheet } from 'react-native';

// Pick one property from a list (value = property id).
export function PropertyPicker({ properties, value, onChange }) {
  if (!properties || properties.length === 0) {
    return <Text style={{ color: '#f59e0b', fontSize: 13 }}>No properties yet. Add a property first.</Text>;
  }
  return (
    <View style={s.box}>
      <ScrollView nestedScrollEnabled>
        {properties.map(p => (
          <TouchableOpacity key={p.id} onPress={() => onChange(p.id)} style={[s.item, value === p.id && s.itemOn]}>
            <Text style={s.itemText}>{value === p.id ? '✓ ' : ''}{p.name}</Text>
            {p.address ? <Text style={s.sub}>{p.address}</Text> : null}
          </TouchableOpacity>
        ))}
      </ScrollView>
    </View>
  );
}

// Pick one item from any list. items: [{ id, label, sub? }]
export function ListPicker({ items, value, onChange, empty = 'Nothing to pick yet.' }) {
  if (!items || items.length === 0) return <Text style={{ color: '#f59e0b', fontSize: 13 }}>{empty}</Text>;
  return (
    <View style={s.box}>
      <ScrollView nestedScrollEnabled>
        {items.map(i => (
          <TouchableOpacity key={i.id} onPress={() => onChange(i.id)} style={[s.item, value === i.id && s.itemOn]}>
            <Text style={s.itemText}>{value === i.id ? '✓ ' : ''}{i.label}</Text>
            {i.sub ? <Text style={s.sub}>{i.sub}</Text> : null}
          </TouchableOpacity>
        ))}
      </ScrollView>
    </View>
  );
}

// Pick one of a few options shown as chips. options: [{ key, label }]
export function Chips({ options, value, onChange }) {
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
      {options.map(o => (
        <TouchableOpacity key={o.key} onPress={() => onChange(o.key)} style={[s.chip, value === o.key && s.chipOn]}>
          <Text style={{ color: value === o.key ? '#fff' : '#94a3b8', fontWeight: '600', fontSize: 13 }}>{o.label}</Text>
        </TouchableOpacity>
      ))}
    </View>
  );
}

const s = StyleSheet.create({
  box: { maxHeight: 150, borderWidth: 1, borderColor: '#2e3450', borderRadius: 10, overflow: 'hidden' },
  item: { padding: 11, backgroundColor: '#1a1d27', borderBottomWidth: 1, borderBottomColor: '#13161f' },
  itemOn: { backgroundColor: '#1f3a6b' },
  itemText: { color: '#e2e8f0', fontWeight: '600' },
  sub: { color: '#64748b', fontSize: 12 },
  chip: { paddingHorizontal: 12, paddingVertical: 8, borderRadius: 8, backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450' },
  chipOn: { backgroundColor: '#4f8ef7', borderColor: '#4f8ef7' },
});
