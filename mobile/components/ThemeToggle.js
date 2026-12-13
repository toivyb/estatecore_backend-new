import React from 'react';
import { Text, TouchableOpacity, Platform, Alert } from 'react-native';
import { currentMode, saveMode, isLight } from '../theme';

const NEXT = { dark: 'light', light: 'auto', auto: 'dark' };
const ICON = { dark: '🌙', light: '☀️', auto: '🌓' };

// Cycles dark → light → follow device. Styles are built at start-up, so the app reloads to apply it.
export default function ThemeToggle({ style }) {
  const mode = currentMode();
  const press = async () => {
    await saveMode(NEXT[mode]);
    if (Platform.OS === 'web' && typeof window !== 'undefined') window.location.reload();
    else Alert.alert('Theme saved', 'Close and reopen the app to switch to the new theme.');
  };
  return (
    <TouchableOpacity onPress={press} accessibilityLabel={`Theme: ${mode}. Tap to change`}>
      <Text style={[{ fontSize: 18, marginRight: 14 }, style]}>{ICON[mode]}</Text>
    </TouchableOpacity>
  );
}
