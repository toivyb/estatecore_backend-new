// Phone/tablet document chooser (PDF or image). The browser build uses pickFile.web.js instead.
export async function pickFile() {
  const DocumentPicker = require('expo-document-picker');
  const r = await DocumentPicker.getDocumentAsync({ type: ['application/pdf', 'image/*'], copyToCacheDirectory: true });
  if (r.canceled || !r.assets || !r.assets[0]) return null;
  const a = r.assets[0];
  return { uri: a.uri, name: a.name || 'lease.pdf', type: a.mimeType || 'application/pdf' };
}

export function appendFile(form, field, f) {
  form.append(field, { uri: f.uri, name: f.name, type: f.type });
}
