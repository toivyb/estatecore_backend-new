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

// A yes/no question that resolves to true or false (browser build: window.confirm).
export function askYesNo(title, message, yesLabel = 'Yes', noLabel = 'No') {
  if (Platform.OS === 'web') {
    return Promise.resolve(typeof window !== 'undefined' && window.confirm(`${title}\n\n${message}\n\nOK = ${yesLabel}, Cancel = ${noLabel}`));
  }
  return new Promise(resolve => Alert.alert(title, message, [
    { text: noLabel, style: 'cancel', onPress: () => resolve(false) },
    { text: yesLabel, onPress: () => resolve(true) },
  ], { cancelable: true, onDismiss: () => resolve(false) }));
}
