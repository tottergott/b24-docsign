export const FORM_FIELDS = [
  {
    section: 'Личные данные',
    fields: [
      { name: 'fullName', label: 'ФИО', type: 'text', required: true, placeholder: 'Иванов Иван Иванович' },
      { name: 'email', label: 'Email', type: 'email', required: true, placeholder: 'you@example.com' },
      { name: 'phone', label: 'Телефон', type: 'tel', required: false, placeholder: '+7 (___) ___-__-__' },
    ],
  },
  {
    section: 'О проекте',
    fields: [
      { name: 'projectTitle', label: 'Название проекта', type: 'text', required: true },
      { name: 'projectDescription', label: 'Описание проекта', type: 'textarea', required: true, rows: 4 },
    ],
  },
];

export const DOCUMENT_TYPES = [
  { id: 'license', label: 'Лицензионное соглашение' },
  { id: 'assignment', label: 'Договор об отчуждении прав' },
  { id: 'nda', label: 'Соглашение о конфиденциальности' },
];

export const CONSENTS = [
  {
    name: 'consentPersonalData',
    label: 'Я даю согласие на обработку моих персональных данных',
    required: true,
    isPersonalData: true,
    linkText: 'Политика обработки ПДн',
    linkUrl: '#privacy',
  },
  {
    name: 'consentTerms',
    label: 'Я ознакомлен(а) с условиями соглашений',
    required: true,
    isPersonalData: false,
  },
];
