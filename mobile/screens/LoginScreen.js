// mobile/screens/LoginScreen.js
// Wired to POST /auth/login → { token }

import React, { useState } from 'react';
import {
  View, Image, TextInput, TouchableOpacity,
  Text, StyleSheet, ActivityIndicator, Alert, KeyboardAvoidingView, Platform,
} from 'react-native';
import { authService } from '../api/AuthService';

export default function LoginScreen({ navigation }) {
  const [email, setEmail]       = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading]   = useState(false);

  const handleLogin = async () => {
    if (!email.trim() || !password.trim()) {
      Alert.alert('Missing fields', 'Please enter your email and password.');
      return;
    }

    setLoading(true);
    try {
      const { user } = await authService.login(email.trim(), password);
      // Navigate based on role
      // Backend roles: super_admin / property_manager / property_admin (staff) and tenant (resident portal)
      navigation.replace(user.role === 'tenant' ? 'TenantHome' : user.role === 'maintenance' ? 'MyJobs' : 'Dashboard');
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
      <Image
        source={require('../assets/logo.png')}
        style={styles.logo}
        resizeMode="contain"
      />

      <Text style={styles.title}>Estate Core</Text>
      <Text style={styles.subtitle}>Property Management</Text>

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
  logo: {
    width: 120,
    height: 60,
    marginBottom: 16,
  },
  title: {
    fontSize: 26,
    fontWeight: '700',
    color: '#e2e8f0',
    marginBottom: 4,
  },
  subtitle: {
    fontSize: 14,
    color: '#64748b',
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
