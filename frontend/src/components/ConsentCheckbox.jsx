export default function ConsentCheckbox({ consent, checked, onChange, error }) {
  const { name, label, required, linkText, linkUrl } = consent;

  return (
    <div className="mb-3">
      <label className="flex items-start gap-2 cursor-pointer">
        <input
          type="checkbox"
          name={name}
          checked={!!checked}
          onChange={(e) => onChange(name, e.target.checked)}
          className="mt-1 h-4 w-4 accent-brand-teal"
        />
        <span className="text-sm text-brand-graphite">
          {label}
          {required && <span className="text-brand-coral ml-1">*</span>}
          {linkText && (
            <>
              {' '}
              <a href={linkUrl} className="text-brand-teal underline" target="_blank" rel="noreferrer">
                {linkText}
              </a>
            </>
          )}
        </span>
      </label>
      {error && <p className="mt-1 text-sm text-brand-coral">{error}</p>}
    </div>
  );
}
