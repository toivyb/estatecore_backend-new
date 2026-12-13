// Dark / light theme. Screens are written with the dark palette; in light mode every colour in a
// StyleSheet is remapped when the styles are created, so this module must load before any screen.
// Mode: 'dark' | 'light' | 'auto' (follow the device). Saved on the device; a change takes effect on reload.
import { StyleSheet, Platform, Appearance } from 'react-native';

const KEY = 'ec_theme_mode';
const LIGHT = {
  '#0f1117': '#f3f5f9', '#13161f': '#ffffff', '#1e2130': '#dfe3ec', '#e2e8f0': '#111827', '#f1f5f9': '#111827',
  '#94a3b8': '#475569', '#475569': '#6b7280', '#2e3450': '#cbd5e1', '#1a1d27': '#eef1f6', '#1e3a5f': '#dbeafe',
  '#1f3a6b': '#bfdbfe', '#cbd5e1': '#334155', '#93c5fd': '#1d4ed8',
};
let mode = 'auto';
let light = false;

export function currentMode() { return mode; }
export function isLight() { return light; }

function lum(hex) {
  const n = parseInt(hex.slice(1), 16);
  return (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255;
}
function mapColor(v) {
  if (typeof v !== 'string' || !/^#[0-9a-fA-F]{6}$/.test(v)) return v;
  const k = v.toLowerCase();
  if (LIGHT[k]) return LIGHT[k];
  return lum(k) < 0.26 ? '#e9edf5' : v;     // any other very dark tint (tile backgrounds) → pale tint
}
function remap(style) {
  const out = {};
  for (const [k, v] of Object.entries(style)) out[k] = /olor$/.test(k) ? mapColor(v) : v;
  return out;
}

let patched = false;
function patch() {
  if (patched) return; patched = true;
  const orig = StyleSheet.create.bind(StyleSheet);
  StyleSheet.create = (styles) => {
    if (!light) return orig(styles);
    const m = {};
    for (const [name, st] of Object.entries(styles)) m[name] = remap(st);
    return orig(m);
  };
}

function readSync() {
  try { return Platform.OS === 'web' && typeof localStorage !== 'undefined' ? localStorage.getItem(KEY) : null; } catch { return null; }
}
function apply(m) {
  mode = ['dark', 'light', 'auto'].includes(m) ? m : 'auto';
  light = mode === 'light' || (mode === 'auto' && Appearance.getColorScheme() === 'light');
  patch();
}

// Web reads the saved mode synchronously; native loads it before the screens are required (see App.js).
apply(readSync());

export async function loadSavedTheme() {
  if (Platform.OS === 'web') return;
  try {
    const AsyncStorage = require('@react-native-async-storage/async-storage').default;
    apply(await AsyncStorage.getItem(KEY));
  } catch { /* keep default */ }
}

export async function saveMode(m) {
  try {
    if (Platform.OS === 'web') localStorage.setItem(KEY, m);
    else await require('@react-native-async-storage/async-storage').default.setItem(KEY, m);
  } catch { /* ignore */ }
  mode = m;
}
// For colours written inline (not in a StyleSheet): remapped only in light mode.
export const tc = (v) => (light ? mapColor(v) : v);
