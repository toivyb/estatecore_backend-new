/**
 * ReportsScreen (Admin)
 * Financial overview + one-tap CSV / PDF export.
 */
import React, { useState, useEffect } from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity,
  RefreshControl, Alert, Platform, ActivityIndicator,
} from 'react-native';
import { reportService } from '../api/services';
import { BASE_URL } from '../api/AuthService';
import { openDownload } from '../utils/download';

const say = (t, m) => (Platform.OS === 'web' ? window.alert(`${t}\n\n${m || ''}`) : Alert.alert(t, m));

const StatTile = ({ label, value, color = '#4f8ef7', prefix = '' }) => (
  <View style={[styles.tile, { borderTopColor: color }]}>
    <Text style={[styles.tileValue, { color }]}>{prefix}{value}</Text>
    <Text style={styles.tileLabel}>{label}</Text>
  </View>
);

export default function ReportsScreen() {
  const [summary,    setSummary]    = useState(null);
  const [month,      setMonth]      = useState(currentMonth());
  const [refreshing, setRefreshing] = useState(false);
  const [preparing,  setPreparing]  = useState(null);

  const load = async (pull = false) => {
    if (pull) setRefreshing(true);
    try {
      const data = await reportService.getSummary();
      setSummary(data);
    } catch (e) {
      console.error(e);
    } finally {
      setRefreshing(false);
    }
  };

  useEffect(() => { load(); }, []);

  // One tap downloads directly. (Alert.alert with buttons is a no-op in the
  // browser build, so a confirm dialog here made every export tap do nothing.)
  const download = async (type) => {
    if (preparing) return;
    setPreparing(type);
    try {
      const { url } = await reportService.downloadLink(type, month);
      await openDownload(`${BASE_URL}${url}`);
    } catch (e) {
      say('Could not prepare the report', e.message);
    } finally {
      setPreparing(null);
    }
  };

  const months = getPastMonths(6);

  return (
    <ScrollView
      style={styles.container}
      refreshControl={
        <RefreshControl refreshing={refreshing} onRefresh={() => load(true)}
          tintColor="#4f8ef7" />
      }
    >
      {/* Summary tiles */}
      <Text style={styles.section}>Financial Summary</Text>
      {summary ? (
        <>
          <View style={styles.grid}>
            <StatTile
              label="Collected"
              value={`$${summary.total_collected?.toLocaleString()}`}
              color="#34d399"
            />
            <StatTile
              label="Outstanding"
              value={`$${summary.total_outstanding?.toLocaleString()}`}
              color="#f87171"
            />
          </View>
          <View style={styles.grid}>
            <StatTile label="Paid Invoices"   value={summary.paid_invoices}   color="#4f8ef7" />
            <StatTile label="Unpaid Invoices" value={summary.unpaid_invoices} color="#f59e0b" />
          </View>
          <View style={styles.grid}>
            <StatTile label="Late Fees"  value={`$${summary.total_late_fees?.toLocaleString()}`} color="#f59e0b" />
            <StatTile label="Properties" value={summary.total_properties} color="#a78bfa" />
          </View>
        </>
      ) : (
        <Text style={styles.loading}>Loading…</Text>
      )}

      {/* Export buttons */}
      <Text style={styles.section}>Export Reports</Text>

      {/* Month picker for income report */}
      <Text style={styles.label}>Income Report — Month</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.monthRow}>
        {months.map(m => (
          <TouchableOpacity
            key={m}
            style={[styles.monthChip, month === m && styles.monthChipActive]}
            onPress={() => setMonth(m)}
          >
            <Text style={[styles.monthText, month === m && styles.monthTextActive]}>
              {m}
            </Text>
          </TouchableOpacity>
        ))}
      </ScrollView>

      {[
        { key: 'rentRoll', icon: '🏘️', label: 'Rent Roll (CSV)',      sub: 'All tenants + payment status' },
        { key: 'income',   icon: '💰', label: `Income ${month} (CSV)`, sub: 'All payments for selected month' },
        { key: 'lateFees', icon: '⚠️', label: 'Late Fees (CSV)',       sub: 'All late fee charges applied' },
        { key: 'pdf',      icon: '📄', label: 'Rent Roll (PDF)',        sub: 'Formatted PDF for printing' },
      ].map(r => (
        <TouchableOpacity key={r.key} style={styles.exportBtn} disabled={!!preparing}
          onPress={() => download(r.key)}>
          <Text style={styles.exportIcon}>{r.icon}</Text>
          <View style={{ flex: 1 }}>
            <Text style={styles.exportLabel}>{r.label}</Text>
            <Text style={styles.exportSub}>{preparing === r.key ? 'Preparing download…' : r.sub}</Text>
          </View>
          {preparing === r.key
            ? <ActivityIndicator color="#4f8ef7" />
            : <Text style={styles.arrow}>↓</Text>}
        </TouchableOpacity>
      ))}

      <View style={{ height: 40 }} />
    </ScrollView>
  );
}

function currentMonth() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

function getPastMonths(n) {
  const months = [];
  const d = new Date();
  for (let i = 0; i < n; i++) {
    months.push(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`);
    d.setMonth(d.getMonth() - 1);
  }
  return months;
}

const styles = StyleSheet.create({
  container:       { flex: 1, backgroundColor: '#0f1117' },
  section:         { color: '#94a3b8', fontSize: 12, fontWeight: '700', textTransform: 'uppercase',
                     paddingHorizontal: 16, paddingTop: 20, paddingBottom: 10, letterSpacing: 1 },
  grid:            { flexDirection: 'row', paddingHorizontal: 12, marginBottom: 8 },
  tile:            { flex: 1, backgroundColor: '#13161f', borderRadius: 12, margin: 4,
                     padding: 16, borderTopWidth: 3, alignItems: 'center' },
  tileValue:       { fontSize: 22, fontWeight: '800', marginBottom: 4 },
  tileLabel:       { color: '#64748b', fontSize: 12 },
  loading:         { color: '#475569', textAlign: 'center', paddingVertical: 20 },
  label:           { color: '#94a3b8', fontSize: 12, paddingHorizontal: 16, marginTop: 4, marginBottom: 8 },
  monthRow:        { paddingLeft: 16, marginBottom: 16 },
  monthChip:       { backgroundColor: '#1e2130', borderRadius: 8, paddingHorizontal: 14,
                     paddingVertical: 7, marginRight: 8 },
  monthChipActive: { backgroundColor: '#4f8ef7' },
  monthText:       { color: '#94a3b8', fontSize: 13 },
  monthTextActive: { color: '#fff', fontWeight: '600' },
  exportBtn:       { flexDirection: 'row', backgroundColor: '#13161f', marginHorizontal: 16,
                     marginBottom: 8, borderRadius: 12, padding: 16, alignItems: 'center',
                     borderWidth: 1, borderColor: '#1e2130' },
  exportIcon:      { fontSize: 24, marginRight: 14 },
  exportLabel:     { color: '#e2e8f0', fontSize: 15, fontWeight: '600', marginBottom: 2 },
  exportSub:       { color: '#64748b', fontSize: 12 },
  arrow:           { color: '#475569', fontSize: 18, marginLeft: 8 },
});
