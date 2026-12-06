/**
 * PropertyInsightScreen.js
 * ------------------------------------------------------------------
 * Full AI report for a single property:
 *   - Asset health grade + pillar breakdown
 *   - 30-day maintenance forecast
 *   - Utility cost forecast
 *   - Revenue leakage items
 *
 * Route params: { propertyId, name }
 * If no propertyId → shows a property picker list (from /properties).
 */
import React, { useState, useEffect, useCallback } from 'react';
import {
  View, Text, ScrollView, TouchableOpacity,
  StyleSheet, ActivityIndicator, RefreshControl,
} from 'react-native';
import { aiService, propertyService } from '../api/services';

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

function ProgressBar({ value, max = 100, color }) {
  const pct = Math.min(100, Math.max(0, (value / max) * 100));
  return (
    <View style={styles.barTrack}>
      <View style={[styles.barFill, { width: `${pct}%`, backgroundColor: color || BLUE }]} />
    </View>
  );
}

function PillarRow({ label, score, max = 100, color }) {
  return (
    <View style={styles.pillarRow}>
      <Text style={styles.pillarLabel}>{label}</Text>
      <ProgressBar value={score} max={max} color={color} />
      <Text style={[styles.pillarScore, { color: color || BLUE }]}>
        {score}/{max}
      </Text>
    </View>
  );
}

function Section({ title, children }) {
  return (
    <View style={styles.section}>
      <Text style={styles.sectionTitle}>{title}</Text>
      {children}
    </View>
  );
}

function InfoCard({ icon, label, value, color, sub }) {
  return (
    <View style={styles.infoCard}>
      <Text style={styles.infoIcon}>{icon}</Text>
      <View style={{ flex: 1 }}>
        <Text style={styles.infoLabel}>{label}</Text>
        <Text style={[styles.infoValue, { color: color || TEXT }]}>{value}</Text>
        {sub ? <Text style={styles.infoSub}>{sub}</Text> : null}
      </View>
    </View>
  );
}

