// mobile/App.js — entry point
import React, { useEffect, useState } from 'react';
import { StatusBar, Alert, Platform } from 'react-native';
import { loadSavedTheme, isLight } from './theme';

// react-native-web's Alert.alert is a no-op; make errors visible in the browser build.
if (Platform.OS === 'web' && typeof window !== 'undefined') {
  Alert.alert = (title, message) => window.alert(message ? `${title}\n\n${message}` : title);
}

let Navigator = null;

export default function App() {
  const [ready, setReady] = useState(Platform.OS === 'web');
  useEffect(() => {
    if (ready) return;
    // The saved theme must be applied before any screen's styles are created, so screens load after it.
    loadSavedTheme().finally(() => setReady(true));
  }, [ready]);
  if (!ready) return null;
  if (!Navigator) Navigator = require('./navigation/AppNavigator').default;
  return (
    <>
      <StatusBar barStyle={isLight() ? 'dark-content' : 'light-content'} backgroundColor={isLight() ? '#f3f5f9' : '#0f1117'} />
      <Navigator />
    </>
  );
}
