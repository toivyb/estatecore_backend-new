// mobile/screens/AssistantScreen.js — ask EstateCore, role-scoped answers from live data.
import React, { useEffect, useRef, useState } from 'react';
import {
  View, Text, StyleSheet, ScrollView, TouchableOpacity, TextInput,
  ActivityIndicator, KeyboardAvoidingView, Platform,
} from 'react-native';
import { assistantService } from '../api/services';
import { isLight } from '../theme';

const C = () => isLight()
  ? { bg: 'rgb(242,242,240)', card: 'rgb(255,255,255)', text: 'rgb(17,17,17)', sub: 'rgb(95,95,95)', border: 'rgb(228,228,224)' }
  : { bg: 'rgb(13,12,10)', card: 'rgb(28,25,20)', text: 'rgb(247,242,228)', sub: 'rgb(190,178,150)', border: 'rgb(58,50,36)' };
const GOLD = 'rgb(201,162,39)';
const BLACK = 'rgb(10,10,10)';

export default function AssistantScreen({ navigation, route }) {
  const c = C();
  const [msgs, setMsgs] = useState([
    { from: 'bot', text: 'Hi — ask me about your EstateCore data. I only see what your login can see.' },
  ]);
  const [suggestions, setSuggestions] = useState(route?.params?.suggestions || []);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const scrollRef = useRef(null);

  useEffect(() => {
    assistantService.suggestions()
      .then(r => setSuggestions(r.suggestions || []))
      .catch(() => {});
  }, []);

  const send = async (raw) => {
    const question = (raw ?? input).trim();
    if (!question || busy) return;
    setInput('');
    setMsgs(m => [...m, { from: 'me', text: question }]);
    setBusy(true);
    try {
      const r = await assistantService.ask(question);
      setMsgs(m => [...m, { from: 'bot', text: r.answer }]);
      if (r.suggestions?.length) setSuggestions(r.suggestions);
    } catch (e) {
      setMsgs(m => [...m, { from: 'bot', text: `Sorry — ${e.message || 'that did not work. Try again.'}` }]);
    } finally {
      setBusy(false);
      setTimeout(() => scrollRef.current?.scrollToEnd({ animated: true }), 80);
    }
  };

  return (
    <KeyboardAvoidingView style={[styles.container, { backgroundColor: c.bg }]}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <View style={styles.header}>
        <TouchableOpacity onPress={() => navigation.goBack()} style={styles.backBtn}>
          <Text style={styles.backText}>‹</Text>
        </TouchableOpacity>
        <View style={styles.avatar}><Text style={styles.avatarText}>✦</Text></View>
        <View style={{ flex: 1 }}>
          <Text style={styles.headerTitle}>Ask EstateCore</Text>
          <Text style={styles.headerSub}>Answers from your live data · only your access</Text>
        </View>
      </View>

      <ScrollView ref={scrollRef} contentContainerStyle={styles.scroll}
        onContentSizeChange={() => scrollRef.current?.scrollToEnd({ animated: true })}>
        {msgs.map((m, i) => (
          <View key={i} style={[styles.bubble,
            m.from === 'me' ? styles.me : [styles.bot, { backgroundColor: c.card, borderColor: c.border }]]}>
            <Text style={[styles.bubbleText, { color: m.from === 'me' ? 'rgb(255,255,255)' : c.text }]}>
              {m.text}
            </Text>
          </View>
        ))}
        {busy ? <ActivityIndicator color={GOLD} style={{ alignSelf: 'flex-start', margin: 8 }} /> : null}
      </ScrollView>

      <View style={styles.chips}>
        {suggestions.map(s => (
          <TouchableOpacity key={s} style={[styles.chip, { backgroundColor: c.card, borderColor: c.border }]}
            onPress={() => send(s)} activeOpacity={0.8}>
            <Text style={[styles.chipText, { color: c.text }]}>{s}</Text>
          </TouchableOpacity>
        ))}
      </View>

      <View style={[styles.inputRow, { backgroundColor: c.card, borderTopColor: c.border }]}>
        <TextInput
          style={[styles.input, { color: c.text }]}
          value={input}
          onChangeText={setInput}
          placeholder="Type your question…"
          placeholderTextColor={c.sub}
          returnKeyType="send"
          onSubmitEditing={() => send()}
          multiline={false}
        />
        <TouchableOpacity style={[styles.sendBtn, (!input.trim() || busy) && { opacity: 0.45 }]}
          onPress={() => send()} activeOpacity={0.85}>
          <Text style={styles.sendText}>↑</Text>
        </TouchableOpacity>
      </View>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  header: {
    backgroundColor: BLACK, flexDirection: 'row', alignItems: 'center',
    paddingHorizontal: 14, paddingTop: 44, paddingBottom: 14, gap: 10,
    borderBottomWidth: 2, borderBottomColor: GOLD,
  },
  backBtn: { paddingHorizontal: 4 },
  backText: { color: 'rgb(255,255,255)', fontSize: 30, lineHeight: 30 },
  avatar: {
    width: 42, height: 42, borderRadius: 21, backgroundColor: GOLD,
    alignItems: 'center', justifyContent: 'center',
  },
  avatarText: { color: BLACK, fontSize: 20, fontWeight: '800' },
  headerTitle: { color: 'rgb(255,255,255)', fontSize: 18, fontWeight: '800' },
  headerSub: { color: 'rgb(210,190,140)', fontSize: 12, marginTop: 2 },
  scroll: { padding: 16, paddingBottom: 8 },
  bubble: { maxWidth: '88%', borderRadius: 18, paddingHorizontal: 14, paddingVertical: 11, marginBottom: 10 },
  me: { alignSelf: 'flex-end', backgroundColor: BLACK, borderBottomRightRadius: 5 },
  bot: { alignSelf: 'flex-start', borderWidth: 1, borderBottomLeftRadius: 5 },
  bubbleText: { fontSize: 15, lineHeight: 21 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, paddingHorizontal: 14, paddingBottom: 10 },
  chip: { borderWidth: 1, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 7 },
  chipText: { fontSize: 13, fontWeight: '600' },
  inputRow: {
    flexDirection: 'row', alignItems: 'center', gap: 10,
    paddingHorizontal: 14, paddingVertical: 10, borderTopWidth: 1,
  },
  input: { flex: 1, fontSize: 16, paddingVertical: 10 },
  sendBtn: {
    width: 44, height: 44, borderRadius: 22, backgroundColor: GOLD,
    alignItems: 'center', justifyContent: 'center',
  },
  sendText: { color: BLACK, fontSize: 22, fontWeight: '800' },
});
