// mobile/screens/GateAccessScreen.js
import React, { useEffect, useState, useCallback } from 'react';
import { tc } from '../theme';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity,
  TextInput, RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { accessService, gateService } from '../api/services';
import ChoiceModal from '../components/ChoiceModal';

export default function GateAccessScreen({ navigation }) {
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [plate, setPlate] = useState('');
  const [checking, setChecking] = useState(false);
  const [checkResult, setCheckResult] = useState(null);
  const [unlocking, setUnlocking] = useState(false);
  const [gates, setGates] = useState([]);
  const [pickGate, setPickGate] = useState(false);
  useEffect(() => navigation.addListener('focus', () => { gateService.list().then(g => setGates(Array.isArray(g) ? g.filter(x => x.is_active) : [])).catch(() => {}); }), [navigation]);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await accessService.getLogs();
      setLogs(Array.isArray(data) ? data : data.logs || []);
    } catch (err) {
      Alert.alert('Error', err.message);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const checkPlate = async () => {
    if (!plate.trim()) return;
    setChecking(true);
    setCheckResult(null);
    try {
      const result = await accessService.checkPlate(plate.trim().toUpperCase());
      setCheckResult(result);
    } catch (err) {
      Alert.alert('Error', err.message);
    } finally {
      setChecking(false);
    }
  };

  const manualUnlock = async (gate) => {
    if (!gate && gates.length > 1) { setPickGate(true); return; }
    const target = gate || gates[0];
    setUnlocking(true);
    try {
      if (!target) {
        Alert.alert('No gate set up', 'Add a gate or door and its property first (Manage gates).');
        return;
      }
      const r = await gateService.unlock(target.id);
      Alert.alert(r.ok ? 'Done' : 'Problem', r.msg);
    } catch (err) {
      Alert.alert('Error', err.message);
    } finally {
      setUnlocking(false);
    }
  };

  const renderLog = ({ item }) => (
    <View style={styles.logRow}>
      <View style={[styles.dot, { backgroundColor: /^(granted|manual unlock)/.test(item.status || '') && !/FAILED/.test(item.status) ? '#34d399' : '#f87171' }]} />
      <View style={styles.logInfo}>
        <Text style={styles.logPlate}>{item.user || '—'}{item.door ? ` · ${item.door}` : ''}</Text>
        <Text style={styles.logTime}>{item.time?.slice(0, 16)}</Text>
      </View>
      <Text style={[styles.logStatus, { color: /^(granted|manual unlock)/.test(item.status || '') && !/FAILED/.test(item.status) ? '#34d399' : '#f87171' }]}>
        {item.status}
      </Text>
    </View>
  );

  return (
    <View style={styles.container}>
      <View style={[styles.header, { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }]}>
        <Text style={styles.headerTitle}>Gate Access</Text>
        <TouchableOpacity onPress={() => navigation.navigate('Plates')} style={{ backgroundColor: tc('#1e3a5f'), borderRadius: 8, paddingHorizontal: 12, paddingVertical: 8, marginRight: 8 }}>
          <Text style={{ color: tc('#93c5fd'), fontWeight: '700' }}>Plates</Text>
        </TouchableOpacity>
        <TouchableOpacity onPress={() => navigation.navigate('Gates')} style={{ backgroundColor: '#4f8ef7', borderRadius: 8, paddingHorizontal: 14, paddingVertical: 8 }}>
          <Text style={{ color: '#fff', fontWeight: '700' }}>Manage gates</Text>
        </TouchableOpacity>
      </View>

      <View style={styles.controls}>
        {/* Plate check */}
        <View style={styles.checkRow}>
          <TextInput
            style={styles.plateInput}
            placeholder="Plate number..."
            placeholderTextColor="#475569"
            value={plate}
            onChangeText={setPlate}
            autoCapitalize="characters"
            returnKeyType="search"
            onSubmitEditing={checkPlate}
          />
          <TouchableOpacity style={styles.checkBtn} onPress={checkPlate} disabled={checking}>
            {checking ? <ActivityIndicator color="#fff" size="small" /> : <Text style={styles.checkBtnText}>Check</Text>}
          </TouchableOpacity>
        </View>

        {checkResult && (
          <View style={[styles.result, { borderColor: checkResult.access ? '#34d399' : '#f87171' }]}>
            <Text style={[styles.resultText, { color: checkResult.access ? '#34d399' : '#f87171' }]}>
              {checkResult.access ? '✓ Access Granted' : '✗ Access Denied'}
            </Text>
            {checkResult.reason ? <Text style={styles.resultReason}>{checkResult.reason}</Text> : null}
          </View>
        )}

        {/* Manual unlock */}
        <TouchableOpacity style={styles.unlockBtn} onPress={() => manualUnlock()} disabled={unlocking}>
          {unlocking ? <ActivityIndicator color="#fff" size="small" /> : <Text style={styles.unlockText}>🔓 Manual Gate Open</Text>}
        </TouchableOpacity>
      </View>

      <Text style={styles.logsTitle}>Recent Access Logs</Text>

      {loading ? (
        <ActivityIndicator color="#4f8ef7" style={{ marginTop: 40 }} />
      ) : (
        <FlatList
          data={logs}
          keyExtractor={(item, i) => String(item.id || i)}
          renderItem={renderLog}
          contentContainerStyle={styles.list}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); load(true); }} tintColor="#4f8ef7" />}
          ListEmptyComponent={<Text style={styles.empty}>No recent activity</Text>}
        />
      )}
      <ChoiceModal
        visible={pickGate}
        title="Open which gate?"
        items={gates.map(g => ({ key: String(g.id), label: g.name, sub: g.property_name }))}
        onClose={() => setPickGate(false)}
        onPick={(it) => { setPickGate(false); manualUnlock(gates.find(g => String(g.id) === it.key)); }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: tc('#0f1117') },
  header: {
    paddingHorizontal: 20, paddingTop: 56, paddingBottom: 14,
    backgroundColor: '#13161f', borderBottomWidth: 1, borderBottomColor: '#1e2130',
  },
  headerTitle: { fontSize: 20, fontWeight: '700', color: '#e2e8f0' },
  controls: { backgroundColor: '#13161f', padding: 16, borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  checkRow: { flexDirection: 'row', gap: 10, marginBottom: 10 },
  plateInput: {
    flex: 1, backgroundColor: '#1a1d27', borderRadius: 10, padding: 12,
    color: '#e2e8f0', fontSize: 15, borderWidth: 1, borderColor: '#2e3450',
    letterSpacing: 2,
  },
  checkBtn: { backgroundColor: '#4f8ef7', borderRadius: 10, paddingHorizontal: 18, justifyContent: 'center' },
  checkBtnText: { color: '#fff', fontWeight: '700', fontSize: 15 },
  result: {
    borderWidth: 1, borderRadius: 10, padding: 12, marginBottom: 10,
  },
  resultText: { fontSize: 15, fontWeight: '700' },
  resultReason: { fontSize: 13, color: '#94a3b8', marginTop: 4 },
  unlockBtn: {
    backgroundColor: '#7c3aed', borderRadius: 10, padding: 14,
    alignItems: 'center',
  },
  unlockText: { color: '#fff', fontWeight: '700', fontSize: 15 },
  logsTitle: {
    fontSize: 12, fontWeight: '700', color: '#475569', letterSpacing: 1,
    textTransform: 'uppercase', paddingHorizontal: 16, paddingTop: 16, paddingBottom: 8,
  },
  list: { paddingHorizontal: 16, paddingBottom: 40 },
  logRow: {
    flexDirection: 'row', alignItems: 'center',
    backgroundColor: '#13161f', borderRadius: 10, padding: 14,
    marginBottom: 8, borderWidth: 1, borderColor: '#1e2130',
  },
  dot: { width: 10, height: 10, borderRadius: 5, marginRight: 12 },
  logInfo: { flex: 1 },
  logPlate: { fontSize: 15, fontWeight: '700', color: '#e2e8f0', letterSpacing: 1 },
  logTime: { fontSize: 12, color: '#64748b', marginTop: 2 },
  logStatus: { fontSize: 13, fontWeight: '600' },
  empty: { textAlign: 'center', color: '#475569', marginTop: 40, fontSize: 15 },
});
