import React, { useState, useEffect } from 'react';
import { Modal, View, Text, TextInput, TouchableOpacity, StyleSheet, ActivityIndicator, Alert, KeyboardAvoidingView, Platform, ScrollView } from 'react-native';

// fields: [{ key, label, placeholder?, secure?, keyboard?, required? }]
// onSubmit(values) -> Promise; the modal closes on success and shows the error otherwise.
export default function FormModal({ visible, title, fields, submitLabel = 'Save', onSubmit, onClose, initialValues }) {
  const [values, setValues] = useState({});
  useEffect(() => { if (visible) setValues(initialValues || {}); }, [visible]); // eslint-disable-line
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const fieldList = typeof fields === 'function' ? fields(values) : fields;
  const close = () => { setValues({}); setError(''); onClose(); };

  const submit = async () => {
    const missing = fieldList.find(f => f.required && !String(values[f.key] || '').trim());
    if (missing) { setError(`${missing.label} is required`); return; }
    setBusy(true); setError('');
    try {
      await onSubmit(values);
      setValues({}); onClose();
    } catch (e) {
      setError(e.message || 'Something went wrong');
    } finally { setBusy(false); }
  };

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={close}>
      <KeyboardAvoidingView style={s.overlay} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <View style={s.card}>
          <Text style={s.title}>{title}</Text>
          <ScrollView style={{ flexGrow: 0 }} keyboardShouldPersistTaps="handled" nestedScrollEnabled>
          {fieldList.map(f => (
            <View key={f.key} style={{ marginBottom: 12 }}>
              <Text style={s.label}>{f.label}{f.required ? ' *' : ''}</Text>
              {f.type === 'custom' ? f.render(values[f.key], (v) => setValues(prev => ({ ...prev, [f.key]: v }))) : (
              <TextInput
                style={s.input}
                value={values[f.key] || ''}
                onChangeText={t => setValues(v => ({ ...v, [f.key]: t }))}
                placeholder={f.placeholder || ''}
                placeholderTextColor="#475569"
                secureTextEntry={!!f.secure}
                keyboardType={f.keyboard || 'default'}
                autoCapitalize={f.keyboard === 'email-address' || f.secure ? 'none' : 'sentences'}
              />)}
            </View>
          ))}
          </ScrollView>
          {error ? <Text style={s.error}>{error}</Text> : null}
          <View style={s.row}>
            <TouchableOpacity style={[s.btn, s.cancel]} onPress={close} disabled={busy}><Text style={s.cancelText}>Cancel</Text></TouchableOpacity>
            <TouchableOpacity style={[s.btn, s.save]} onPress={submit} disabled={busy}>
              {busy ? <ActivityIndicator color="#fff" /> : <Text style={s.saveText}>{submitLabel}</Text>}
            </TouchableOpacity>
          </View>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const s = StyleSheet.create({
  overlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.65)', justifyContent: 'center', padding: 20 },
  card: { backgroundColor: '#13161f', borderRadius: 14, padding: 20, borderWidth: 1, borderColor: '#2e3450', maxWidth: 480, width: '100%', alignSelf: 'center', maxHeight: '92%' },
  title: { color: '#e2e8f0', fontSize: 18, fontWeight: '700', marginBottom: 16 },
  label: { color: '#94a3b8', fontSize: 12, marginBottom: 6 },
  input: { backgroundColor: '#1a1d27', borderRadius: 10, paddingHorizontal: 14, paddingVertical: 10, color: '#e2e8f0', fontSize: 15, borderWidth: 1, borderColor: '#2e3450' },
  error: { color: '#f87171', marginBottom: 10, fontSize: 13 },
  row: { flexDirection: 'row', gap: 10, marginTop: 4 },
  btn: { flex: 1, borderRadius: 10, paddingVertical: 12, alignItems: 'center' },
  cancel: { backgroundColor: '#1a1d27', borderWidth: 1, borderColor: '#2e3450' },
  cancelText: { color: '#94a3b8', fontWeight: '600' },
  save: { backgroundColor: '#4f8ef7' },
  saveText: { color: '#fff', fontWeight: '700' },
});
