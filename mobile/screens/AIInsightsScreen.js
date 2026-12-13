/**
 * AIInsightsScreen.js
 * ------------------------------------------------------------------
 * Dashboard-level AI summary panel.
 *
 * Sections:
 *  1. Revenue Leakage banner
 *  2. At-Risk Tenants list (risk score cards)
 *  3. Properties Needing Attention (health grade cards)
 *
 * Also exposes drill-down:
 *  → TenantInsightScreen  (from at-risk row)
 *  → PropertyInsightScreen (from property row)
 */
import React, { useState, useEffect, useCallback } from 'react';
import { tc } from '../theme';
import {
  View, Text, ScrollView, TouchableOpacity,
  StyleSheet, ActivityIndicator, RefreshControl, Alert,
} from 'react-native';
import { aiService } from '../api/services';

const BG      = '#0f1117';
const SURFACE = '#13161f';
const BORDER  = '#1e2130';
const BLUE    = '#4f8ef7';
const GREEN   = '#34d399';
const RED     = '#f87171';
const AMBER   = '#f59e0b';
const MUTED   = '#6b7280';
const TEXT    = '#f1f5f9';
const SUBTEXT = '#94a3b8';

// ─── Score ring ───────────────────────────────────────────────────────────────
function ScoreBadge({ value, color, size = 44 }) {
  return (
    <View style={[styles.scoreBadge, {
      width: size, height: size, borderRadius: size / 2,
      borderColor: color || BLUE,
    }]}>
      <Text style={[styles.scoreBadgeText, { color: color || BLUE, fontSize: size * 0.32 }]}>
        {value}
      </Text>
    </View>
  );
}

// ─── Grade badge ─────────────────────────────────────────────────────────────
function GradeBadge({ grade, color }) {
  return (
    <View style={[styles.gradeBadge, { borderColor: color || BLUE }]}>
      <Text style={[styles.gradeText, { color: color || BLUE }]}>{grade}</Text>
    </View>
  );
}

// ─── Leakage banner ──────────────────────────────────────────────────────────
function LeakageBanner({ total, summary, items }) {
  const [expanded, setExpanded] = useState(false);
  const color = total > 500 ? RED : total > 200 ? AMBER : GREEN;
  return (
    <View style={[styles.card, { borderLeftWidth: 4, borderLeftColor: color }]}>
      <TouchableOpacity onPress={() => setExpanded(!expanded)} activeOpacity={0.8}>
        <View style={styles.row}>
          <View style={{ flex: 1 }}>
            <Text style={styles.cardLabel}>💸  Revenue Leakage</Text>
            <Text style={[styles.leakageAmount, { color }]}>
              ${total?.toLocaleString('en-US', { minimumFractionDigits: 2 })}
            </Text>
            <Text style={styles.subtext}>{summary}</Text>
          </View>
          <Text style={[styles.chevron, { color: MUTED }]}>{expanded ? '▲' : '▼'}</Text>
        </View>
      </TouchableOpacity>

      {expanded && items?.length > 0 && (
        <View style={styles.leakageItems}>
          {items.map((item, i) => (
            <View key={i} style={styles.leakageItem}>
              <Text style={styles.leakageType}>{item.type?.replace(/_/g, ' ')}</Text>
              <Text style={[styles.leakageItemAmt, { color: RED }]}>
                ${item.amount?.toFixed(2)}
              </Text>
            </View>
          ))}
        </View>
      )}
    </View>
  );
}

// ─── Tenant risk card ─────────────────────────────────────────────────────────
function TenantRiskCard({ item, onPress }) {
  return (
    <TouchableOpacity style={styles.listCard} onPress={() => onPress(item)} activeOpacity={0.8}>
      <View style={styles.row}>
        <View style={{ flex: 1 }}>
          <Text style={styles.name}>{item.name}</Text>
          <Text style={[styles.riskLabel, { color: item.color || RED }]}>{item.label}</Text>
        </View>
        <ScoreBadge value={item.risk} color={item.color} size={48} />
      </View>
    </TouchableOpacity>
  );
}

