/**
 * BroadcastScreen (Admin only)
 * Compose and send bulk messages to all tenants or a specific property's tenants.
 */
import React, { useState, useEffect } from 'react';
import {
  View, Text, StyleSheet, TextInput, TouchableOpacity,
  ScrollView, KeyboardAvoidingView, Platform, Alert, FlatList,
} from 'react-native';
import { notificationService, propertyService } from '../api/services';
import { authService } from '../api/AuthService';

const TYPE_OPTIONS = ['announcement', 'maintenance', 'info'];

export default function BroadcastScreen({ route, navigation }) {
  const params = (route && route.params) || {};
  const clientId = params.clientId || null;
  const [role, setRole] = useState(null);
  const [lastResult, setLastResult] = useState(null);
  const [title,      setTitle]      = useState('');
  const [body,       setBody]       = useState('');
  const [type,       setType]       = useState('announcement');
  const [propertyId, setPropertyId] = useState(null);
  const [properties, setProperties] = useState([]);
  const [history,    setHistory]    = useState([]);
  const [sending,    setSending]    = useState(false);
  const [tab,        setTab]        = useState('compose'); // 'compose' | 'history'

  useEffect(() => {
    if (params.properties) setProperties(params.properties);
    else propertyService.getAll().then(setProperties).catch(console.error);
    authService.getUser().then(u => setRole(u && u.role)).catch(() => {});
    if (params.clientName && navigation) navigation.setOptions({ title: `Message ${params.clientName}` });
    loadHistory();
  }, []); // eslint-disable-line

  const loadHistory = async () => {
    try {
      const msgs = await notificationService.getBroadcasts();
      setHistory(msgs);
    } catch (e) { console.error(e); }
  };

  const send = async () => {
    if (!title.trim() || !body.trim()) {
      Alert.alert('Required', 'Title and message are required.');
      return;
    }
    setSending(true);
    try {
      const res = await notificationService.broadcast({
        title: title.trim(),
        body:  body.trim(),
        type,
        property_id: propertyId || undefined,
        client_id: clientId || undefined,
      });
      setLastResult(res);
      Alert.alert(res.recipients ? 'Message sent' : 'Not sent', res.msg);
      if (res.recipients) { setTitle(''); setBody(''); }
      loadHistory();
    } catch (e) {
      Alert.alert('Error', e.message || 'Failed to send broadcast');
    } finally {
      setSending(false);
    }
  };

  return (
    <View style={styles.container}>
      {/* Tab bar */}
      <View style={styles.tabs}>
        {['compose', 'history'].map(t => (
          <TouchableOpacity
            key={t}
            style={[styles.tab, tab === t && styles.tabActive]}
            onPress={() => setTab(t)}
          >
            <Text style={[styles.tabText, tab === t && styles.tabTextActive]}>
              {t === 'compose' ? '✍️ Compose' : '📋 History'}
            </Text>
          </TouchableOpacity>
        ))}
      </View>

      {tab === 'compose' ? (
        <KeyboardAvoidingView
          behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
          style={{ flex: 1 }}
        >
          <ScrollView contentContainerStyle={styles.form}>
            <Text style={styles.label}>Recipients</Text>
            <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.propRow}>
              <TouchableOpacity
                style={[styles.propChip, !propertyId && styles.propChipActive]}
                onPress={() => setPropertyId(null)}
              >
                <Text style={[styles.propChipText, !propertyId && styles.propChipTextActive]}>
                  {params.clientName ? `All tenants of ${params.clientName}` : 'All tenants'}
                </Text>
              </TouchableOpacity>
              {properties.map(p => (
                <TouchableOpacity
                  key={p.id}
                  style={[styles.propChip, propertyId === p.id && styles.propChipActive]}
                  onPress={() => setPropertyId(p.id)}
                >
                  <Text style={[styles.propChipText, propertyId === p.id && styles.propChipTextActive]}>
                    {p.name}
                  </Text>
                </TouchableOpacity>
              ))}
            </ScrollView>

            {role === 'platform_admin' && !clientId ? (
              <Text style={styles.note}>This reaches tenants of EVERY client. To message one client, open that client and tap "Message tenants".</Text>
            ) : null}
            <Text style={styles.note}>Tenants see it in the app. It is also emailed (and sent by WhatsApp to tenants with a mobile number) when those are set up in Settings.</Text>

            <Text style={styles.label}>Type</Text>
            <View style={styles.typeRow}>
              {TYPE_OPTIONS.map(t => (
                <TouchableOpacity
                  key={t}
                  style={[styles.typeChip, type === t && styles.typeChipActive]}
                  onPress={() => setType(t)}
                >
                  <Text style={[styles.typeChipText, type === t && styles.typeChipTextActive]}>
                    {t}
                  </Text>
                </TouchableOpacity>
              ))}
            </View>

            <Text style={styles.label}>Subject</Text>
            <TextInput
              style={styles.input}
              placeholder="e.g. Scheduled Water Outage"
              placeholderTextColor="#475569"
              value={title}
              onChangeText={setTitle}
            />

            <Text style={styles.label}>Message</Text>
            <TextInput
              style={[styles.input, styles.textarea]}
              placeholder="Write your message here…"
              placeholderTextColor="#475569"
              value={body}
              onChangeText={setBody}
              multiline
              numberOfLines={6}
              textAlignVertical="top"
            />

            <TouchableOpacity
              style={[styles.sendBtn, sending && styles.sendBtnDisabled]}
              onPress={send}
              disabled={sending}
            >
              <Text style={styles.sendBtnText}>
                {sending ? 'Sending…' : '📤 Send'}
              </Text>
            </TouchableOpacity>
            {lastResult ? (
              <View style={styles.result}>
                <Text style={styles.resultText}>{lastResult.msg}</Text>
              </View>
            ) : null}
          </ScrollView>
        </KeyboardAvoidingView>
      ) : (
        <FlatList
          data={history}
          keyExtractor={i => String(i.id)}
          contentContainerStyle={{ padding: 16 }}
          ListEmptyComponent={
            <Text style={styles.empty}>No broadcasts sent yet</Text>
          }
          renderItem={({ item }) => (
            <View style={styles.histCard}>
              <View style={styles.histTop}>
                <Text style={styles.histTitle}>{item.title}</Text>
                <Text style={styles.histBadge}>{item.type}</Text>
              </View>
              <Text style={styles.histBody}>{item.body}</Text>
              <Text style={styles.histMeta}>
                {item.recipient_count} recipient{item.recipient_count !== 1 ? 's' : ''} •{' '}
                {new Date(item.sent_at).toLocaleDateString()}
              </Text>
            </View>
          )}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container:          { flex: 1, backgroundColor: '#0f1117' },
  tabs:               { flexDirection: 'row', backgroundColor: '#13161f',
                        borderBottomWidth: 1, borderBottomColor: '#1e2130' },
  tab:                { flex: 1, paddingVertical: 14, alignItems: 'center' },
  tabActive:          { borderBottomWidth: 2, borderBottomColor: '#4f8ef7' },
  tabText:            { color: '#475569', fontSize: 14 },
  tabTextActive:      { color: '#4f8ef7', fontWeight: '600' },
  form:               { padding: 20, paddingBottom: 60 },
  label:              { color: '#94a3b8', fontSize: 12, fontWeight: '600',
                        marginBottom: 8, marginTop: 16, textTransform: 'uppercase' },
  propRow:            { flexDirection: 'row', marginBottom: 4 },
  propChip:           { backgroundColor: '#1e2130', borderRadius: 20, paddingHorizontal: 14,
                        paddingVertical: 7, marginRight: 8 },
  propChipActive:     { backgroundColor: '#4f8ef7' },
  propChipText:       { color: '#94a3b8', fontSize: 13 },
  propChipTextActive: { color: '#fff', fontWeight: '600' },
  typeRow:            { flexDirection: 'row', marginBottom: 4 },
  typeChip:           { backgroundColor: '#1e2130', borderRadius: 8, paddingHorizontal: 14,
                        paddingVertical: 7, marginRight: 8 },
  typeChipActive:     { backgroundColor: '#1e3a5f' },
  typeChipText:       { color: '#94a3b8', fontSize: 13 },
  typeChipTextActive: { color: '#4f8ef7', fontWeight: '600' },
  input:              { backgroundColor: '#13161f', borderWidth: 1, borderColor: '#1e2130',
                        borderRadius: 10, padding: 14, color: '#e2e8f0',
                        fontSize: 15, marginBottom: 4 },
  textarea:           { height: 140 },
  sendBtn:            { backgroundColor: '#4f8ef7', borderRadius: 12, paddingVertical: 16,
                        alignItems: 'center', marginTop: 24 },
  sendBtnDisabled:    { opacity: 0.5 },
  sendBtnText:        { color: '#fff', fontSize: 16, fontWeight: '700' },
  histCard:           { backgroundColor: '#13161f', borderRadius: 12,
                        padding: 16, marginBottom: 10 },
  histTop:            { flexDirection: 'row', justifyContent: 'space-between',
                        alignItems: 'center', marginBottom: 6 },
  histTitle:          { color: '#e2e8f0', fontSize: 15, fontWeight: '600', flex: 1 },
  histBadge:          { backgroundColor: '#1e2130', borderRadius: 6, paddingHorizontal: 8,
                        paddingVertical: 3, marginLeft: 8 },
  histBody:           { color: '#94a3b8', fontSize: 13, lineHeight: 18, marginBottom: 8 },
  histMeta:           { color: '#475569', fontSize: 11 },
  empty:              { color: '#475569', textAlign: 'center', paddingTop: 60 },
  note:               { color: '#64748b', fontSize: 12, marginTop: 10, lineHeight: 17 },
  result:             { backgroundColor: '#13161f', borderRadius: 10, padding: 14, marginTop: 16,
                        borderWidth: 1, borderColor: '#1e2130' },
  resultText:         { color: '#cbd5e1', fontSize: 13, lineHeight: 19 },
});
