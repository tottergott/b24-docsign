function toDocgenProxyPath(rawUrl) {
  if (!rawUrl) return '';
  try {
    const parsed = new URL(rawUrl, window.location.origin);
    if (parsed.pathname.startsWith('/docgen/')) {
      return `${parsed.pathname}${parsed.search}`;
    }
    return `/docgen${parsed.pathname}${parsed.search}`;
  } catch {
    return rawUrl.startsWith('/') ? `/docgen${rawUrl}` : `/docgen/${rawUrl}`;
  }
}

async function extractErrorMessage(resp, fallback) {
  try {
    const data = await resp.json();
    if (typeof data?.detail === 'string' && data.detail.trim()) {
      return data.detail;
    }
    if (Array.isArray(data?.detail) && data.detail.length > 0) {
      return data.detail
        .map((item) => {
          const field = Array.isArray(item?.loc) ? item.loc[item.loc.length - 1] : '';
          const msg = item?.msg || 'некорректное значение';
          return field ? `${field}: ${msg}` : msg;
        })
        .join('; ');
    }
  } catch {
  }
  return fallback;
}

export async function generateDocuments(payload) {
  const uploadedFiles = payload.files || [];
  const validatedFiles = [];

  for (const file of uploadedFiles) {
    const fd = new FormData();
    fd.append('file', file);
    const resp = await fetch('/api/validate-file', {
      method: 'POST',
      body: fd,
    });
    if (!resp.ok) {
      const msg = await extractErrorMessage(resp, 'файл не прошёл серверную проверку');
      throw new Error(`Файл "${file.name}": ${msg}`);
    }
    const v = await resp.json();
    validatedFiles.push({
      name: v.safe_filename,
      size_bytes: v.size_bytes,
      sha256: v.sha256,
    });
  }

  const selectedIds = payload.documents?.length ? payload.documents : ['license'];
  const signerName = String(payload.fullName || '').trim();
  const signerContact = String(payload.email || payload.phone || '').trim();

  const genResp = await fetch('/docgen/api/documents/generate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      fullName: signerName,
      email: String(payload.email || '').trim(),
      phone: String(payload.phone || '').trim(),
      projectTitle: String(payload.projectTitle || '').trim(),
      projectDescription: String(payload.projectDescription || '').trim(),
      documents: selectedIds,
      files: validatedFiles,
    }),
  });
  if (!genResp.ok) {
    const msg = await extractErrorMessage(genResp, 'Не удалось сформировать документы');
    throw new Error(msg);
  }
  const genData = await genResp.json();

  const bundleDownloadPath = toDocgenProxyPath(genData.bundle?.download_url);
  const bundleResp = await fetch(bundleDownloadPath);
  if (!bundleResp.ok) {
    throw new Error('Не удалось загрузить сформированный комплект PDF');
  }
  const bundleBlob = await bundleResp.blob();

  const initForm = new FormData();
  initForm.append('document_id', genData.bundle_id);
  initForm.append('signer_name', signerName);
  initForm.append('signer_contact', signerContact);
  initForm.append(
    'pdf_file',
    new File([bundleBlob], `bundle_${genData.bundle_id}.pdf`, { type: 'application/pdf' })
  );

  const initResp = await fetch('/api/sign/init', {
    method: 'POST',
    body: initForm,
  });
  if (!initResp.ok) {
    const msg = await extractErrorMessage(initResp, 'Не удалось инициализировать подписание');
    throw new Error(msg);
  }
  const initData = await initResp.json();

  const documents = (genData.documents || []).map((d) => ({
    id: d.id,
    title: d.title,
    url: toDocgenProxyPath(d.url),
  }));
  if (genData.bundle && documents.length > 1) {
    documents.push({
      id: genData.bundle.id,
      title: genData.bundle.title,
      url: toDocgenProxyPath(genData.bundle.url),
    });
  }

  return {
    ok: true,
    sessionId: initData.session_id,
    bundleId: genData.bundle_id,
    expiresAtUtc: initData.expires_at_utc,
    originalSha256: initData.original_sha256,
    documents,
  };
}

export async function confirmSigning(payload) {
  const resp = await fetch('/api/sign/confirm', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      session_id: payload.sessionId,
      otp_code: String(payload.otpCode || '').trim(),
      explicit_consent: Boolean(payload.signConsent && payload.consents?.consentTerms),
      personal_data_consent: Boolean(payload.consents?.consentPersonalData),
    }),
  });

  if (!resp.ok) {
    const msg = await extractErrorMessage(resp, 'Не удалось подписать документы');
    const err = new Error(msg);
    err.status = resp.status;
    throw err;
  }

  const data = await resp.json();
  return {
    ok: true,
    sessionId: data.session_id,
    signedDocumentUrl: `/api/sign/download/${data.session_id}`,
    signedAt: data.signed_at_utc,
    signedSha256: data.signed_sha256,
  };
}
