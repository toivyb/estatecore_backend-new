// mobile/App.js — entry point
import React from 'react';
import { StatusBar, Alert, Platform } from 'react-native';
import AppNavigator from './navigation/AppNavigator';

// react-native-web's Alert.alert is a no-op; make errors visible in the browser build.
if (Platform.OS === 'web' && typeof window !== 'undefined') {
  Alert.alert = (title, message) => window.alert(message ? `${title}\n\n${message}` : title);
}

export default function App() {
  return (
    <>
      <StatusBar barStyle="light-content" backgroundColor="#0f1117" />
      <AppNavigator />
    </>
  );
}
