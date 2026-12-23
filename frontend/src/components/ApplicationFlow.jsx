import { useState } from 'react';
import { FLOW } from '../config/flow';
import ApplicationForm from './ApplicationForm';
import FileUploader from './FileUploader';
import PdfPreview from './PdfPreview';
import { generateDocuments, confirmSigning } from '../api/api';

export default function ApplicationFlow() {
  const [step, setStep] = useState(FLOW.FORM);
  const [values, setValues] = useState(null);
  const [files, setFiles] = useState([]);
  const [filesError, setFilesError] = useState(null);
  const [documents, setDocuments] = useState([]);
  const [activeDoc, setActiveDoc] = useState(null);
  const [sessionId, setSessionId] = useState(null);
  const [otpCode, setOtpCode] = useState('');
  const [signError, setSignError] = useState(null);
  const [signConsent, setSignConsent] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);

  const handleFormSuccess = (formValues) => {
    setValues(formValues);
    setStep(FLOW.FILES);
  };

  const handleFilesNext = async () => {
    if (files.length === 0) {
      setFilesError('Добавьте хотя бы один файл');
      return;
    }
    setFilesError(null);
    setStep(FLOW.SUBMITTING);
    setError(null);
    try {
      const res = await generateDocuments({ ...values, files: files.map((f) => f.file) });
      setDocuments(res.documents || []);
      setActiveDoc(res.documents?.[0]?.id || null);
      setSessionId(res.sessionId || null);
      setOtpCode('');
      setSignError(null);
      setStep(FLOW.PREVIEW);
    } catch (e) {
      setError(e.message || 'Не удалось сформировать документы');
      setStep(FLOW.ERROR);
    }
  };

  const handleSign = async () => {
    const cleanOtp = otpCode.trim();
    if (!signConsent || !/^\d{6}$/.test(cleanOtp)) return;
    setStep(FLOW.SIGNING);
    setSignError(null);
    setError(null);
    try {
      const res = await confirmSigning({
        ...values,
        files: files.map((f) => f.file),
        documents: documents.map((d) => d.id),
        sessionId,
        otpCode: cleanOtp,
        signConsent,
      });
      setResult(res);
      setStep(FLOW.DONE);
    } catch (e) {
      if (e.status === 400 || e.status === 422) {
        setSignError(e.message || 'Неверный код подтверждения');
        setStep(FLOW.PREVIEW);
        return;
      }
      setError(e.message || 'Не удалось подписать документы');
      setStep(FLOW.ERROR);
    }
  };

  const reset = () => {
    setStep(FLOW.FORM);
    setValues(null);
    setFiles([]);
    setDocuments([]);
    setActiveDoc(null);
    setSessionId(null);
    setOtpCode('');
    setSignError(null);
    setSignConsent(false);
    setResult(null);
    setError(null);
  };

  return (
    <div>
      {step === FLOW.FORM && <ApplicationForm onSuccess={handleFormSuccess} />}

      {step === FLOW.FILES && (
        <div className="space-y-6">
          <h2 className="text-lg font-semibold text-brand-deep">Материалы</h2>
          <FileUploader files={files} onChange={setFiles} error={filesError} />
          <div className="flex gap-3">
            <button
              type="button"
              onClick={() => setStep(FLOW.FORM)}
              className="rounded-lg border border-brand-gray/40 bg-brand-white px-4 py-2 text-sm text-brand-graphite hover:bg-brand-beige transition"
            >
              Назад
            </button>
            <button
              type="button"
              onClick={handleFilesNext}
              className="rounded-lg bg-brand-teal hover:bg-brand-deep transition px-4 py-2 text-sm text-white"
            >
              Сформировать документы
            </button>
          </div>
        </div>
      )}

      {step === FLOW.SUBMITTING && (
        <p className="text-sm text-brand-gray">Формируем документы…</p>
      )}

      {step === FLOW.PREVIEW && (
        <div className="space-y-6">
          <h2 className="text-lg font-semibold text-brand-deep">Предпросмотр документов</h2>

          <div className="flex flex-wrap gap-2">
            {documents.map((d) => (
              <button
                key={d.id}
                type="button"
                onClick={() => setActiveDoc(d.id)}
                className={`rounded-lg border px-3 py-1.5 text-sm transition ${
                  activeDoc === d.id
                    ? 'bg-brand-teal text-white border-brand-teal'
                    : 'bg-brand-white border-brand-gray/30 hover:bg-brand-beige'
                }`}
              >
                {d.title}
              </button>
            ))}
          </div>

          <PdfPreview fileUrl={documents.find((d) => d.id === activeDoc)?.url} />

          <div className="rounded-lg border border-brand-gray/20 bg-brand-beige/40 p-4 space-y-2">
            <label htmlFor="otp-code" className="block text-sm font-medium text-brand-deep">
              Код подтверждения (OTP) <span className="text-brand-coral">*</span>
            </label>
            <input
              id="otp-code"
              type="text"
              inputMode="numeric"
              maxLength={6}
              autoComplete="one-time-code"
              placeholder="000000"
              value={otpCode}
              onChange={(e) => {
                setOtpCode(e.target.value.replace(/\D/g, '').slice(0, 6));
                setSignError(null);
              }}
              className="w-40 rounded-lg border border-brand-gray/40 bg-brand-white px-3 py-2 text-base tracking-widest text-brand-graphite focus:border-brand-teal focus:outline-none"
            />
            <p className="text-xs text-brand-gray">
              В dev-режиме 6-значный код выводится в терминал Vite.
            </p>
            {signError && <p className="text-sm text-brand-coral">{signError}</p>}
          </div>

          <label className="flex items-start gap-2 text-sm text-brand-graphite">
            <input
              type="checkbox"
              checked={signConsent}
              onChange={(e) => setSignConsent(e.target.checked)}
              className="mt-0.5 h-4 w-4 accent-brand-teal"
            />
            <span>
              Я ознакомлен(а) с окончательной редакцией документов и подтверждаю
              намерение их подписать<span className="text-brand-coral ml-1">*</span>
            </span>
          </label>

          <div className="flex gap-3">
            <button
              type="button"
              onClick={() => {
                setSignError(null);
                setOtpCode('');
                setStep(FLOW.FILES);
              }}
              className="rounded-lg border border-brand-gray/40 bg-brand-white px-4 py-2 text-sm text-brand-graphite hover:bg-brand-beige transition"
            >
              Назад
            </button>
            <button
              type="button"
              disabled={!signConsent || !/^\d{6}$/.test(otpCode.trim())}
              onClick={handleSign}
              className="rounded-lg bg-brand-teal hover:bg-brand-deep transition px-4 py-2 text-sm text-white disabled:opacity-50"
            >
              Подписать
            </button>
          </div>
        </div>
      )}

      {step === FLOW.SIGNING && (
        <p className="text-sm text-brand-gray">Подписываем документы…</p>
      )}

      {step === FLOW.DONE && (
        <div className="space-y-4">
          <h2 className="text-lg font-semibold text-brand-deep">Готово</h2>
          <p className="text-sm text-brand-graphite">
            Документы подписаны {result?.signedAt ? new Date(result.signedAt).toLocaleString('ru-RU') : ''}.
          </p>
          {result?.signedDocumentUrl && (
            <a
              href={result.signedDocumentUrl}
              className="text-sm text-brand-teal underline"
              target="_blank"
              rel="noreferrer"
            >
              Скачать подписанный экземпляр
            </a>
          )}
          <div>
            <button
              type="button"
              onClick={reset}
              className="rounded-lg border border-brand-gray/40 bg-brand-white px-4 py-2 text-sm text-brand-graphite hover:bg-brand-beige transition"
            >
              Отправить ещё одну заявку
            </button>
          </div>
        </div>
      )}

      {step === FLOW.ERROR && (
        <div className="space-y-4">
          <div className="rounded-lg bg-brand-coral/10 border border-brand-coral p-3 text-sm text-brand-coral">
            {error || 'Произошла ошибка'}
          </div>
          <button
            type="button"
            onClick={() => setStep(FLOW.FILES)}
            className="rounded-lg border border-brand-gray/40 bg-brand-white px-4 py-2 text-sm text-brand-graphite hover:bg-brand-beige transition"
          >
            Повторить
          </button>
        </div>
      )}
    </div>
  );
}
