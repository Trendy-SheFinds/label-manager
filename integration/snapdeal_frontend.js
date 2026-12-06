/* Adapt your existing form submit handlers: call this only when marketplace === 'snapdeal'.
   Do not remove the existing Amazon, Flipkart and Meesho branches. */
async function processSnapdeal(file, mode, size = '4x6') {
  if (!file) throw new Error('Please choose a PDF.');
  if (!['awb', 'crop'].includes(mode)) throw new Error('Invalid mode.');
  if (file.size > 30 * 1024 * 1024) throw new Error('PDF exceeds 30 MB.');
  const body = new FormData();
  body.append('file', file);
  body.append('mode', mode);
  body.append('size', size);
  const response = await fetch('/api/snapdeal/process', { method: 'POST', body });
  if (!response.ok) {
    let detail = 'Unable to process PDF.';
    try { detail = (await response.json()).error || detail; } catch (_) {}
    throw new Error(detail);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `Snapdeal_${mode}_labels.pdf`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
