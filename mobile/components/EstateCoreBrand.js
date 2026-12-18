import React from 'react';
import { View, Text, StyleSheet } from 'react-native';

// EstateCore header C (Toivy pick, Dec 18 2026): black + gold premium.
// Colours are rgb() on purpose: theme.js remaps dark hex colours to pale tints
// in light mode, and this header must stay black/gold in both themes.
const BLACK = 'rgb(10, 10, 10)';
const GOLD = 'rgb(201, 162, 39)';
const GOLD_SOFT = 'rgb(176, 161, 124)';
const CREAM = 'rgb(232, 226, 208)';
const WHITE = 'rgb(255, 255, 255)';

export function EstateCoreMark({ size = 42 }) {
  const inner = Math.round(size * 0.72);
  return (
    <View style={{ width: size, height: size, alignItems: 'center', justifyContent: 'center' }}>
      <View
        style={{
          width: inner, height: inner,
          borderWidth: 2, borderColor: GOLD,
          transform: [{ rotate: '45deg' }],
          alignItems: 'center', justifyContent: 'center',
        }}
      >
        <View style={{ transform: [{ rotate: '-45deg' }], flexDirection: 'row', alignItems: 'flex-end', gap: 3 }}>
          <View style={{ width: 5, height: Math.round(size * 0.30), backgroundColor: GOLD }} />
          <View style={{ width: 5, height: Math.round(size * 0.42), backgroundColor: GOLD }} />
        </View>
      </View>
    </View>
  );
}

export function EstateCoreWordmark({ titleSize = 20 }) {
  return (
    <View>
      <Text numberOfLines={1} style={{ fontSize: titleSize, fontWeight: '800', letterSpacing: 0.5 }}>
        <Text style={{ color: WHITE }}>ESTATE </Text>
        <Text style={{ color: GOLD }}>CORE</Text>
      </Text>
      <Text
        numberOfLines={1}
        style={{ color: GOLD_SOFT, fontSize: Math.max(8, Math.round(titleSize * 0.42)), fontWeight: '700', letterSpacing: 1.6, marginTop: 2 }}
      >
        PROPERTY MANAGEMENT
      </Text>
    </View>
  );
}

// Full dashboard header bar: brand left, caller-supplied actions right.
export default function EstateCoreHeader({ children }) {
  return (
    <View style={styles.header}>
      <View style={styles.brand}>
        <EstateCoreMark size={38} />
        <View style={{ marginLeft: 10 }}>
          <EstateCoreWordmark titleSize={18} />
        </View>
      </View>
      <View style={styles.actions}>{children}</View>
    </View>
  );
}

const styles = StyleSheet.create({
  header: {
    flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center',
    paddingHorizontal: 16, paddingTop: 52, paddingBottom: 14,
    backgroundColor: BLACK, borderBottomWidth: 3, borderBottomColor: GOLD,
  },
  brand: { flexDirection: 'row', alignItems: 'center', flexShrink: 1 },
  actions: { flexDirection: 'row', alignItems: 'center', marginLeft: 8 },
});

export const estateCoreHeaderColors = { BLACK, GOLD, GOLD_SOFT, CREAM, WHITE };
