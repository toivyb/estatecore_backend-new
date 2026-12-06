// mobile/App.js — entry point
import React from 'react';
import { StatusBar } from 'react-native';
import AppNavigator from './navigation/AppNavigator';

export default function App() {
  return (
    <>
      <StatusBar barStyle="light-content" backgroundColor="#0f1117" />
      <AppNavigator />
    </>
  );
}
