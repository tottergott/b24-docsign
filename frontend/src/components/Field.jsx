export default function Field({ field, value, onChange, error }) {
  const { name, label, type, required, placeholder, rows } = field;

  const common = {
    id: name,
    name,
    value: value ?? '',
    onChange: (e) => onChange(name, e.target.value),
    placeholder,
    className: `w-full rounded-lg border bg-brand-white px-3 py-2 outline-none transition focus:ring-2 focus:ring-brand-turquoise ${
      error ? 'border-brand-coral' : 'border-brand-gray/30'
    }`,
  };

  return (
    <div className="mb-4">
      <label htmlFor={name} className="block mb-1 text-sm font-medium text-brand-graphite">
        {label}
        {required && <span className="text-brand-coral ml-1">*</span>}
      </label>

      {type === 'textarea' ? (
        <textarea {...common} rows={rows || 3} />
      ) : (
        <input {...common} type={type} />
      )}

      {error && <p className="mt-1 text-sm text-brand-coral">{error}</p>}
    </div>
  );
}
