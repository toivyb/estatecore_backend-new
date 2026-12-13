import React from 'react';
import { Modal, View, Text, TouchableOpacity, ScrollView, StyleSheet } from 'react-native';

// items: [{ key, label, sub?, danger? }]
export default function ChoiceModal({ visible, title, subtitle, items, onPick, onClose, emptyText = 'Nothing to choose from.' }) {
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <View style={s.overlay}>
        <View style={s.card}>
          <Text style={s.title}>{title}</Text>
          {subtitle ? <Text style={s.subtitle}>{subtitle}</Text> : null}
          <ScrollView style={{ maxHeight: 340 }}>
            {items.length === 0 ? <Text style={s.empty}>{emptyText}</Text> : items.map(it => (
              <TouchableOpacity key={it.key} style={s.item} onPress={() => onPick(it)}>
                <Text style={[s.label, it.danger && { color: '#f87171' }]}>{it.label}</Text>
                {it.sub ? <Text style={s.sub}>{it.sub}</Text> : null}
              </TouchableOpacity>
            ))}
          </ScrollView>
          <TouchableOpacity style={s.close} onPress={onClose}><Text style={s.closeText}>Close</Text></TouchableOpacity>
        </View>
      </View>
    </Modal>
  );
}

const s = StyleSheet.create({
  overlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.65)', justifyContent: 'center', padding: 20 },
  card: { backgroundColor: '#13161f', borderRadius: 14, padding: 18, borderWidth: 1, borderColor: '#2e3450', maxWidth: 480, width: '100%', alignSelf: 'center' },
  title: { color: '#e2e8f0', fontSize: 18, fontWeight: '700' },
  subtitle: { color: '#64748b', fontSize: 13, marginTop: 4 },
  item: { paddingVertical: 13, borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  label: { color: '#e2e8f0', fontSize: 15, fontWeight: '600' },
  sub: { color: '#64748b', fontSize: 12, marginTop: 2 },
  empty: { color: '#64748b', paddingVertical: 20, textAlign: 'center' },
  close: { marginTop: 12, paddingVertical: 12, alignItems: 'center', borderRadius: 10, backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450' },
  closeText: { color: '#94a3b8', fontWeight: '600' },
});
