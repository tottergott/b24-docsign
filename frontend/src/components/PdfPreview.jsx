import { useState } from 'react';
import { Document, Page, pdfjs } from 'react-pdf';
import 'react-pdf/dist/Page/AnnotationLayer.css';
import 'react-pdf/dist/Page/TextLayer.css';

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url
).toString();

export default function PdfPreview({ fileUrl }) {
  const [numPages, setNumPages] = useState(null);
  const [error, setError] = useState(null);

  return (
    <div className="rounded-xl border border-brand-gray/20 bg-brand-white p-4">
      {error ? (
        <p className="text-sm text-brand-coral">
          Не удалось загрузить предпросмотр: {error}
        </p>
      ) : (
        <Document
          file={fileUrl}
          onLoadSuccess={({ numPages }) => setNumPages(numPages)}
          onLoadError={(e) => setError(e.message || 'ошибка')}
          loading={<p className="text-sm text-brand-gray">Загружаем документ…</p>}
        >
          {Array.from({ length: numPages || 0 }, (_, i) => (
            <Page
              key={i + 1}
              pageNumber={i + 1}
              width={600}
              className="mb-4 shadow-sm"
            />
          ))}
        </Document>
      )}
    </div>
  );
}
