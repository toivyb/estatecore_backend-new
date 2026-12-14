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
      let params;
      // The confirmation link from the sign-up email: https://…/verify-email?token=…
      if (/\/verify-email\/?$/.test(START.path)) {
        const token = new URLSearchParams(START.search).get('token');
        START.path = '';
        let msg;
        try { msg = (await authService.verifyEmail(token || '')).message; } catch (e) { msg = e.message; }
        if (typeof window !== 'undefined' && window.alert) window.alert(msg);
      }
      // A link to the sign-up page (e.g. from the website): https://…/signup
      if (/\/signup\/?$/.test(START.path)) {
        START.path = '';
        if (!(await authService.isAuthenticated().catch(() => false))) { if (alive) navigation.replace('Signup'); return; }
      }
      try {
        if (await authService.isAuthenticated()) {
          const user = await authService.getUser();
          target = !user ? 'Login' : user.role === 'tenant' ? 'TenantHome' : user.role === 'maintenance' ? 'MyJobs' : 'Dashboard';
          // Back from Stripe after adding a card for the EstateCore plan
          if (user && user.role === 'super_admin' && /^\/plan\/?$/.test(START.path)) { target = 'Plan'; params = {}; START.path = ''; }
          // Back from Stripe's account setup: show where it stands
          if (user && /^\/connect\/(return|refresh)\/?$/.test(START.path)) {
            const cid = new URLSearchParams(START.search).get('client');
            if (user.role === 'platform_admin' && cid) { target = 'ClientDetail'; params = { id: Number(cid) }; }
            else if (user.role === 'super_admin' || user.role === 'platform_admin') target = 'Settings';
            START.path = '';
          }
        }
      } catch { target = 'Login'; }
      if (alive) {
        if (params) { navigation.replace('Dashboard'); navigation.navigate(target, params); }
        else if (target === 'Settings') { navigation.replace('Dashboard'); navigation.navigate('Settings'); }
        else navigation.replace(target);
      }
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
