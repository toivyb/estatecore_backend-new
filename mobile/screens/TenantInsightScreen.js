/**
 * TenantInsightScreen.js
 * ------------------------------------------------------------------
 * Full AI report for a single tenant:
 *   - Lease reliability score (0-100 with breakdown)
 *   - Late-payment risk (0-100 with factor list)
 *   - Smart renewal recommendation
 *
 * Route params: { tenantId, name }
 * If no tenantId → shows a tenant picker list (from /users?role=tenant).
 */
import React, { useState, useEffect, useCallback } from 'react';
import {
  View, Text, ScrollView, TouchableOpacity,
  StyleSheet, ActivityIndicator, RefreshControl,
} from 'react-native';
import { aiService, tenantService } from '../api/services';

const BG      = '#0f1117';
const SURFACE = '#13161f';
const BORDER  = '#1e2130';
const BLUE    = '#4f8ef7';
const GREEN   = '#34d399';
const RED     = '#f87171';
const AMBER   = '#f59e0b';
const TEXT    = '#f1f5f9';
const SUBTEXT = '#94a3b8';
const MUTED   = '#6b7280';

function RingScore({ value, color, size = 80, label }) {
  return (
    <View style={{ alignItems: 'center' }}>
      <View style={[styles.ring, {
        width: size, height: size, borderRadius: size / 2,
        borderColor: color || BLUE,
      }]}>
        <Text style={[styles.ringValue, { color: color || BLUE, fontSize: size * 0.28 }]}>
          {value}
        </Text>
      </View>
      {label ? <Text style={styles.ringLabel}>{label}</Text> : null}
    </View>
  );
}

function FactorRow({ label, value }) {
  const isPositive = !label?.toLowerCase().includes('miss') &&
                     !label?.toLowerCase().includes('overdue') &&
                     !label?.toLowerCase().includes('risk');
  return (
    <View style={styles.factorRow}>
      <Text style={styles.factorLabel}>{label}</Text>
      <Text style={[styles.factorValue, { color: isPositive ? GREEN : AMBER }]}>{value}</Text>
    </View>
  );
}