export default function PropertyInsightScreen({ route, navigation }) {
  const { propertyId: initialId, name: initialName } = route.params || {};

  const [properties, setProperties] = useState([]);
  const [selId,      setSelId]      = useState(initialId || null);
  const [selName,    setSelName]    = useState(initialName || '');
  const [health,     setHealth]     = useState(null);
  const [maint,      setMaint]      = useState(null);
  const [utility,    setUtility]    = useState(null);
  const [leakage,    setLeakage]    = useState(null);
  const [loading,    setLoading]    = useState(!!initialId);
  const [refreshing, setRefreshing] = useState(false);
  const [error,      setError]      = useState(null);

  // Load property list if no id given
  useEffect(() => {
    if (!initialId) {
      propertyService.getAll().then((r) => {
        const list = r.data || r;
        setProperties(Array.isArray(list) ? list : list.properties || []);
      }).catch(() => {});
    }
  }, [initialId]);

  const loadInsights = useCallback(async (pid, silent = false) => {
    if (!pid) return;
    if (!silent) setLoading(true);
    setError(null);
    try {
      const [h, m, u, l] = await Promise.all([
        aiService.propertyHealth(pid),
        aiService.propertyMaintenance(pid),
        aiService.propertyUtility(pid),
        aiService.propertyLeakage(pid),
      ]);
      setHealth(h.data || h);
      setMaint(m.data || m);
      setUtility(u.data || u);
      setLeakage(l.data || l);
    } catch (e) {
      setError(e?.response?.data?.msg || e?.message || 'Failed to load');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => { if (selId) loadInsights(selId); }, [selId, loadInsights]);

  const onRefresh = () => { setRefreshing(true); loadInsights(selId, true); };

  const selectProperty = (p) => {
    setSelId(p.id);
    setSelName(p.name);
    setHealth(null); setMaint(null); setUtility(null); setLeakage(null);
  };

  // ── Property picker ───────────────────────────────────────────────
  if (!selId) {
    return (
      <ScrollView style={styles.container} contentContainerStyle={{ paddingBottom: 32 }}>
        <View style={styles.header}>
          <Text style={styles.headerTitle}>🏢  Property Insights</Text>
          <Text style={styles.headerSub}>Select a property to analyse</Text>
        </View>
        {properties.map((p) => (
          <TouchableOpacity key={p.id} style={styles.listCard} onPress={() => selectProperty(p)}>
            <Text style={styles.name}>{p.name}</Text>
            <Text style={styles.subtext}>{p.address || ''}</Text>
          </TouchableOpacity>
        ))}
      </ScrollView>
    );
  }

  // ── Loading ───────────────────────────────────────────────────────
  if (loading) {
    return (
      <View style={styles.center}>
        <ActivityIndicator color={BLUE} size="large" />
        <Text style={styles.loadingText}>Analysing {selName || 'property'}…</Text>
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

  const gradeColor = health?.color || BLUE;

  return (
    <ScrollView
      style={styles.container}
      contentContainerStyle={{ paddingBottom: 40 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={BLUE} />}
    >
      {/* Header */}
      <View style={styles.header}>
        <Text style={styles.headerTitle}>{selName || 'Property'}</Text>
        <Text style={styles.headerSub}>AI health report</Text>
      </View>

      {/* Health Grade */}
      {health && (
        <Section title="🏥  Asset Health">
          <View style={styles.gradeHero}>
            <View style={[styles.gradeBadgeLg, { borderColor: gradeColor }]}>
              <Text style={[styles.gradeTextLg, { color: gradeColor }]}>{health.grade}</Text>
            </View>
            <View style={{ flex: 1, marginLeft: 16 }}>
              <Text style={[styles.gradeScore, { color: gradeColor }]}>
                {health.score}/100
              </Text>
              {health.alerts?.slice(0, 2).map((a, i) => (
                <Text key={i} style={styles.alertLine}>⚠️  {a}</Text>
              ))}
            </View>
          </View>

          {/* Pillar breakdown */}
          {health.pillars && (
            <View style={[styles.card, { marginTop: 10 }]}>
              <PillarRow label="💰 Financial"   score={health.pillars.financial || 0}   max={35} color={GREEN} />
              <PillarRow label="🔧 Maintenance" score={health.pillars.maintenance || 0} max={30} color={AMBER} />
              <PillarRow label="🏠 Occupancy"   score={health.pillars.occupancy || 0}   max={20} color={BLUE} />
              <PillarRow label="👤 Tenants"     score={health.pillars.tenant_quality || 0} max={15} color={GREEN} />
            </View>
          )}
        </Section>
      )}

      {/* Maintenance Forecast */}
      {maint && (
        <Section title="🔧  Maintenance Forecast (30 days)">
          <View style={styles.card}>
            <InfoCard
              icon="📋"
              label="Expected requests"
              value={`${maint.expected_requests} requests`}
              color={maint.color || BLUE}
            />
            <InfoCard
              icon="📊"
              label="Monthly average"
              value={`${maint.avg_monthly?.toFixed(1)} / month`}
              color={TEXT}
            />
            <InfoCard
              icon="🔓"
              label="Open right now"
              value={`${maint.open_now} open`}
              color={maint.open_now > 3 ? RED : AMBER}
            />
            {maint.recommendations?.slice(0, 3).map((r, i) => (
              <View key={i} style={styles.tip}>
                <Text style={styles.tipText}>→  {r}</Text>
              </View>
            ))}
          </View>
        </Section>
      )}

      {/* Utility Forecast */}
      {utility && (
        <Section title="⚡  Utility Forecast">
          <View style={styles.card}>
            <InfoCard
              icon="💡"
              label="Forecast this month"
              value={`$${utility.forecast_amount?.toFixed(2)}`}
              color={utility.risk_level === 'High' ? RED : utility.risk_level === 'Moderate' ? AMBER : GREEN}
              sub={`Risk: ${utility.risk_level}`}
            />
            <InfoCard
              icon="🏠"
              label="Baseline per unit"
              value={`$${utility.baseline_per_unit?.toFixed(2)}`}
              color={TEXT}
            />
            {utility.tips?.slice(0, 3).map((t, i) => (
              <View key={i} style={styles.tip}>
                <Text style={styles.tipText}>💡  {t}</Text>
              </View>
            ))}
          </View>
        </Section>
      )}

      {/* Leakage */}
      {leakage && (
        <Section title="💸  Revenue Leakage">
          <View style={styles.card}>
            <View style={styles.leakageHeader}>
              <Text style={styles.leakageTotal}>
                ${leakage.total_leakage?.toLocaleString('en-US', { minimumFractionDigits: 2 })}
              </Text>
              <Text style={styles.subtext}>total leakage detected</Text>
            </View>
            {leakage.items?.map((item, i) => (
              <View key={i} style={styles.leakageRow}>
                <Text style={styles.leakageType}>{item.type?.replace(/_/g, ' ')}</Text>
                <Text style={[styles.leakageAmt, { color: RED }]}>${item.amount?.toFixed(2)}</Text>
              </View>
            ))}
            {(!leakage.items || leakage.items.length === 0) && (
              <Text style={styles.noLeakage}>✅  No leakage detected</Text>
            )}
          </View>
        </Section>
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

  gradeHero: { flexDirection: 'row', alignItems: 'center' },
  gradeBadgeLg: { width: 72, height: 72, borderRadius: 36, borderWidth: 3,
                  alignItems: 'center', justifyContent: 'center' },
  gradeTextLg:  { fontSize: 30, fontWeight: '900' },
  gradeScore:   { fontSize: 24, fontWeight: '800' },
  alertLine:    { color: AMBER, fontSize: 12, marginTop: 4 },

  pillarRow:   { marginBottom: 10 },
  pillarLabel: { color: SUBTEXT, fontSize: 12, marginBottom: 4 },
  barTrack: { height: 6, backgroundColor: BORDER, borderRadius: 3, flex: 1,
              flexDirection: 'row', overflow: 'hidden', marginBottom: 2 },
  barFill:  { height: '100%', borderRadius: 3 },
  pillarScore: { fontSize: 11, fontWeight: '600', textAlign: 'right' },

  infoCard:  { flexDirection: 'row', alignItems: 'flex-start', paddingVertical: 8,
               borderBottomWidth: 1, borderBottomColor: BORDER },
  infoIcon:  { fontSize: 20, marginRight: 10, width: 28 },
  infoLabel: { color: SUBTEXT, fontSize: 11 },
  infoValue: { fontSize: 16, fontWeight: '700', marginVertical: 1 },
  infoSub:   { color: MUTED, fontSize: 11 },

  tip:     { backgroundColor: '#1a1f2a', borderRadius: 6, padding: 8, marginTop: 6 },
  tipText: { color: SUBTEXT, fontSize: 12 },

  leakageHeader: { marginBottom: 10, paddingBottom: 10, borderBottomWidth: 1, borderBottomColor: BORDER },
  leakageTotal:  { color: RED, fontSize: 24, fontWeight: '800' },
  leakageRow:    { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 5 },
  leakageType:   { color: SUBTEXT, fontSize: 13, textTransform: 'capitalize' },
  leakageAmt:    { fontSize: 13, fontWeight: '600' },
  noLeakage:     { color: GREEN, textAlign: 'center', paddingVertical: 8 },
});
