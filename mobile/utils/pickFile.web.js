// Browser file chooser (PDF or image by default; pickFile({ csv: true }) for a .csv). Call it straight from a tap/click.
export function pickFile(opts = {}) {
  return new Promise((resolve) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = opts.csv ? '.csv,text/csv' : 'application/pdf,image/*';
    input.onchange = () => resolve(input.files && input.files[0] ? { file: input.files[0], name: input.files[0].name } : null);
    input.oncancel = () => resolve(null);
    input.click();
  });
}

export function appendFile(form, field, f) {
  form.append(field, f.file, f.name);
}
