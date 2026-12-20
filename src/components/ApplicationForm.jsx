import { useState } from 'react';
import { FORM_FIELDS, DOCUMENT_TYPES, CONSENTS } from '../config/formFields';
import Field from './Field';
import ConsentCheckbox from './ConsentCheckbox';

export default function ApplicationForm({ onSuccess }) {
  const [values, setValues] = useState({});
  const [selectedDocs, setSelectedDocs] = useState([]);
  const [consents, setConsents] = useState({});
  const [errors, setErrors] = useState({});

  const setValue = (name, value) => {
    setValues((v) => ({ ...v, [name]: value }));
    setErrors((e) => ({ ...e, [name]: undefined }));
  };

  const setConsent = (name, checked) => {
    setConsents((c) => ({ ...c, [name]: checked }));
    setErrors((e) => ({ ...e, [name]: undefined }));
  };

  const toggleDoc = (id) => {
    setSelectedDocs((docs) =>
      docs.includes(id) ? docs.filter((d) => d !== id) : [...docs, id]
    );
    setErrors((e) => ({ ...e, documents: undefined }));
  };

  const validate = () => {
    const next = {};

    FORM_FIELDS.forEach((section) =>
      section.fields.forEach((f) => {
        if (f.required && !String(values[f.name] || '').trim()) {
          next[f.name] = 'Обязательное поле';
        }
        if (f.type === 'email' && values[f.name] && !/^\S+@\S+\.\S+$/.test(values[f.name])) {
          next[f.name] = 'Некорректный email';
        }
      })
    );

    if (selectedDocs.length === 0) {
      next.documents = 'Выберите хотя бы один документ';
    }

    CONSENTS.forEach((c) => {
      if (c.required && !consents[c.name]) {
        next[c.name] = 'Необходимо согласие';
      }
    });

    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!validate()) return;
    onSuccess?.({
      ...values,
      documents: selectedDocs,
      consents,
    });
  };

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-8">
      {FORM_FIELDS.map((section) => (
        <fieldset key={section.section}>
          <legend className="text-lg font-semibold text-brand-deep mb-3">{section.section}</legend>
          {section.fields.map((field) => (
            <Field
              key={field.name}
              field={field}
              value={values[field.name]}
              onChange={setValue}
              error={errors[field.name]}
            />
          ))}
        </fieldset>
      ))}

      <fieldset>
        <legend className="text-lg font-semibold text-brand-deep mb-3">Документы для оформления</legend>
        {DOCUMENT_TYPES.map((doc) => (
          <label key={doc.id} className="flex items-center gap-2 mb-2 cursor-pointer">
            <input
              type="checkbox"
              checked={selectedDocs.includes(doc.id)}
              onChange={() => toggleDoc(doc.id)}
              className="h-4 w-4 accent-brand-teal"
            />
            <span className="text-sm text-brand-graphite">{doc.label}</span>
          </label>
        ))}
        {errors.documents && <p className="mt-1 text-sm text-brand-coral">{errors.documents}</p>}
      </fieldset>

      <fieldset>
        <legend className="text-lg font-semibold text-brand-deep mb-3">Согласия</legend>
        {CONSENTS.map((c) => (
          <ConsentCheckbox
            key={c.name}
            consent={c}
            checked={consents[c.name]}
            onChange={setConsent}
            error={errors[c.name]}
          />
        ))}
      </fieldset>

      <button
        type="submit"
        className="w-full rounded-lg bg-brand-teal hover:bg-brand-deep transition text-white py-3 font-medium"
      >
        Далее — к материалам
      </button>
    </form>
  );
}