// ─── Property alert card ──────────────────────────────────────────────────────
function PropertyAlertCard({ item, onPress }) {
  return (
    <TouchableOpacity style={styles.listCard} onPress={() => onPress(item)} activeOpacity={0.8}>
      <View style={styles.row}>
        <View style={{ flex: 1 }}>
          <Text style={styles.name}>{item.name}</Text>
          {item.alerts?.map((a, i) => (
            <Text key={i} style={styles.alertText}>⚠️  {a}</Text>
          ))}
        </View>
        <GradeBadge grade={item.grade} color={item.color || RED} />
      </View>
    </TouchableOpacity>
  );
}

// ─── Main screen ──────────────────────────────────────────────────────────────
export default function AIInsightsScreen({ navigation }) {
  const [data,       setData]       = useState(null);
  const [loading,    setLoading]    = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error,      setError]      = useState(null);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setError(null);
    try {
      const res = await aiService.dashboard();
      setData(res.data || res);
    } catch (e) {
      const msg = e?.response?.data?.msg || e?.message || 'Failed to load AI insights';
      setError(msg);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const onRefresh = () => { setRefreshing(true); load(true); };

  const goTenantInsight  = (item) =>
    navigation.navigate('TenantInsight', { tenantId: item.tenant_id, name: item.name });
  const goPropertyInsight = (item) =>
    navigation.navigate('PropertyInsight', { propertyId: item.property_id, name: item.name });

  if (loading) {
    return (
      <View style={styles.center}>
        <ActivityIndicator color={BLUE} size="large" />
        <Text style={styles.loadingText}>Running AI analysis…</Text>
      </View>
    );
  }

  if (error) {
    return (
      <View style={styles.center}>
        <Text style={styles.errorIcon}>⚠️</Text>
        <Text style={styles.errorText}>{error}</Text>
        <TouchableOpacity style={styles.retryBtn} onPress={() => load()}>
          <Text style={styles.retryText}>Retry</Text>
        </TouchableOpacity>
      </View>
    );
  }

  return (
    <ScrollView
      style={styles.container}
      contentContainerStyle={{ paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={BLUE} />}
    >
      {/* Header */}
      <View style={styles.header}>
        <Text style={styles.headerTitle}>🤖  AI Insights</Text>
        <Text style={styles.headerSub}>Live analysis from your portfolio data</Text>
      </View>

      {/* Leakage Banner */}
      {data?.total_leakage !== undefined && (
        <LeakageBanner
          total={data.total_leakage}
          summary={data.leakage_summary}
          items={data.top_leakage_items}
        />
      )}

      {/* Tenants at Risk */}
      <Text style={styles.sectionTitle}>🚨  Tenants at Risk</Text>
      {data?.tenants_at_risk?.length > 0 ? (
        data.tenants_at_risk.map((t) => (
          <TenantRiskCard key={t.tenant_id} item={t} onPress={goTenantInsight} />
        ))
      ) : (
        <View style={styles.emptyCard}>
          <Text style={styles.emptyIcon}>✅</Text>
          <Text style={styles.emptyText}>No high-risk tenants detected</Text>
        </View>
      )}

      {/* Properties Needing Attention */}
      <Text style={styles.sectionTitle}>🏢  Properties Needing Attention</Text>
      {data?.properties_at_risk?.length > 0 ? (
        data.properties_at_risk.map((p) => (
          <PropertyAlertCard key={p.property_id} item={p} onPress={goPropertyInsight} />
        ))
      ) : (
        <View style={styles.emptyCard}>
          <Text style={styles.emptyIcon}>✅</Text>
          <Text style={styles.emptyText}>All properties are healthy</Text>
        </View>
      )}

      {/* Deep-dive CTAs */}
      <Text style={styles.sectionTitle}>🔍  Deep Dive</Text>
      <View style={styles.ctaRow}>
        <TouchableOpacity
          style={[styles.ctaBtn, { backgroundColor: tc('#1a1f35') }]}
          onPress={() => navigation.navigate('PropertyInsight', {})}
        >
          <Text style={styles.ctaIcon}>🏢</Text>
          <Text style={styles.ctaLabel}>Property{'\n'}Health</Text>
        </TouchableOpacity>

        <TouchableOpacity
          style={[styles.ctaBtn, { backgroundColor: tc('#1a2820') }]}
          onPress={() => navigation.navigate('TenantInsight', {})}
        >
          <Text style={styles.ctaIcon}>👤</Text>
          <Text style={styles.ctaLabel}>Tenant{'\n'}Scores</Text>
        </TouchableOpacity>

        <TouchableOpacity
          style={[styles.ctaBtn, { backgroundColor: tc('#2a1f1a') }]}
          onPress={() => navigation.navigate('LeakageScan', {})}
        >
          <Text style={styles.ctaIcon}>💸</Text>
          <Text style={styles.ctaLabel}>Leakage{'\n'}Scan</Text>
        </TouchableOpacity>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container:    { flex: 1, backgroundColor: BG },
  center:       { flex: 1, backgroundColor: BG, alignItems: 'center', justifyContent: 'center', padding: 24 },
  loadingText:  { color: SUBTEXT, marginTop: 12, fontSize: 14 },
  errorIcon:    { fontSize: 40, marginBottom: 12 },
  errorText:    { color: RED, textAlign: 'center', marginBottom: 16, fontSize: 14 },
  retryBtn:     { backgroundColor: BLUE, borderRadius: 8, paddingHorizontal: 24, paddingVertical: 10 },
  retryText:    { color: '#fff', fontWeight: '600' },

  header:       { padding: 20, paddingBottom: 8 },
  headerTitle:  { color: TEXT, fontSize: 22, fontWeight: '700' },
  headerSub:    { color: SUBTEXT, fontSize: 13, marginTop: 2 },

  sectionTitle: { color: SUBTEXT, fontSize: 12, fontWeight: '700', letterSpacing: 1,
                  textTransform: 'uppercase', marginLeft: 16, marginTop: 24, marginBottom: 8 },

  card: {
    backgroundColor: SURFACE, borderRadius: 12, marginHorizontal: 16, marginBottom: 10,
    padding: 16, borderWidth: 1, borderColor: BORDER,
  },
  listCard: {
    backgroundColor: SURFACE, borderRadius: 12, marginHorizontal: 16, marginBottom: 8,
    padding: 14, borderWidth: 1, borderColor: BORDER,
  },
  emptyCard: {
    backgroundColor: SURFACE, borderRadius: 12, marginHorizontal: 16, marginBottom: 8,
    padding: 20, borderWidth: 1, borderColor: BORDER, alignItems: 'center',
  },
  emptyIcon: { fontSize: 28, marginBottom: 6 },
  emptyText: { color: SUBTEXT, fontSize: 13 },

  row:     { flexDirection: 'row', alignItems: 'center' },
  chevron: { fontSize: 16, marginLeft: 8 },

  cardLabel:     { color: SUBTEXT, fontSize: 11, fontWeight: '600', textTransform: 'uppercase', marginBottom: 4 },
  leakageAmount: { fontSize: 26, fontWeight: '800', marginBottom: 4 },
  subtext:       { color: SUBTEXT, fontSize: 12 },

  leakageItems: { marginTop: 12, borderTopWidth: 1, borderTopColor: BORDER, paddingTop: 10 },
  leakageItem:  { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 4 },
  leakageType:  { color: SUBTEXT, fontSize: 13, textTransform: 'capitalize' },
  leakageItemAmt: { fontSize: 13, fontWeight: '600' },

  name:       { color: TEXT, fontSize: 15, fontWeight: '600', marginBottom: 2 },
  riskLabel:  { fontSize: 12, fontWeight: '600' },
  alertText:  { color: AMBER, fontSize: 12, marginTop: 2 },

  scoreBadge: {
    borderWidth: 2.5, alignItems: 'center', justifyContent: 'center',
  },
  scoreBadgeText: { fontWeight: '800' },

  gradeBadge: {
    width: 44, height: 44, borderRadius: 22, borderWidth: 2.5,
    alignItems: 'center', justifyContent: 'center',
  },
  gradeText: { fontSize: 18, fontWeight: '800' },

  ctaRow: { flexDirection: 'row', marginHorizontal: 16, gap: 8, marginTop: 4 },
  ctaBtn: {
    flex: 1, borderRadius: 12, padding: 16, alignItems: 'center',
    borderWidth: 1, borderColor: BORDER,
  },
  ctaIcon:  { fontSize: 24, marginBottom: 6 },
  ctaLabel: { color: TEXT, fontSize: 12, fontWeight: '600', textAlign: 'center' },
});
