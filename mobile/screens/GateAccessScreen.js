// mobile/screens/GateAccessScreen.js
import React, { useEffect, useState, useCallback } from 'react';
import {
  View, Text, StyleSheet, FlatList, TouchableOpacity,
  TextInput, RefreshControl, ActivityIndicator, Alert,
} from 'react-native';
import { accessService } from '../api/services';

export default function GateAccessScreen() {
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [plate, setPlate] = useState('');
  const [checking, setChecking] = useState(false);
  const [checkResult, setCheckResult] = useState(null);
  const [unlocking, setUnlocking] = useState(false);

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

  const manualUnlock = async () => {
    setUnlocking(true);
    try {
      await accessService.unlock();
      Alert.alert('✓ Gate opened', 'Gate unlocked for 10 seconds');
    } catch (err) {
      Alert.alert('Error', err.message);
    } finally {
      setUnlocking(false);
    }
  };

  const renderLog = ({ item }) => (
    <View style={styles.logRow}>
      <View style={[styles.dot, { backgroundColor: item.granted ? '#34d399' : '#f87171' }]} />
      <View style={styles.logInfo}>
        <Text style={styles.logPlate}>{item.plate || '—'}</Text>
        <Text style={styles.logTime}>{item.timestamp?.slice(0, 16).replace('T', ' ')}</Text>
      </View>
      <Text style={[styles.logStatus, { color: item.granted ? '#34d399' : '#f87171' }]}>
        {item.granted ? 'Granted' : 'Denied'}
      </Text>
    </View>
  );

  return (
    <View style={styles.container}>
      <View style={styles.header}>
        <Text style={styles.headerTitle}>Gate Access</Text>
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
        <TouchableOpacity style={styles.unlockBtn} onPress={manualUnlock} disabled={unlocking}>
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
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#0f1117' },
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
