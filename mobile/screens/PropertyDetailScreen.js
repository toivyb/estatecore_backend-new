// mobile/screens/PropertyDetailScreen.js
import React, { useEffect, useState } from 'react';
import {
  View, Text, StyleSheet, ScrollView, ActivityIndicator, Alert, TouchableOpacity,
} from 'react-native';
import { propertyService } from '../api/services';
import { confirmAction } from '../utils/confirm';

export default function PropertyDetailScreen({ route, navigation }) {
  const { property: initial } = route.params;
  const [property, setProperty] = useState(initial);
  const [financials, setFinancials] = useState(null);
  const [units, setUnits] = useState([]);
  const [loading, setLoading] = useState(true);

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
        <Text style={styles.sectionTitle}>Property Info</Text>
        <Row label="Name" value={property.name} />
        <Row label="Address" value={property.address} />
        <Row label="Units" value={property.units} />
        <Row label="Status" value={property.status} />
        <Row label="Type" value={property.property_type} />
        <Row label="Rent/mo" value={property.rent_amount != null ? `$${Number(property.rent_amount).toLocaleString()}` : null} />
      </View>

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
      {units.length > 0 && (
        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Units ({units.length})</Text>
          {units.map((u, i) => (
            <View key={i} style={styles.unitRow}>
              <Text style={styles.unitLabel}>{u.unit_number || `Unit ${i + 1}`}</Text>
              <Text style={[styles.unitStatus, { color: u.occupied ? '#34d399' : '#f87171' }]}>
                {u.occupied ? 'Occupied' : 'Vacant'}
              </Text>
            </View>
          ))}
        </View>
      )}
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
