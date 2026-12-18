// Dark / light theme. Screens are written with the dark palette; in light mode every colour in a
// StyleSheet is remapped when the styles are created, so this module must load before any screen.
// Mode: 'dark' | 'light' | 'auto' (follow the device). Saved on the device; a change takes effect on reload.
import { StyleSheet, Platform, Appearance } from 'react-native';

const KEY = 'ec_theme_mode';
// Black + gold premium (header option C, Dec 18 2026): the body palette is warmed to match —
// ivory + cream + gold in light mode, charcoal + gold in dark. Blue accents become gold;
// green/red/amber stay semantic but muted so they sit with the gold.
const LIGHT = {
  '#0f1117': '#f6f1e6', '#13161f': '#fffdf6', '#1e2130': '#e4d6b8', '#e2e8f0': '#211b10', '#f1f5f9': '#211b10',
  '#94a3b8': '#6f6450', '#64748b': '#7d7159', '#475569': '#8a7c5f', '#2e3450': '#d8c69c', '#1a1d27': '#f1e8d3',
  '#1e3a5f': '#f3e3ba', '#1f3a6b': '#ecd9a8', '#cbd5e1': '#4a4232', '#93c5fd': '#8a6d1f', '#60a5fa': '#8a6d1f',
  '#4f8ef7': '#97771c', '#34d399': '#1e7a4f', '#f87171': '#b3372f', '#f59e0b': '#a86a08', '#a78bfa': '#7a5c14',
};
const DARK = {
  '#0f1117': '#0d0c0a', '#13161f': '#181510', '#1e2130': '#332c1e', '#e2e8f0': '#f0e9d8', '#f1f5f9': '#f7f2e4',
  '#94a3b8': '#b3a888', '#64748b': '#9a8f74', '#475569': '#7d735c', '#2e3450': '#4a3f28', '#1a1d27': '#211d15',
  '#1e3a5f': '#3a2f16', '#1f3a6b': '#463a1c', '#cbd5e1': '#d8cfb8', '#93c5fd': '#e3c566', '#60a5fa': '#e3c566',
  '#4f8ef7': '#c9a227', '#34d399': '#3fae7c', '#f87171': '#e0685f', '#f59e0b': '#d99a2b', '#a78bfa': '#c9a227',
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
  const table = light ? LIGHT : DARK;
  if (table[k]) return table[k];
  if (light) return lum(k) < 0.26 ? '#f3ecdc' : v;  // any other very dark tint (tile backgrounds) → warm pale tint
  return lum(k) < 0.26 ? '#211d15' : v;             // dark: stray navy tints → warm charcoal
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
// For colours written inline (not in a StyleSheet): remapped to the black/gold palette.
export const tc = (v) => mapColor(v);
