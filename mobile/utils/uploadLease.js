import { leaseService } from '../api/services';
import { pickFile, appendFile } from './pickFile';

// Choose the signed lease (PDF or photo) and upload it. Returns the updated lease, or null if the user cancelled.
export async function pickAndUploadLease(leaseId) {
  const f = await pickFile();
  if (!f) return null;
  const form = new FormData();
  appendFile(form, 'file', f);
  return leaseService.uploadDocument(leaseId, form);
}
