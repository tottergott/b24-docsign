import { useCallback } from 'react';
import { useDropzone } from 'react-dropzone';
import { UPLOAD_CONFIG, ACCEPT_EXTENSIONS } from '../config/uploadConfig';

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
}

export default function FileUploader({ files, onChange, error }) {
  const onDrop = useCallback(
    (accepted) => {
      const next = [...files];
      accepted.forEach((file) => {
        const exists = next.some((f) => f.name === file.name && f.size === file.size);
        if (!exists) {
          next.push({
            id: `${file.name}-${file.size}-${file.lastModified}`,
            file,
            name: file.name,
            size: file.size,
            type: file.type,
          });
        }
      });
      onChange(next.slice(0, UPLOAD_CONFIG.maxFiles));
    },
    [files, onChange]
  );

  const { getRootProps, getInputProps, isDragActive, fileRejections } = useDropzone({
    onDrop,
    accept: UPLOAD_CONFIG.accept,
    maxSize: UPLOAD_CONFIG.maxSizeMB * 1024 * 1024,
    maxFiles: UPLOAD_CONFIG.maxFiles,
    multiple: true,
  });

  const removeFile = (id) => onChange(files.filter((f) => f.id !== id));

  const replaceFile = (id) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = ACCEPT_EXTENSIONS.join(',');
    input.onchange = (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const next = files.map((f) =>
        f.id === id
          ? {
              id: `${file.name}-${file.size}-${file.lastModified}`,
              file,
              name: file.name,
              size: file.size,
              type: file.type,
            }
          : f
      );
      onChange(next);
    };
    input.click();
  };

  const rejectMessage =
    fileRejections.length > 0
      ? 'Некоторые файлы не добавлены: проверьте формат и размер (до ' +
        UPLOAD_CONFIG.maxSizeMB +
        ' МБ).'
      : null;

  return (
    <div>
      <div
        {...getRootProps()}
        className={`rounded-xl border-2 border-dashed p-6 text-center cursor-pointer transition ${
          isDragActive
            ? 'border-brand-turquoise bg-brand-turquoise/10'
            : 'border-brand-gray/40 bg-brand-beige/50'
        }`}
      >
        <input {...getInputProps()} />
        <p className="text-sm text-brand-graphite">
          Перетащите файлы сюда или{' '}
          <span className="text-brand-teal underline">выберите</span>
        </p>
        <p className="mt-1 text-xs text-brand-gray">
          До {UPLOAD_CONFIG.maxFiles} файлов, каждый до {UPLOAD_CONFIG.maxSizeMB} МБ
        </p>
        <p className="mt-1 text-xs text-brand-gray/70">
          Форматы: {ACCEPT_EXTENSIONS.join(', ')}
        </p>
      </div>

      {(error || rejectMessage) && (
        <p className="mt-2 text-sm text-brand-coral">{error || rejectMessage}</p>
      )}

      {files.length > 0 && (
        <ul className="mt-4 space-y-2">
          {files.map((f) => (
            <li
              key={f.id}
              className="flex items-center justify-between gap-3 rounded-lg border border-brand-gray/20 bg-brand-white px-3 py-2"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-medium">{f.name}</p>
                <p className="text-xs text-brand-gray">{formatSize(f.size)}</p>
              </div>
              <div className="flex shrink-0 gap-2">
                <button
                  type="button"
                  onClick={() => replaceFile(f.id)}
                  className="text-xs text-brand-teal underline"
                >
                  Заменить
                </button>
                <button
                  type="button"
                  onClick={() => removeFile(f.id)}
                  className="text-xs text-brand-coral underline"
                >
                  Удалить
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
