// Phone/tablet document chooser (PDF or image by default). The browser build uses pickFile.web.js instead.
// pickFile({ csv: true }) chooses a spreadsheet export (.csv) instead.
export async function pickFile(opts = {}) {
  const DocumentPicker = require('expo-document-picker');
  const type = opts.csv ? ['text/csv', 'text/comma-separated-values', 'application/vnd.ms-excel', 'text/plain'] : ['application/pdf', 'image/*'];
  const r = await DocumentPicker.getDocumentAsync({ type, copyToCacheDirectory: true });
  if (r.canceled || !r.assets || !r.assets[0]) return null;
  const a = r.assets[0];
  return { uri: a.uri, name: a.name || (opts.csv ? 'import.csv' : 'lease.pdf'), type: a.mimeType || (opts.csv ? 'text/csv' : 'application/pdf') };
}

export function appendFile(form, field, f) {
  form.append(field, { uri: f.uri, name: f.name, type: f.type });
}
