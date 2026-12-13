import { Alert, Platform } from 'react-native';

// Works on phone (native dialog) and in the browser build (window.confirm).
export function confirmAction(title, message, onConfirm, confirmLabel = 'Delete') {
  if (Platform.OS === 'web') {
    if (typeof window !== 'undefined' && window.confirm(`${title}\n\n${message}`)) onConfirm();
    return;
  }
  Alert.alert(title, message, [
    { text: 'Cancel', style: 'cancel' },
    { text: confirmLabel, style: 'destructive', onPress: onConfirm },
  ]);
}
