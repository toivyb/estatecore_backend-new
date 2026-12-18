// mobile/screens/LoginScreen.js
// Wired to POST /auth/login → { token }

import React, { useEffect, useState } from 'react';
import {
  View, TextInput, TouchableOpacity,
  Text, StyleSheet, ActivityIndicator, Alert, KeyboardAvoidingView, Platform,
} from 'react-native';
import { authService } from '../api/AuthService';
import { EstateCoreMark, EstateCoreWordmark, estateCoreHeaderColors } from '../components/EstateCoreBrand';

export default function LoginScreen({ navigation }) {
  const [email, setEmail]       = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading]   = useState(false);
  const [googleId, setGoogleId] = useState(null);
  const [signupOpen, setSignupOpen] = useState(false);

  const goHome = (user) => navigation.replace(user.role === 'tenant' ? 'TenantHome' : user.role === 'maintenance' ? 'MyJobs' : 'Dashboard');

  // "Sign in with Google" (browser app only): shown when a Google client ID is saved in Server settings.
  useEffect(() => {
    let alive = true;
    authService.authConfig().then(c => {
      if (!alive || !c) return;
      if (c.signup_open) setSignupOpen(true);
      if (c.google_client_id && Platform.OS === 'web' && typeof document !== 'undefined') setGoogleId(c.google_client_id);
    }).catch(() => {});
    return () => { alive = false; };
  }, []);
  useEffect(() => {
    if (!googleId) return undefined;
    let alive = true;
    const onCredential = async (resp) => {
      setLoading(true);
      try { const { user } = await authService.loginWithGoogle(resp.credential); if (alive) goHome(user); }
      catch (err) { Alert.alert('Google sign-in', err.message); }
      finally { if (alive) setLoading(false); }
    };
    const draw = () => {
      const g = window.google && window.google.accounts && window.google.accounts.id;
      const box = document.getElementById('google-signin');
      if (!g || !box || !alive) return;
      g.initialize({ client_id: googleId, callback: onCredential, ux_mode: 'popup', auto_select: false });
      box.innerHTML = '';
      g.renderButton(box, { theme: 'outline', size: 'large', text: 'signin_with', shape: 'pill', width: 300 });
    };
    if (window.google && window.google.accounts) draw();
    else {
      let tag = document.getElementById('gsi-script');
      if (!tag) {
        tag = document.createElement('script');
        tag.id = 'gsi-script'; tag.src = 'https://accounts.google.com/gsi/client'; tag.async = true; tag.defer = true;
        document.head.appendChild(tag);
      }
      tag.addEventListener('load', draw);
    }
    return () => { alive = false; };
  }, [googleId]); // eslint-disable-line

  const handleLogin = async () => {
    if (!email.trim() || !password.trim()) {
      Alert.alert('Missing fields', 'Please enter your email and password.');
      return;
    }

    setLoading(true);
    try {
      const { user } = await authService.login(email.trim(), password);
      goHome(user);       // by role: tenants → their home, maintenance → their jobs, staff → dashboard
    } catch (err) {
      Alert.alert(
        'Login failed',
        err.message === 'SESSION_EXPIRED'
          ? 'Your session expired. Please log in again.'
          : err.message || 'Invalid email or password.',
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <KeyboardAvoidingView
      style={styles.container}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      <View style={styles.brandCard}>
        <EstateCoreMark size={54} />
        <View style={{ marginLeft: 12 }}>
          <EstateCoreWordmark titleSize={24} />
        </View>
      </View>

      <TextInput
        style={styles.input}
        placeholder="Email"
        placeholderTextColor="#94a3b8"
        keyboardType="email-address"
        autoCapitalize="none"
        autoCorrect={false}
        value={email}
        onChangeText={setEmail}
        editable={!loading}
      />

      <TextInput
        style={styles.input}
        placeholder="Password"
        placeholderTextColor="#94a3b8"
        secureTextEntry
        value={password}
        onChangeText={setPassword}
        editable={!loading}
        onSubmitEditing={handleLogin}
        returnKeyType="done"
      />

      <TouchableOpacity
        style={[styles.button, loading && styles.buttonDisabled]}
        onPress={handleLogin}
        disabled={loading}
        activeOpacity={0.85}
      >
        {loading
          ? <ActivityIndicator color="#fff" />
          : <Text style={styles.buttonText}>Sign In</Text>
        }
      </TouchableOpacity>

      {googleId ? (
        <View style={{ alignItems: 'center', marginTop: 18 }}>
          <Text style={{ color: '#64748b', fontSize: 13, marginBottom: 10 }}>or</Text>
          <View nativeID="google-signin" style={{ minHeight: 44 }} />
        </View>
      ) : null}

      <TouchableOpacity
        onPress={async () => {
          if (!email.trim()) return Alert.alert('Enter your email first', 'We will send a reset link to that address.');
          try {
            await authService.forgotPassword(email.trim());
            Alert.alert('Check your email', 'If that address has an account, a reset link is on its way.');
          } catch (err) {
            Alert.alert('Error', err.message);
          }
        }}
        style={{ marginTop: 16, alignItems: 'center' }}
      >
        <Text style={{ color: '#4f8ef7', fontSize: 14 }}>Forgot password?</Text>
      </TouchableOpacity>

      {signupOpen ? (
        <TouchableOpacity onPress={() => navigation.navigate('Signup')} style={{ marginTop: 22, alignItems: 'center' }}>
          <Text style={{ color: '#94a3b8', fontSize: 14 }}>New to EstateCore? <Text style={{ color: '#4f8ef7', fontWeight: '700' }}>Start a free trial</Text></Text>
        </TouchableOpacity>
      ) : null}
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    backgroundColor: '#0f1117',
    padding: 24,
  },
  brandCard: {
    flexDirection: 'row', alignItems: 'center',
    backgroundColor: estateCoreHeaderColors.BLACK,
    borderBottomWidth: 3, borderBottomColor: estateCoreHeaderColors.GOLD,
    borderRadius: 14, paddingHorizontal: 20, paddingVertical: 16,
    marginBottom: 36,
  },
  input: {
    width: '100%',
    backgroundColor: '#1a1d27',
    borderWidth: 1,
    borderColor: '#2e3450',
    borderRadius: 10,
    padding: 14,
    marginBottom: 14,
    color: '#e2e8f0',
    fontSize: 15,
  },
  button: {
    width: '100%',
    backgroundColor: '#4f8ef7',
    borderRadius: 10,
    padding: 15,
    alignItems: 'center',
    marginTop: 6,
  },
  buttonDisabled: {
    opacity: 0.6,
  },
  buttonText: {
    color: '#fff',
    fontSize: 16,
    fontWeight: '700',
  },
});
