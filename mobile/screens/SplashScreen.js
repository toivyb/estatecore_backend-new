import React, { useEffect } from 'react';
import { View, Image, StyleSheet } from 'react-native';
import { authService } from '../api/AuthService';

// The address the app was opened with (read before navigation rewrites the URL).
const START = typeof window !== 'undefined' && window.location ? { path: window.location.pathname || '', search: window.location.search || '' } : { path: '', search: '' };

// Restores a saved session (refreshing silently if needed), then routes by role.
export default function SplashScreen({ navigation }) {
  useEffect(() => {
    let alive = true;
    (async () => {
      let target = 'Login';
      // Opened from a password-reset email: https://…/reset-password?token=…
      if (/\/reset-password\/?$/.test(START.path)) {
        const token = new URLSearchParams(START.search).get('token');
        START.path = '';                                   // only once
        if (token) { if (alive) navigation.replace('ResetPassword', { token }); return; }
      }
      try {
        if (await authService.isAuthenticated()) {
          const user = await authService.getUser();
          target = !user ? 'Login' : user.role === 'tenant' ? 'TenantHome' : user.role === 'maintenance' ? 'MyJobs' : 'Dashboard';
        }
      } catch { target = 'Login'; }
      if (alive) navigation.replace(target);
    })();
    return () => { alive = false; };
  }, [navigation]);

  return (
    <View style={styles.container}>
      <Image source={require('../assets/logo.png')} style={{ width: 200, height: 80 }} resizeMode="contain" />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, justifyContent: 'center', alignItems: 'center', backgroundColor: '#0f1117' },
});