export default function TenantInsightScreen({ route, navigation }) {
  const { tenantId: initialId, name: initialName } = route.params || {};

  const [tenants,    setTenants]    = useState([]);
  const [selId,      setSelId]      = useState(initialId || null);
  const [selName,    setSelName]    = useState(initialName || '');
  const [score,      setScore]      = useState(null);
  const [risk,       setRisk]       = useState(null);
  const [renewal,    setRenewal]    = useState(null);
  const [loading,    setLoading]    = useState(!!initialId);
  const [refreshing, setRefreshing] = useState(false);
  const [error,      setError]      = useState(null);

  // Load tenant list if no id given
  useEffect(() => {
    if (!initialId) {
      // Try to fetch tenant list
      fetch && tenantService?.getTenants?.()?.then?.((r) => {
        const list = r.data || r;
        setTenants(Array.isArray(list) ? list : []);
      }).catch(() => {});
    }
  }, [initialId]);

  const loadInsights = useCallback(async (tid, silent = false) => {
    if (!tid) return;
    if (!silent) setLoading(true);
    setError(null);
    try {
      const [s, r, re] = await Promise.all([
        aiService.tenantScore(tid),
        aiService.tenantRisk(tid),
        aiService.tenantRenewal(tid),
      ]);
      setScore(s.data || s);
      setRisk(r.data || r);
      setRenewal(re.data || re);
    } catch (e) {
      setError(e?.response?.data?.msg || e?.message || 'Failed to load');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => { if (selId) loadInsights(selId); }, [selId, loadInsights]);

  const onRefresh = () => { setRefreshing(true); loadInsights(selId, true); };

  if (!selId) {
    // Simple picker if no tenant was passed
    return (
      <ScrollView style={styles.container} contentContainerStyle={{ paddingBottom: 32 }}>
        <View style={styles.header}>
          <Text style={styles.headerTitle}>👤  Tenant Insights</Text>
          <Text style={styles.headerSub}>Select a tenant to analyse</Text>
        </View>
        {tenants.length === 0 && (
          <View style={styles.center}>
            <ActivityIndicator color={BLUE} />
            <Text style={styles.loadingText}>Loading tenants…</Text>
          </View>
        )}
        {tenants.map((t) => (
          <TouchableOpacity key={t.id} style={styles.listCard}
            onPress={() => { setSelId(t.id); setSelName(t.name); }}>
            <Text style={styles.name}>{t.name}</Text>
            <Text style={styles.subtext}>{t.email}</Text>
          </TouchableOpacity>
        ))}
      </ScrollView>
    );
  }

  if (loading) {
    return (
      <View style={styles.center}>
        <ActivityIndicator color={BLUE} size="large" />
        <Text style={styles.loadingText}>Analysing {selName || 'tenant'}…</Text>
      </View>
    );
  }

  if (error) {
    return (
      <View style={styles.center}>
        <Text style={{ fontSize: 36, marginBottom: 10 }}>⚠️</Text>
        <Text style={styles.errorText}>{error}</Text>
        <TouchableOpacity style={styles.retryBtn} onPress={() => loadInsights(selId)}>
          <Text style={styles.retryTxt}>Retry</Text>
        </TouchableOpacity>
      </View>
    );
  }

  const renewalColor =
    renewal?.recommendation === 'Renew'          ? GREEN :
    renewal?.recommendation === 'Review'         ? AMBER :
    renewal?.recommendation === 'Do not renew'   ? RED   : BLUE;

  return (
    <ScrollView
      style={styles.container}
      contentContainerStyle={{ paddingBottom: 40 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={BLUE} />}
    >
      {/* Header */}
      <View style={styles.header}>
        <Text style={styles.headerTitle}>{selName || 'Tenant'}</Text>
        <Text style={styles.headerSub}>AI tenant analysis</Text>
      </View>

      {/* Score + Risk rings */}
      <View style={styles.ringsRow}>
        {score && (
          <RingScore
            value={score.score}
            color={score.color || GREEN}
            size={96}
            label="Reliability"
          />
        )}
        {risk && (
          <RingScore
            value={risk.risk}
            color={risk.color || RED}
            size={96}
            label="Late Risk"
          />
        )}
      </View>

      {/* Bands */}
      <View style={styles.bandsRow}>
        {score && (
          <View style={[styles.bandChip, { borderColor: score.color || GREEN }]}>
            <Text style={[styles.bandText, { color: score.color || GREEN }]}>
              {score.band}
            </Text>
          </View>
        )}
        {risk && (
          <View style={[styles.bandChip, { borderColor: risk.color || RED }]}>
            <Text style={[styles.bandText, { color: risk.color || RED }]}>
              {risk.label}
            </Text>
          </View>
        )}
      </View>

      {/* Score breakdown */}
      {score?.breakdown && (
        <View style={styles.section}>
          <Text style={styles.sectionTitle}>📊  Score Breakdown</Text>
          <View style={styles.card}>
            {Object.entries(score.breakdown).map(([k, v]) => (
              <FactorRow key={k} label={k.replace(/_/g, ' ')} value={String(v)} />
            ))}
          </View>
        </View>
      )}

      {/* Risk factors */}
      {risk?.factors && (
        <View style={styles.section}>
          <Text style={styles.sectionTitle}>⚠️  Risk Factors</Text>
          <View style={styles.card}>
            {risk.factors.map((f, i) => (
              <View key={i} style={styles.riskFactorRow}>
                <Text style={styles.riskFactorText}>• {f}</Text>
              </View>
            ))}
          </View>
        </View>
      )}

      {/* Renewal */}
      {renewal && (
        <View style={styles.section}>
          <Text style={styles.sectionTitle}>📋  Renewal Recommendation</Text>
          <View style={[styles.card, { borderLeftWidth: 4, borderLeftColor: renewalColor }]}>
            <View style={styles.renewalHeader}>
              <Text style={[styles.renewalDecision, { color: renewalColor }]}>
                {renewal.recommendation}
              </Text>
              {renewal.change_pct !== undefined && (
                <View style={[styles.changeChip, {
                  backgroundColor: renewal.change_pct >= 0 ? '#1a2a1f' : '#2a1a1f',
                }]}>
                  <Text style={[styles.changePct, {
                    color: renewal.change_pct >= 0 ? GREEN : RED,
                  }]}>
                    {renewal.change_pct >= 0 ? '+' : ''}{(renewal.change_pct * 100).toFixed(0)}%
                  </Text>
                </View>
              )}
            </View>

            {renewal.suggested_rent && (
              <Text style={styles.suggestedRent}>
                Suggested rent: ${renewal.suggested_rent?.toFixed(2)}/mo
              </Text>
            )}

            {renewal.rationale?.map((r, i) => (
              <View key={i} style={styles.rationaleRow}>
                <Text style={styles.rationaleText}>→  {r}</Text>
              </View>
            ))}
          </View>
        </View>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container:    { flex: 1, backgroundColor: BG },
  center:       { flex: 1, backgroundColor: BG, alignItems: 'center', justifyContent: 'center', padding: 24 },
  loadingText:  { color: SUBTEXT, marginTop: 12, fontSize: 14 },
  errorText:    { color: RED, textAlign: 'center', marginBottom: 16 },
  retryBtn:     { backgroundColor: BLUE, borderRadius: 8, paddingHorizontal: 24, paddingVertical: 10 },
  retryTxt:     { color: '#fff', fontWeight: '600' },

  header:      { padding: 20, paddingBottom: 4 },
  headerTitle: { color: TEXT, fontSize: 22, fontWeight: '700' },
  headerSub:   { color: SUBTEXT, fontSize: 13, marginTop: 2 },

  ringsRow:  { flexDirection: 'row', justifyContent: 'space-evenly', paddingVertical: 24 },
  ring: { borderWidth: 3, alignItems: 'center', justifyContent: 'center' },
  ringValue: { fontWeight: '800' },
  ringLabel: { color: SUBTEXT, fontSize: 12, marginTop: 6, fontWeight: '600' },

  bandsRow: { flexDirection: 'row', justifyContent: 'space-evenly', marginBottom: 8 },
  bandChip: { borderWidth: 1, borderRadius: 20, paddingHorizontal: 14, paddingVertical: 4 },
  bandText: { fontSize: 12, fontWeight: '700' },

  section:      { marginTop: 20, marginHorizontal: 16 },
  sectionTitle: { color: SUBTEXT, fontSize: 11, fontWeight: '700', letterSpacing: 1,
                  textTransform: 'uppercase', marginBottom: 8 },

  card: {
    backgroundColor: SURFACE, borderRadius: 12, padding: 14,
    borderWidth: 1, borderColor: BORDER,
  },
  listCard: {
    backgroundColor: SURFACE, borderRadius: 12, marginHorizontal: 16, marginBottom: 8,
    padding: 16, borderWidth: 1, borderColor: BORDER,
  },
  name:    { color: TEXT, fontSize: 15, fontWeight: '600' },
  subtext: { color: SUBTEXT, fontSize: 12, marginTop: 2 },

  factorRow:    { flexDirection: 'row', justifyContent: 'space-between',
                  paddingVertical: 7, borderBottomWidth: 1, borderBottomColor: BORDER },
  factorLabel:  { color: SUBTEXT, fontSize: 13, textTransform: 'capitalize' },
  factorValue:  { fontSize: 13, fontWeight: '600' },

  riskFactorRow:  { paddingVertical: 5, borderBottomWidth: 1, borderBottomColor: BORDER },
  riskFactorText: { color: AMBER, fontSize: 13 },

  renewalHeader:   { flexDirection: 'row', alignItems: 'center', marginBottom: 8 },
  renewalDecision: { fontSize: 20, fontWeight: '800', flex: 1 },
  changeChip:      { borderRadius: 8, paddingHorizontal: 10, paddingVertical: 4 },
  changePct:       { fontSize: 14, fontWeight: '700' },
  suggestedRent:   { color: SUBTEXT, fontSize: 13, marginBottom: 8 },
  rationaleRow:    { paddingVertical: 4 },
  rationaleText:   { color: SUBTEXT, fontSize: 12 },
});
